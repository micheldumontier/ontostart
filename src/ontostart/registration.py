"""The collection-level clash report and portal registration behind ``ontostart clashes``
and ``ontostart register``."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import registries
from .config import Config, PortalAccount, PortalEntry
from .ontoportal import (PortalIndex, RegistrationError, entry_findings, latest_status, load_index,
                         namespace_findings, register, submission_body, suggest_acronym)
from .registries import Finding, Http, SourceError, open_source_findings
from .site import _metadata
from .targets import Target, find_targets


# OntoPortal's submission status (alpha, beta, production, retired) for an ontology's status.
PORTAL_STATUS = {"stable": "production", "experimental": "alpha"}


@dataclass(frozen=True)
class Row:
    ontology: str
    portal: str
    acronym: str
    outcome: str
    before: str = ""  # how the portal had processed the latest submission before this run


def apikeys_from_env(value: str | None) -> tuple[dict[str, str], list[Finding]]:
    if not value:
        return {}, []
    try:
        data = json.loads(value)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        return {}, [Finding("warning", "OntoPortal",
                            'ONTOPORTAL_APIKEYS must be a JSON object like {"bioportal": "KEY"}; portals skipped')]
    return {str(k): v for k, v in data.items() if v}, []


def owner_repo_from_pages(pages: str) -> str:
    m = re.match(r"https://([^./]+)\.github\.io/([^/]+)", pages)
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def owner_repo_for(config: Config) -> str:
    return os.environ.get("GITHUB_REPOSITORY") or owner_repo_from_pages(config.pages)


def _listed(root: Path, config: Config) -> list[tuple[Target, str, PortalEntry]]:
    """(target, portal, entry) for every non-sandbox ontology listed for a portal."""
    out = []
    for t in find_targets(root, config):
        settings = config.ontologies.get(t.name)
        if t.status != "sandbox" and settings:
            out += [(t, portal, entry) for portal, entry in settings.ontoportal.items()]
    return out


_METADATA: dict[Path, tuple[str, str, str]] = {}


def _title_and_description(target: Target, findings: list[Finding] | None = None) -> tuple[str, str]:
    """The ontology's title and description, parsed once; its folder name if it cannot be
    parsed, with a warning added to ``findings`` when given."""
    if target.file not in _METADATA:
        try:
            title, description, _ = _metadata(target)
            error = ""
        except Exception as e:  # rdflib raises many types for a bad file
            title, description, error = target.name, "", type(e).__name__
        _METADATA[target.file] = (title, description, error)
    title, description, error = _METADATA[target.file]
    if error and findings is not None:
        warning = Finding("warning", target.path,
                          f"{target.file.name} could not be read ({error}); using '{title}' as its title")
        if warning not in findings:
            findings.append(warning)
    return title, description


def _unknown_listings(root: Path, config: Config) -> list[Finding]:
    """Ontologies listed for a portal that are not ontologies of this collection (a typo, or a
    sandbox ontology, which is never registered)."""
    names = {t.name for t in find_targets(root, config) if t.status != "sandbox"}
    return [
        Finding("warning", portal, f"ontologies: {name} is listed for {portal} but there is no "
                                   f"ontologies/{name}/{name}.ttl, so it is not registered")
        for name, settings in config.ontologies.items() if name not in names
        for portal in settings.ontoportal
    ]


def _title(target: Target, entry: PortalEntry) -> str:
    return entry.name or _title_and_description(target)[0]


def load_indexes(config: Config, apikeys: dict[str, str], http: Http) -> tuple[dict[str, PortalIndex], list[Finding]]:
    """The index of every portal we have an account and a key for."""
    indexes, findings = {}, []
    accounts = config.ontoportal.accounts if config.ontoportal else {}
    listed = {p for s in config.ontologies.values() for p in s.ontoportal}
    for name, account in accounts.items():
        if name not in apikeys:
            if name in listed:
                findings.append(Finding("warning", name, f"no key for {name} in ONTOPORTAL_APIKEYS; "
                                                         "its checks and registrations are skipped"))
            continue
        try:
            indexes[name] = load_index(account, apikeys[name], http, with_uris=True)
        except SourceError as e:
            findings.append(Finding("warning", name, f"could not be checked: {e}"))
            continue
        if indexes[name].uris_error:
            findings.append(Finding("warning", name, f"namespace check skipped: {indexes[name].uris_error}"))
    return indexes, findings


def _entry_findings(account: PortalAccount, index: PortalIndex, config: Config, target: Target,
                    entry: PortalEntry) -> list[Finding]:
    suggestion = suggest_acronym(config.w3id, target.name, set(index.entries))
    return entry_findings(account, index, entry.acronym, _title(target, entry), suggestion)


def collection_findings(root: Path, config: Config, http: Http, indexes: dict[str, PortalIndex],
                        owner_repo: str, token: str = "") -> list[Finding]:
    ns = f"https://w3id.org/{config.w3id}/"
    # The root ontology's IRI is the namespace itself; its own space within it is its term
    # prefix (an exact match with the namespace is ours anyway), so anything else inside the
    # namespace is still checked.
    prefix = config.root_ontology.term_prefix if config.root_ontology else ""
    ours = [ns + prefix if t.base_iri == ns else t.base_iri for t in find_targets(root, config)]
    # Old paths that still resolve to this collection: aliases and the retired root ontology.
    ours += [f"{ns}{alias}/" for alias in config.aliases]
    if config.legacy_root:
        ours.append(f"{ns}{config.legacy_root.path.strip('/')}/")
    findings_listed = _unknown_listings(root, config)
    findings = findings_listed + open_source_findings(config.w3id, ours, owner_repo, config.pages, http, token)
    for name, index in indexes.items():
        account = config.ontoportal.accounts[name]
        findings += namespace_findings(account, index, ns)
        for target, portal, entry in _listed(root, config):
            if portal == name:
                findings += _entry_findings(account, index, config, target, entry)
    return findings


def pull_location(config: Config, target: Target, http: Http) -> str:
    """The w3id file URL once the w3id redirect works, else the Pages copy of the latest version."""
    w3id_url = f"{target.base_iri}{target.name}.ttl"
    status, _ = http("HEAD", w3id_url, None, None)
    if status == 200:
        return w3id_url
    return f"{config.pages}/{target.path}/versions/latest/{target.name}.ttl"


def published_versions(results: Path | None) -> dict[str, str]:
    """Safe name -> the version the build published, from the build jobs' result.json files."""
    versions = {}
    for path in sorted(Path(results).rglob("result.json")) if results else []:
        try:
            data = json.loads(path.read_text())
            versions[str(data["target"]["safe"])] = str(data["version"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return versions


def register_targets(root: Path, config: Config, targets: list[Target], http: Http,
                     apikeys: dict[str, str], indexes: dict[str, PortalIndex],
                     versions: dict[str, str] | None = None) -> tuple[list[Row], list[Finding]]:
    rows, findings = [], []
    paths = {t.path for t in targets}
    released = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for target, portal, entry in _listed(root, config):
        if target.path not in paths:
            continue
        if portal not in indexes:
            rows.append(Row(target.path, portal, entry.acronym, "skipped: no key or portal unreachable"))
            continue
        account, index = config.ontoportal.accounts[portal], indexes[portal]
        if any(f.level == "conflict" for f in _entry_findings(account, index, config, target, entry)):
            rows.append(Row(target.path, portal, entry.acronym, "skipped: clash (see below)"))
            continue
        title, description = _title_and_description(target, findings)
        body = submission_body(config.ontoportal.contact_name, config.ontoportal.contact_email,
                               pull_location(config, target, http),
                               f"{config.pages}/{target.path}/", description, released,
                               (versions or {}).get(target.safe, ""),
                               PORTAL_STATUS.get(target.status, "production"))
        before = latest_status(account, apikeys[portal], http, entry.acronym)
        try:
            outcome = register(account, apikeys[portal], http, index, entry.acronym, entry.name or title, body,
                               iri=target.base_iri)
        except RegistrationError as e:
            findings.append(Finding("warning", portal, f"{entry.acronym} not registered: {e}"))
            outcome = "failed (see warnings)"
        rows.append(Row(target.path, portal, entry.acronym, outcome, before))
    return rows, findings


def _escape(text: str, prop: bool = False) -> str:
    """GitHub workflow-command escaping: messages escape %, CR and LF; properties also : and ,."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def format_findings(findings: list[Finding], github: bool) -> list[str]:
    lines = []
    for f in findings:
        lines.append(f"{f.level}: [{f.source}] {f.message}")
        if github and f.level in ("conflict", "warning"):
            kind = "error" if f.level == "conflict" else "warning"
            lines.append(f"::{kind} title={_escape(f.source, prop=True)}::{_escape(f.message)}")
    return lines


def summary_markdown(rows: list[Row], findings: list[Finding]) -> str:
    out = ["## Ontology registries", ""]
    if rows:
        out += ["| Ontology | Portal | Acronym | Outcome | Before this run |", "|---|---|---|---|---|"]
        out += [f"| {r.ontology} | {r.portal} | {r.acronym} | {r.outcome} | {r.before} |" for r in rows]
        out.append("")
    icons = {"conflict": "❌", "warning": "⚠️", "info": "ℹ️"}
    out += [f"- {icons[f.level]} **{f.source}**: {f.message}" for f in findings] or ["No clashes found."]
    return "\n".join(out) + "\n"
