"""Finding ontology folders and deciding which ones a CI run builds."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from .config import NAME_RE, RESERVED, Config, ConfigError

STATUSES = {"stable", "experimental"}


@dataclass(frozen=True)
class Target:
    name: str
    path: str  # "<name>" or "sandbox/<name>"
    folder: Path
    file: Path
    status: str
    safe: str
    base_iri: str
    catalog: Path | None
    compare_with: Path | None
    # Whether this run gives the ontology a new version (see make_plan).
    bump: bool = False
    # The first release keeps the committed version (ontostart.yaml: seed_release).
    seed_release: bool = False
    # The OWL 2 profile it is checked against (ontostart.yaml: profile); "Full" checks none.
    profile: str = "DL"

    def to_json(self) -> dict:
        """Paths are repo-relative POSIX strings (the folder is <root>/<kind>/<name>)."""
        base = self.folder.parents[1]

        def rel(p: Path | None) -> str | None:
            return None if p is None else p.relative_to(base).as_posix()

        return {
            "name": self.name,
            "path": self.path,
            "folder": rel(self.folder),
            "file": rel(self.file),
            "status": self.status,
            "safe": self.safe,
            "base_iri": self.base_iri,
            "catalog": rel(self.catalog),
            "compare_with": rel(self.compare_with),
            "bump": self.bump,
            "seed_release": self.seed_release,
            "profile": self.profile,
        }

    @classmethod
    def from_json(cls, data: dict, root: Path) -> Target:
        def res(value: str | None) -> Path | None:
            return None if value is None else root / value

        return cls(
            name=data["name"],
            path=data["path"],
            folder=root / data["folder"],
            file=root / data["file"],
            status=data["status"],
            safe=data["safe"],
            base_iri=data["base_iri"],
            catalog=res(data["catalog"]),
            compare_with=res(data["compare_with"]),
            bump=bool(data.get("bump", False)),
            seed_release=bool(data.get("seed_release", False)),
            profile=str(data.get("profile") or "DL"),
        )


@dataclass(frozen=True)
class Plan:
    targets: list[Target]
    publish: bool
    bump: bool


def _is_root(config: Config, sandbox: bool, name: str) -> bool:
    return not sandbox and config.root_ontology is not None and config.root_ontology.target == name


def _build(root: Path, config: Config, kind: str, name: str) -> Target:
    sandbox = kind == "sandbox"
    where = f"{kind}/{name}"
    if not NAME_RE.match(name):
        raise ConfigError(f"{where}: folder name must match {NAME_RE.pattern}")
    if not sandbox and (name in RESERVED or name in config.aliases):
        raise ConfigError(f"{where}: '{name}' is a reserved name or an alias")
    folder = root / kind / name
    file = folder / f"{name}.ttl"
    if not file.is_file():
        raise ConfigError(f"{where}: expected {kind}/{name}/{name}.ttl")

    settings = config.ontologies.get(name) if not sandbox else None
    status = "sandbox" if sandbox else ((settings and settings.status) or "stable")
    if not sandbox and status not in STATUSES:
        raise ConfigError(f"{where}: status must be one of {sorted(STATUSES)}, not '{status}'")
    path = where if sandbox else name
    catalog = folder / "catalog-v001.xml"
    compare = settings.compare_unsatisfiable_with if settings else None
    return Target(
        name=name,
        path=path,
        folder=folder,
        file=file,
        status=status,
        safe=path.replace("/", "-"),
        base_iri=(f"https://w3id.org/{config.w3id}/" if _is_root(config, sandbox, name)
                  else f"https://w3id.org/{config.w3id}/{path}/"),
        catalog=catalog if catalog.is_file() else None,
        compare_with=folder / compare if compare else None,
        seed_release=bool(settings and settings.seed_release),
        profile=(settings.profile if settings and settings.profile else config.profile),
    )


def find_targets(root: Path, config: Config) -> list[Target]:
    root = Path(root)
    kinds = ["ontologies"] + (["sandbox"] if config.sandbox else [])
    targets = []
    for kind in kinds:
        base = root / kind
        if base.is_dir():
            targets += [_build(root, config, kind, d.name) for d in base.iterdir() if d.is_dir()]
    if config.root_ontology and not any(t.path == config.root_ontology.target for t in targets):
        raise ConfigError(f"root_ontology: target '{config.root_ontology.target}' is not an ontology "
                          f"in ontologies/ (expected ontologies/{config.root_ontology.target}/"
                          f"{config.root_ontology.target}.ttl)")
    return sorted(targets, key=lambda t: t.path)


def _inside(changed: str, target: Target, root: Path) -> bool:
    return changed.startswith(target.folder.relative_to(root).as_posix() + "/")


# Changing one of these rebuilds every ontology without bumping any: the configuration,
# and the build workflow, whose uses: line names the engine release.
REBUILD_ALL = ("ontostart.yaml", ".github/workflows/ontostart.yml")

# For a collection that builds with the engine in its own checkout (only the engine's
# repository does), the engine's files rebuild every ontology the same way.
ENGINE_FILES = ("pyproject.toml", "uv.lock", ".github/workflows/build.yml")


def _rebuilds_all(changed: str, self_engine: bool) -> bool:
    if changed in REBUILD_ALL:
        return True
    return self_engine and (changed in ENGINE_FILES or changed.startswith("src/"))


def make_plan(
    root: Path,
    config: Config,
    ref: str,
    event: str,
    changed: list[str] | None,
    only: str | None = None,
    bump: bool | None = None,
    self_engine: bool = False,
) -> Plan:
    root = Path(root)
    all_targets = find_targets(root, config)
    # A sandbox/<name> branch builds only its own folder when pushed or run by hand;
    # a pull request from such a branch is planned by its changed files like any other.
    on_sandbox = ref.startswith("sandbox/") and event in ("push", "workflow_dispatch")
    on_main = ref == "main"

    if on_sandbox:
        name = ref[len("sandbox/"):]
        if not config.sandbox:
            raise ConfigError(f"ref {ref}: sandbox is disabled in ontostart.yaml")
        if "/" in name or not NAME_RE.match(name):
            raise ConfigError(f"ref {ref}: sandbox branches are sandbox/<name> with a plain name")
        targets = [t for t in all_targets if t.path == ref]
        if not targets:
            raise ConfigError(f"ref {ref}: expected sandbox/{name}/{name}.ttl")
    elif changed is None or any(_rebuilds_all(c, self_engine) for c in changed):
        targets = all_targets
    else:
        targets = [t for t in all_targets if any(_inside(c, t, root) for c in changed)]
    # Folders whose own files changed. A configuration change or engine upgrade
    # rebuilds every ontology (its pages may change) but is not a change to the
    # ontologies, so it bumps none of them.
    # Documentation (Markdown) in a folder rebuilds its ontology but is not a new release.
    edited = None if changed is None or on_sandbox else {
        t.path for t in all_targets
        if any(_inside(c, t, root) and not c.lower().endswith(".md") for c in changed)
    }

    if only is not None:
        targets = [t for t in targets if t.path == only]
        if not targets:
            raise ConfigError(f"no target '{only}'")

    publishing_ref = on_main or on_sandbox
    publish = publishing_ref and event in ("push", "workflow_dispatch")
    if bump is None:
        # A push bumps the folders it edited; a manual run bumps all or none (its input).
        targets = [
            replace(t, bump=publish and event == "push" and (edited is None or t.path in edited))
            for t in targets
        ]
    else:
        targets = [replace(t, bump=bump and publish) for t in targets]
    return Plan(targets=targets, publish=publish, bump=any(t.bump for t in targets))
