"""Reading ``ontostart.yaml``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
RESERVED = {"sandbox", "versions", "docs", "catalog", "main"}

# OntoPortal instances known by name; any other needs an explicit `api:` in ontostart.yaml.
KNOWN_PORTALS = {
    "bioportal": "https://data.bioontology.org",
    "agroportal": "https://data.agroportal.eu",
    "ecoportal": "https://data.ecoportal.lifewatch.eu",
    "matportal": "https://rest.matportal.org",
}
# OWL 2 profiles ROBOT can validate; "Full" checks no profile and skips reasoning.
PROFILES = ("DL", "EL", "QL", "RL", "Full")
ACRONYM_RE = re.compile(r"^[A-Z][A-Z0-9_-]{0,15}$")
# Local names of the root ontology's terms. An upper-case letter or "_" keeps them apart
# from ontology folder names, reserved names and versions, which never contain one.
TERM_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


class ConfigError(Exception):
    """The repository or its ``ontostart.yaml`` is not valid."""


@dataclass(frozen=True)
class PortalAccount:
    """This collection's account on one OntoPortal instance."""

    name: str
    user: str
    api: str


@dataclass(frozen=True)
class PortalEntry:
    """How one ontology is registered in one portal; an empty name means its title."""

    acronym: str
    name: str = ""


@dataclass(frozen=True)
class OntoPortalConfig:
    contact_name: str
    contact_email: str
    accounts: dict[str, PortalAccount]


@dataclass(frozen=True)
class RootOntology:
    """The ontology whose IRI is the namespace root, https://w3id.org/<w3id>/."""

    target: str
    term_prefix: str


@dataclass(frozen=True)
class OntologySettings:
    status: str | None = None
    compare_unsatisfiable_with: str | None = None
    ontoportal: dict[str, PortalEntry] = field(default_factory=dict)
    seed_release: bool = False
    profile: str | None = None


@dataclass(frozen=True)
class LegacyRoot:
    path: str
    name: str


@dataclass(frozen=True)
class Config:
    w3id: str
    pages: str
    gist_id: str = ""
    sandbox: bool = True
    foops: bool = True
    term_docs: str = "ontospy"
    aliases: dict[str, str] = field(default_factory=dict)
    legacy_root: LegacyRoot | None = None
    ontologies: dict[str, OntologySettings] = field(default_factory=dict)
    home: str = ""
    ontoportal: OntoPortalConfig | None = None
    root_ontology: RootOntology | None = None
    profile: str = "DL"
    w3id_rules: str = ""


def _text(data: dict, key: str, *, required: bool = False, default: str = "") -> str:
    value = data.get(key)
    if value is None or value == "":
        if required:
            raise ConfigError(f"ontostart.yaml: '{key}' is required")
        return default
    if not isinstance(value, str):
        raise ConfigError(f"ontostart.yaml: '{key}' must be a string")
    return value


def _flag(data: dict, key: str) -> bool:
    value = data.get(key, True)
    if not isinstance(value, bool):
        raise ConfigError(f"ontostart.yaml: '{key}' must be true or false")
    return value


def _aliases(data: dict) -> dict[str, str]:
    aliases = data.get("aliases") or {}
    if not isinstance(aliases, dict):
        raise ConfigError("ontostart.yaml: 'aliases' must be a mapping")
    aliases = {str(k): str(v).strip("/") for k, v in aliases.items()}
    for key, target in aliases.items():
        if not NAME_RE.match(key) or key in RESERVED:
            raise ConfigError(
                f"ontostart.yaml: alias '{key}' must match {NAME_RE.pattern} and not be reserved"
            )
        if target.split("/")[0] in aliases:
            raise ConfigError(f"ontostart.yaml: alias '{key}' points to another alias: '{target}'")
    return aliases


def _ontoportal(data: dict) -> OntoPortalConfig | None:
    section = data.get("ontoportal")
    if not section:
        return None
    if not isinstance(section, dict):
        raise ConfigError("ontostart.yaml: 'ontoportal' must be a mapping")
    contact = section.get("contact") or {}
    if not isinstance(contact, dict):
        raise ConfigError("ontostart.yaml: 'ontoportal: contact' needs 'name' and 'email'")
    raw_accounts = section.get("accounts") or {}
    if not isinstance(raw_accounts, dict):
        raise ConfigError("ontostart.yaml: 'ontoportal: accounts' must map portal names to your user names")
    accounts = {}
    for name, value in raw_accounts.items():
        name = str(name)
        if isinstance(value, dict):
            user, api = str(value.get("user") or ""), str(value.get("api") or "")
        else:
            user, api = str(value or ""), ""
        api = (api or KNOWN_PORTALS.get(name, "")).rstrip("/")
        if api and not re.match(r"https?://", api):
            raise ConfigError(f"ontostart.yaml: ontoportal account '{name}': 'api' must be an http(s) URL")
        if not user or not api:
            raise ConfigError(
                f"ontostart.yaml: ontoportal account '{name}' needs a user name"
                + ("" if name in KNOWN_PORTALS else " and an 'api' URL (not a known portal)")
            )
        accounts[name] = PortalAccount(name, user, api)
    return OntoPortalConfig(
        contact_name=str(contact.get("name") or ""),
        contact_email=str(contact.get("email") or ""),
        accounts=accounts,
    )


def _portal_entries(name: str, value) -> dict[str, PortalEntry]:
    if not value:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"ontostart.yaml: ontologies: {name}: 'ontoportal' must map portals to acronyms")
    entries = {}
    for portal, entry in value.items():
        if isinstance(entry, dict):
            acronym, title = str(entry.get("acronym") or ""), str(entry.get("name") or "")
        else:
            acronym, title = str(entry or ""), ""
        if not ACRONYM_RE.fullmatch(acronym):
            raise ConfigError(
                f"ontostart.yaml: ontologies: {name}: ontoportal: {portal}: acronym '{acronym}' must be "
                "1-16 capital letters, digits, '-' or '_', starting with a letter"
            )
        entries[str(portal)] = PortalEntry(acronym, title)
    return entries


def _profile(value, where: str) -> str | None:
    if value is None:
        return None
    if value not in PROFILES:
        raise ConfigError(f"ontostart.yaml: {where}'profile' must be one of {', '.join(PROFILES)}, not '{value}'")
    return value


def _seed_release(name: str, settings: dict) -> bool:
    value = settings.get("seed_release", False)
    if not isinstance(value, bool):
        raise ConfigError(f"ontostart.yaml: ontologies: {name}: 'seed_release' must be true or false")
    return value


def _check_ontoportal(ontoportal: OntoPortalConfig | None, ontologies: dict[str, OntologySettings]) -> None:
    listed = [(name, portal) for name, s in ontologies.items() for portal in s.ontoportal]
    if not listed:
        return
    if ontoportal is None or not ontoportal.contact_name or not ontoportal.contact_email:
        raise ConfigError(
            "ontostart.yaml: ontologies are listed for OntoPortal, so 'ontoportal: contact' needs "
            "a 'name' and an 'email' (portals show them publicly)"
        )
    for name, portal in listed:
        if portal not in ontoportal.accounts:
            raise ConfigError(
                f"ontostart.yaml: ontologies: {name} is listed for '{portal}', which has no entry "
                "under 'ontoportal: accounts'"
            )


def _root_ontology(data: dict, home: str, legacy) -> RootOntology | None:
    if "root_ontology" not in data or data["root_ontology"] is None:
        return None
    section = data["root_ontology"]
    if not isinstance(section, dict) or not section:
        raise ConfigError("ontostart.yaml: 'root_ontology' needs 'target' and 'term_prefix'")
    target, prefix = str(section.get("target") or ""), str(section.get("term_prefix") or "")
    if not NAME_RE.match(target) or target in RESERVED:
        raise ConfigError(f"ontostart.yaml: root_ontology: target '{target}' must be an ontology name "
                          f"matching {NAME_RE.pattern}")
    if not TERM_PREFIX_RE.fullmatch(prefix) or not re.search(r"[A-Z_]", prefix):
        raise ConfigError(f"ontostart.yaml: root_ontology: term_prefix '{prefix}' must match "
                          f"{TERM_PREFIX_RE.pattern} and contain an upper-case letter or '_'")
    if home:
        raise ConfigError("ontostart.yaml: 'root_ontology' and 'home' cannot be combined: "
                          "the root IRI shows the root ontology's page")
    if legacy:
        raise ConfigError("ontostart.yaml: 'root_ontology' and 'legacy_root' cannot be combined: "
                          "both claim /x.y.z at the root")
    return RootOntology(target, prefix)


def load_config(path: Path) -> Config:
    try:
        data = yaml.safe_load(Path(path).read_text()) or {}
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"cannot read {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping")

    term_docs = _text(data, "term_docs", default="ontospy")
    if term_docs not in ("ontospy", "site"):
        raise ConfigError("ontostart.yaml: 'term_docs' must be 'ontospy' or 'site'")

    aliases = _aliases(data)

    home = _text(data, "home")
    if home and (home.startswith("/") or "\\" in home or ".." in home.split("/")):
        raise ConfigError("ontostart.yaml: 'home' must be a path inside the repository, like site/index.html")

    w3id_rules = _text(data, "w3id_rules")
    if w3id_rules and (w3id_rules.startswith("/") or "\\" in w3id_rules or ".." in w3id_rules.split("/")):
        raise ConfigError("ontostart.yaml: 'w3id_rules' must be a path inside the repository, like w3id/rules.htaccess")

    legacy = data.get("legacy_root")
    legacy_root = None
    if legacy:
        if not isinstance(legacy, dict) or not legacy.get("path") or not legacy.get("name"):
            raise ConfigError("ontostart.yaml: 'legacy_root' needs 'path' and 'name'")
        legacy_root = LegacyRoot(path=str(legacy["path"]), name=str(legacy["name"]))

    ontologies = {}
    for name, settings in (data.get("ontologies") or {}).items():
        settings = settings or {}
        ontologies[str(name)] = OntologySettings(
            status=settings.get("status"),
            compare_unsatisfiable_with=settings.get("compare_unsatisfiable_with"),
            ontoportal=_portal_entries(str(name), settings.get("ontoportal")),
            seed_release=_seed_release(str(name), settings),
            profile=_profile(settings.get("profile"), f"ontologies: {name}: "),
        )
        if ontologies[str(name)].compare_unsatisfiable_with and (
                (ontologies[str(name)].profile or data.get("profile")) == "Full"):
            raise ConfigError(f"ontostart.yaml: ontologies: {name}: 'compare_unsatisfiable_with' needs reasoning, "
                              "which profile Full skips")
    ontoportal = _ontoportal(data)
    _check_ontoportal(ontoportal, ontologies)

    return Config(
        w3id=_text(data, "w3id", required=True),
        pages=_text(data, "pages", required=True).rstrip("/"),
        gist_id=_text(data, "gist_id"),
        sandbox=_flag(data, "sandbox"),
        foops=_flag(data, "foops"),
        term_docs=term_docs,
        aliases=aliases,
        legacy_root=legacy_root,
        ontologies=ontologies,
        home=home,
        ontoportal=ontoportal,
        root_ontology=_root_ontology(data, home, legacy),
        profile=_profile(data.get("profile"), "") or "DL",
        w3id_rules=w3id_rules,
    )
