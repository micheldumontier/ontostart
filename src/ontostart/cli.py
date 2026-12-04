"""The ``ontostart`` command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import registration, registries
from .badges import BadgeError, badge_files, push_badges
from .catalogue import build_catalogue
from .checks import CheckReport, run_checks
from .config import NAME_RE, RESERVED, ConfigError, load_config
from .foops import FoopsSummary, summarize_foops, write_foops_page, write_pending_page
from .htaccess import render_htaccess
from .init import PLACEHOLDER, init_repo
from .site import SiteContext, _metadata, build_site
from .targets import Target, find_targets, make_plan
from .versioning import (
    OntologyIRIError,
    bump_version,
    current_version,
    write_variants,
)


def _bool(value: str) -> bool:
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise argparse.ArgumentTypeError("expected true or false")


def _plan(args: argparse.Namespace) -> int:
    root = Path.cwd()
    config = load_config(root / "ontostart.yaml")
    changed = None
    if args.changed_file:
        lines = Path(args.changed_file).read_text().splitlines()
        changed = [line.strip() for line in lines if line.strip()]
    plan = make_plan(root, config, args.ref, args.event, changed, args.only, args.bump, args.self_engine)
    targets = plan.targets
    if config.w3id == PLACEHOLDER:
        # A repository just created from the template: building it would publish
        # placeholder IRIs and push a version bump the user's init commit conflicts with.
        print("::notice::Not initialised yet (w3id is still CHANGEME); run "
              "`ontostart init` (see README.md) and push. Nothing is built.", file=sys.stderr)
        targets = []
    # The home page is rebuilt on its own when it (or the configuration) changed, so
    # editing it publishes without building any ontology.
    home = bool(config.home) and plan.publish and (
        changed is None or config.home in changed or "ontostart.yaml" in changed
    )
    print(json.dumps({
        "targets": [t.to_json() for t in targets],
        "home": home,
        "publish": plan.publish,
        "bump": plan.bump,
        "foops": config.foops,
        "gist_id": config.gist_id,
    }))
    return 0


def _target(args: argparse.Namespace) -> Target:
    return Target.from_json(json.loads(args.target_json), Path.cwd())


def _version(args: argparse.Namespace) -> int:
    target = _target(args)
    if args.bump:
        version = bump_version(
            target.file, target.base_iri, target.folder / "versions", datetime.now(timezone.utc),
            seed=target.seed_release,
        )
    else:
        version = current_version(target.file, target.base_iri)
        if version is None:
            print(f"error: no owl:versionInfo in {target.file}", file=sys.stderr)
            return 1
    print(version)
    return 0


def _variants(args: argparse.Namespace) -> int:
    target = _target(args)
    out = target.folder / "versions" / args.version
    for path in write_variants(target.file, out, target.name):
        print(path)
    return 0


def _check(args: argparse.Namespace) -> int:
    target = _target(args)
    out = Path(args.out)
    report = run_checks(target, Path(args.robot), out.resolve().parent)
    out.write_text(json.dumps(report.to_json(), indent=2) + "\n")
    return 0


def _blocked(args: argparse.Namespace) -> int:
    report = CheckReport.from_json(json.loads(Path(args.report).read_text()))
    print(report.blocked_reason() or "")
    return 0


def _step(value: str) -> tuple[str, bool]:
    kind, _, flag = value.partition("=")
    return kind, _bool(flag)


def _site(args: argparse.Namespace) -> int:
    target = _target(args)
    report = CheckReport.from_json(json.loads(Path(args.report).read_text()))
    steps = dict(args.step or [])
    foops = None
    foops_error = ""
    if args.result_only:
        steps, args.foops_json = {}, None
    elif not args.out:
        print("error: --out is required unless --result-only is given", file=sys.stderr)
        return 1
    if args.foops_json:
        try:
            foops = summarize_foops(json.loads(Path(args.foops_json).read_text()))
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as e:
            foops_error = str(e)
    if not args.result_only:
        out = Path(args.out)
        config_file = Path.cwd() / "ontostart.yaml"
        # With a home page, the catalogue page is at catalog/ (see build_catalogue).
        catalogue = "catalog/" if config_file.is_file() and load_config(config_file).home else ""
        ctx = SiteContext(args.repo, args.ref, args.server_url, args.badge_base,
                          bool(args.foops_json or args.foops_pending), catalogue=catalogue)
        build_site(target, args.version, out, ctx)
        if args.foops_json:
            title, _, _ = _metadata(target)
            write_foops_page(foops, out, title, target.base_iri, foops_error)
        elif args.foops_pending:
            title, _, _ = _metadata(target)
            write_pending_page(out, title, target.base_iri, args.version)
    Path(args.result).write_text(json.dumps({
        "target": target.to_json(),
        "report": report.to_json(),
        "version": args.version,
        "steps": steps,
        "foops": None if foops is None else {"label": foops.label, "checks": foops.checks},
    }, indent=2) + "\n")
    return 0


def _foops(args: argparse.Namespace) -> int:
    """Write the FOOPS! report of a published release into its site folder, and a summary for badges."""
    target = _target(args)
    title, _, _ = _metadata(target)
    summary, error = None, args.error or ""
    if not error:
        try:
            summary = summarize_foops(json.loads(Path(args.foops_json).read_text()))
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as e:
            error = str(e)
    write_foops_page(summary, Path(args.out), title, target.base_iri, error)
    # Without an assessment the badge says n/a rather than keeping the previous release's score.
    label, checks = (summary.label, summary.checks) if summary else ("n/a", [])
    Path(args.summary).write_text(json.dumps({"safe": target.safe, "label": label, "checks": checks}) + "\n")
    return 0


def _badges(args: argparse.Namespace) -> int:
    token = os.environ.get("GIST_TOKEN", "")
    if not token or not args.gist:
        print("notice: no GIST_TOKEN or gist id; skipping badges")
        return 0
    files: dict[str, dict] = {}
    # FOOPS! results of the published releases (the foops job), by target.
    assessed = {}
    for path in sorted(Path(args.foops).rglob("foops-*.json")) if args.foops else []:
        data = json.loads(path.read_text())
        assessed[data["safe"]] = {"label": data["label"], "checks": data["checks"]}
    for path in sorted(Path(args.results).rglob("result.json")):
        data = json.loads(path.read_text())
        target = Target.from_json(data["target"], Path.cwd())
        deployed = None if args.deployed is None else target.safe in args.deployed
        foops = assessed.get(target.safe, data.get("foops"))
        files.update(badge_files(
            target, CheckReport.from_json(data["report"]), data["version"], data["steps"],
            deployed, None if foops is None else FoopsSummary(foops["label"], foops["checks"]),
        ))
    try:
        push_badges(args.gist, token, files)
    except BadgeError as e:
        print(f"::warning title=Badges not updated::{e}")
        return 1
    return 0


def _catalogue(args: argparse.Namespace) -> int:
    config = load_config(Path.cwd() / "ontostart.yaml")
    build_catalogue(Path(args.site), config, write_home=not args.no_home)
    return 0


def _htaccess(args: argparse.Namespace) -> int:
    config = load_config(Path.cwd() / "ontostart.yaml")
    if config.root_ontology:
        find_targets(Path.cwd(), config)  # the root target must exist before / is sent to it
    out = Path(args.out or f"apache/web/{config.w3id}/.htaccess")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_htaccess(config))
    print(out)
    return 0


def _github() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def _clashes(args: argparse.Namespace) -> int:
    root = Path(args.root)
    config = load_config(root / "ontostart.yaml")
    http = registries.http
    apikeys, findings = registration.apikeys_from_env(os.environ.get("ONTOPORTAL_APIKEYS"))
    indexes, more = registration.load_indexes(config, apikeys, http)
    findings += more + registration.collection_findings(
        root, config, http, indexes, registration.owner_repo_for(config), os.environ.get("GITHUB_TOKEN", ""))
    print("\n".join(registration.format_findings(findings, _github())) or "No clashes found.")
    return 1 if any(f.level == "conflict" for f in findings) else 0


def _register(args: argparse.Namespace) -> int:
    root = Path.cwd()
    config = load_config(root / "ontostart.yaml")
    deployed = set(args.deployed.split())
    try:
        targets = [t for t in (Target.from_json(d, root) for d in json.loads(args.plan)["targets"])
                   if t.safe in deployed]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ConfigError(f"--plan is not a plan from `ontostart plan` ({type(e).__name__}: {e})") from None
    http = registries.http
    apikeys, findings = registration.apikeys_from_env(os.environ.get("ONTOPORTAL_APIKEYS"))
    indexes, more = registration.load_indexes(config, apikeys, http)
    findings += more
    rows, more = registration.register_targets(root, config, targets, http, apikeys, indexes,
                                               registration.published_versions(args.results))
    findings += more + registration.collection_findings(
        root, config, http, indexes, registration.owner_repo_for(config), os.environ.get("GITHUB_TOKEN", ""))
    for r in rows:
        print(f"{r.ontology} -> {r.portal} {r.acronym}: {r.outcome}" + (f" (before: {r.before})" if r.before else ""))
    print("\n".join(registration.format_findings(findings, _github())))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(registration.summary_markdown(rows, findings))
    return 1 if any(f.level == "conflict" for f in findings) else 0


def _init(args: argparse.Namespace) -> int:
    if not args.no_clash_check and NAME_RE.match(args.w3id) and args.w3id not in RESERVED:
        owner_repo, pages = f"{args.owner}/{args.repo}", f"https://{args.owner}.github.io/{args.repo}"
        try:
            current = load_config(Path(args.root) / "ontostart.yaml")
        except ConfigError:
            current = None
        if current and current.w3id == args.w3id:
            # Re-running init for a name this repository already has (perhaps under a new
            # owner): its w3id folder still names the identity it was claimed with.
            owner_repo, pages = registration.owner_repo_from_pages(current.pages), current.pages
        findings = registries.open_source_findings(
            args.w3id, [], owner_repo, pages, registries.http, os.environ.get("GITHUB_TOKEN", ""))
        conflicts = [f for f in findings if f.level == "conflict"]
        for f in findings:
            if f.level == "warning":
                print(f"warning: [{f.source}] {f.message}", file=sys.stderr)
        if conflicts:
            print(f"error: the name '{args.w3id}' clashes with existing registrations:", file=sys.stderr)
            for f in conflicts:
                print(f"  [{f.source}] {f.message}", file=sys.stderr)
            print("Choose another --w3id, or pass --no-clash-check to skip this check.", file=sys.stderr)
            return 2
    try:
        changed = init_repo(Path(args.root), args.w3id, args.owner, args.repo, args.gist)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for path in changed:
        print(path)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ontostart")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="decide which ontologies a CI run builds")
    p.add_argument("--ref", required=True)
    p.add_argument("--event", required=True)
    p.add_argument("--changed-file")
    p.add_argument("--only")
    p.add_argument("--bump", type=_bool)
    p.add_argument("--self-engine", action="store_true",
                   help="the engine is installed from this checkout, so its files rebuild every ontology")
    p.set_defaults(func=_plan)
    p = sub.add_parser("version", help="print or bump an ontology's version")
    p.add_argument("--target-json", required=True)
    p.add_argument("--bump", action="store_true")
    p.set_defaults(func=_version)
    p = sub.add_parser("variants", help="write syntax variants of a version")
    p.add_argument("--target-json", required=True)
    p.add_argument("--version", required=True)
    p.set_defaults(func=_variants)
    p = sub.add_parser("check", help="run profile and reasoning checks")
    p.add_argument("--target-json", required=True)
    p.add_argument("--robot", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=_check)
    p = sub.add_parser("site", help="build the site for one ontology")
    p.add_argument("--target-json", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--out", help="site folder; required unless --result-only")
    p.add_argument("--report", required=True)
    p.add_argument("--step", action="append", type=_step)
    p.add_argument("--foops-json")
    p.add_argument("--foops-pending", action="store_true",
                   help="link a placeholder FOOPS! page, replaced after publishing by `ontostart foops`")
    p.add_argument("--result", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--ref", required=True)
    p.add_argument("--server-url", default="https://github.com")
    p.add_argument("--badge-base", default="")
    p.add_argument("--result-only", action="store_true",
                   help="write only --result (no site), e.g. for a blocked ontology")
    p.set_defaults(func=_site)
    p = sub.add_parser("blocked", help="print why a check report blocks publishing (empty if it does not)")
    p.add_argument("--report", required=True)
    p.set_defaults(func=_blocked)
    p = sub.add_parser("badges", help="push badge files to the gist")
    p.add_argument("--results", required=True)
    p.add_argument("--gist", required=True)
    p.add_argument("--deployed", nargs="*")
    p.add_argument("--foops", help="folder of foops-<safe>.json summaries from the foops job")
    p.set_defaults(func=_badges)
    p = sub.add_parser("foops", help="write the FOOPS! report of a published release")
    p.add_argument("--target-json", required=True)
    p.add_argument("--foops-json", required=True, help="FOOPS! response")
    p.add_argument("--out", required=True, help="the ontology's folder in the published site")
    p.add_argument("--summary", required=True, help="where to write the summary for badges")
    p.add_argument("--error", default="", help="why there is no assessment, if there is none")
    p.set_defaults(func=_foops)
    p = sub.add_parser("catalogue", help="build the root catalogue page and DCAT files")
    p.add_argument("--no-home", action="store_true",
                   help="leave the published home page as it is (runs on other branches)")
    p.add_argument("--site", required=True)
    p.set_defaults(func=_catalogue)
    p = sub.add_parser("htaccess", help="write the w3id.org .htaccess")
    p.add_argument("--out", help="default: apache/web/<w3id>/.htaccess")
    p.set_defaults(func=_htaccess)
    p = sub.add_parser("init", help="set up a repository made from the OntoStart template")
    p.add_argument("--w3id", required=True, help="name under https://w3id.org/")
    p.add_argument("--owner", required=True, help="GitHub user or organization")
    p.add_argument("--repo", required=True, help="GitHub repository name")
    p.add_argument("--gist", help="gist id for badges; '' clears it; left out, the current id is kept")
    p.add_argument("--root", default=".")
    p.add_argument("--no-clash-check", action="store_true",
                   help="do not check w3id.org, Bioregistry and prefix.cc for the name first")
    p.set_defaults(func=_init)
    p = sub.add_parser("clashes", help="check w3id.org, Bioregistry, prefix.cc and OntoPortal for namespace clashes")
    p.add_argument("--root", default=".")
    p.set_defaults(func=_clashes)
    p = sub.add_parser("register", help="register published ontologies in OntoPortal (CI)")
    p.add_argument("--plan", required=True, help="the plan JSON")
    p.add_argument("--deployed", default="", help="space-separated safe names of the deployed targets")
    p.add_argument("--results", help="folder of the build jobs' result.json files (for the published versions)")
    p.set_defaults(func=_register)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, OntologyIRIError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
