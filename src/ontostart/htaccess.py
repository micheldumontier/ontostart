"""The w3id.org ``.htaccess``, rendered from ``ontostart.yaml``.

The rules never list ontologies: any ``/<name>/`` or ``/sandbox/<name>/``
resolves to that folder on GitHub Pages. Only aliases, the legacy root
ontology and the collection's own rules (``w3id_rules:``) come from the
configuration.
"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

from .config import RESERVED, Config, ConfigError

_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
_SAFE_PATH = re.compile(rf"^{_SEGMENT}(/{_SEGMENT})*$")
_EXT = "(ttl|owl|jsonld|nt)"


def _safe(value: str, what: str) -> str:
    value = value.strip("/")
    if not _SAFE_PATH.match(value):
        raise ConfigError(f"ontostart.yaml: {what} '{value}' is not a plain path")
    return value


def _aliases(config: Config) -> str:
    if not config.aliases:
        return ""
    lines = ["### Aliases: old paths rewritten to the current ones (then redirected like them)"]
    for old, new in config.aliases.items():
        old, new = _safe(old, "alias"), _safe(new, "alias target")
        lines += [
            f"RewriteCond %{{ENV:P}} ^{re.escape(old)}(/.*)?$",
            f"RewriteRule ^ - [E=P:{new}%1]",
        ]
    return "\n".join(lines)


def _sandbox_root(config: Config) -> str:
    if not config.sandbox:
        return ""
    return "\n".join([
        "### Sandbox: /sandbox and /sandbox/ are the catalogue",
        "RewriteCond %{ENV:P} ^sandbox/?$",
        f"RewriteRule ^ {config.pages}/ [R=303,L]",
    ])


def _sandbox_split(config: Config) -> str:
    if not config.sandbox:
        return ""
    return "\n".join([
        "RewriteCond %{ENV:B} ^$",
        "RewriteCond %{ENV:P} ^(sandbox/[a-z0-9][a-z0-9-]*)(/(.*))?$",
        "RewriteRule ^ - [E=B:%1,E=REST:%3]",
    ]) + "\n"


def _legacy(config: Config) -> tuple[str, str]:
    if config.legacy_root is None:
        return "", ""
    path = _safe(config.legacy_root.path, "legacy_root path")
    name = _safe(config.legacy_root.name, "legacy_root name")
    block = "\n".join([
        f"### Legacy root: the retired root ontology, in {path}/ as {name}.<ext>",
        f"### /x.y.z, /versions/..., /docs/... and /{name}.<ext> resolve as /{path}/... does",
        f"RewriteCond %{{ENV:P}} ^(\\d+\\.\\d+\\.\\d+(/.*)?|versions(/.*)?|docs(/.*)?"
        f"|{re.escape(name)}\\.{_EXT})$",
        f"RewriteRule ^ - [E=B:{path},E=REST:%1]",
        f"RewriteCond %{{ENV:P}} ^{re.escape(path)}(/(.*))?$",
        f"RewriteRule ^ - [E=B:{path},E=REST:%2]",
    ])
    bonto = "\n".join([
        f"RewriteCond %{{ENV:B}} ^{re.escape(path)}$",
        f"RewriteRule ^ - [E=BONTO:{name}]",
    ]) + "\n"
    return block, bonto


_CATALOGUE = """### Catalogue: /  and  /catalog.<ext>
RewriteCond %{ENV:P} ^catalog\\.(ttl|owl|jsonld|nt)$
RewriteRule ^ {pages}/catalog.%1 [R=303,L]
RewriteCond %{ENV:P} ^$
RewriteCond %{ENV:EXT} !^html$
RewriteRule ^ {pages}/catalog.%{ENV:EXT} [R=303,L]
RewriteCond %{ENV:P} ^$
RewriteRule ^ {pages}/ [R=303,L]"""

_ROOT_CATALOGUE = """### Catalogue: /catalog/  and  /catalog.<ext>  (the root IRI is the root ontology's)
RewriteCond %{ENV:P} ^catalog\\.(ttl|owl|jsonld|nt)$
RewriteRule ^ {pages}/catalog.%1 [R=303,L]
RewriteCond %{ENV:P} ^catalog/?$
RewriteCond %{ENV:EXT} !^html$
RewriteRule ^ {pages}/catalog.%{ENV:EXT} [R=303,L]
RewriteCond %{ENV:P} ^catalog/?$
RewriteRule ^ {pages}/ [R=303,L]"""


def _root(config: Config) -> tuple[str, str, str]:
    """(root ontology rules, catalogue rules, layout rows for / and the catalogue)."""
    if config.root_ontology is None:
        top = [("/", "catalogue of the ontologies (HTML, or catalog.<ext> by content negotiation)"),
               ("/catalog.<ext>", "the catalogue in that syntax")]
        return "", _CATALOGUE.replace("{pages}", config.pages), _rows(top)
    name = _safe(config.root_ontology.target, "root_ontology target")
    prefix = re.escape(config.root_ontology.term_prefix)
    block = "\n".join([
        f"### Root ontology: https://w3id.org/{config.w3id}/ is ontology {name} (in {name}/)",
        f"### /, /x.y.z, /versions/..., /docs/..., /{name}.<ext> and /{config.root_ontology.term_prefix}... "
        f"resolve as /{name}/... does",
        f"RewriteCond %{{ENV:P}} ^(|\\d+\\.\\d+\\.\\d+(/.*)?|versions(/.*)?|docs(/.*)?"
        f"|{re.escape(name)}\\.{_EXT}|{prefix}[A-Za-z0-9_-]*)$",
        f"RewriteRule ^ - [E=B:{name},E=REST:%1]",
    ])
    top = [
        ("/", f"ontology {name} (HTML site, or RDF by content negotiation)"),
        ("/x.y.z", f"ontology {name}, that version"),
        (f"/{config.root_ontology.term_prefix}...", f"term of {name}"),
        (f"/{name}.<ext>, /versions/..., /docs/...", f"same as /{name}/... ({name}/ also works but is not canonical)"),
        ("/catalog/", "catalogue of the ontologies (HTML, or catalog.<ext> by content negotiation)"),
        ("/catalog.<ext>", "the catalogue in that syntax"),
    ]
    return block, _ROOT_CATALOGUE.replace("{pages}", config.pages), _rows(top)


_RULE = re.compile(r"^RewriteRule\s+(\S+)\s+(\S+)\s+\[([^\]\s]+)\]$")
_COND = re.compile(r"^RewriteCond\s+(\S+)\s+(\S+)(\s+\[([^\]\s]+)\])?$")
_TARGET = re.compile(r"^https://([A-Za-z0-9.-]+)(/\S*)?$")
_RULE_FLAGS = {"R=303", "L", "NE", "NC", "QSD"}
_COND_FLAGS = {"NC", "OR"}


def check_rules(text: str, where: str) -> list[str]:
    """The lines of a collection's own w3id.org rules, or ConfigError.

    Only comments, RewriteCond and RewriteRule are allowed, and every rule is a
    303 redirect ([R=303,L]) to a fixed https host other than w3id.org: no
    internal rewrites (w3id.org serves no content), no proxying, no 301s, no
    host built from the request, no environment variables, so the rules cannot
    change how OntoStart's own rules below them behave.
    """
    lines = [line.rstrip() for line in text.splitlines()]
    pending = False  # a RewriteCond waiting for its RewriteRule
    for number, line in enumerate(lines, 1):
        at = f"{where}:{number}"
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\") or '"' in stripped:
            raise ConfigError(f"{at}: write each directive on one line, without quotes")
        if stripped.startswith("RewriteCond"):
            m = _COND.match(stripped)
            if not m:
                raise ConfigError(f"{at}: expected 'RewriteCond TEST PATTERN [FLAGS]'")
            flags = set((m.group(4) or "").split(",")) - {""}
            if not flags <= _COND_FLAGS:
                raise ConfigError(f"{at}: RewriteCond flags may only be {', '.join(sorted(_COND_FLAGS))}")
            pending = True
            continue
        if not stripped.startswith("RewriteRule"):
            raise ConfigError(f"{at}: only RewriteCond and RewriteRule lines (and # comments) are allowed")
        m = _RULE.match(stripped)
        if not m:
            raise ConfigError(f"{at}: expected 'RewriteRule PATTERN https://... [R=303,L]'")
        target, flags = m.group(2), set(m.group(3).split(","))
        host = _TARGET.match(target)
        if not host:
            raise ConfigError(f"{at}: the target must be an https:// URL with a fixed host, not {target}")
        if host.group(1).lower() == "w3id.org" or host.group(1).lower().endswith(".w3id.org"):
            raise ConfigError(f"{at}: a rule must not redirect to w3id.org itself")
        if not {"R=303", "L"} <= flags or not flags <= _RULE_FLAGS:
            raise ConfigError(f"{at}: a rule needs the flags [R=303,L] (NE, NC and QSD may be added)")
        pending = False
    if pending:
        raise ConfigError(f"{where}: the last RewriteCond has no RewriteRule")
    return lines


def _collection(config: Config, repo: Path | None) -> str:
    if not config.w3id_rules:
        return ""
    path = (repo or Path.cwd()) / config.w3id_rules
    try:
        text = path.read_text()
    except OSError as e:
        raise ConfigError(f"ontostart.yaml: w3id_rules: cannot read {config.w3id_rules}: {e}") from e
    lines = check_rules(text, config.w3id_rules)
    body = "\n".join(lines).strip("\n")
    return "\n".join([
        f"### Collection rules, copied from {config.w3id_rules} (w3id_rules: in ontostart.yaml)",
        "### They come first, so a path they match never reaches the rules below.",
        body,
        "### End of the collection rules",
    ])


def _rows(rows: list[tuple[str, str]]) -> str:
    return "".join(
        f"###   {left:<24} {right}\n" if len(left) <= 24 else f"###   {left}   {right}\n"
        for left, right in rows
    )


def _layout(config: Config) -> str:
    rows = []
    if config.sandbox:
        rows += [
            ("/sandbox, /sandbox/", "the catalogue"),
            ("/sandbox/N/...", "sandbox ontology N, as /N/..."),
        ]
    for old, new in config.aliases.items():
        rows.append((f"/{old.strip('/')}/...", f"same as /{new.strip('/')}/... (alias)"))
    if config.legacy_root is not None:
        path, name = config.legacy_root.path.strip("/"), config.legacy_root.name
        rows += [
            ("/x.y.z", f"retired root ontology, that version (as /{path}/x.y.z)"),
            ("/x.y.z/...", f"same as /{path}/x.y.z/..."),
            (f"/versions/..., /docs/..., /{name}.<ext>", f"same as /{path}/..."),
        ]
    return _rows(rows)


def render_htaccess(config: Config, repo: Path | None = None) -> str:
    """The ``.htaccess`` for ``https://w3id.org/<w3id>/``.

    ``repo`` is the repository holding ``w3id_rules`` (default: the current directory).
    """
    legacy, legacy_bonto = _legacy(config)
    root, catalogue, layout_root = _root(config)
    reserved = sorted(RESERVED)
    values = {
        "w3id": config.w3id,
        "pages": config.pages,
        "term_docs": config.term_docs,
        "layout": _layout(config),
        "reserved_list": ", ".join(reserved),
        "reserved": "|".join(reserved),
        "aliases": _aliases(config),
        "collection": _collection(config, repo),
        "collection_note": (f"### The collection rules ({config.w3id_rules}) may redirect elsewhere.\n"
                            if config.w3id_rules else ""),
        "sandbox_root": _sandbox_root(config),
        "legacy": legacy,
        "sandbox_split": _sandbox_split(config),
        "legacy_bonto": legacy_bonto,
        "root": root,
        "catalogue": catalogue,
        "layout_root": layout_root,
        "tests_table": "apache/tests/root-redirects.tsv" if config.root_ontology else "apache/tests/redirects.tsv",
    }
    text = (files("ontostart") / "templates" / "htaccess.tmpl").read_text()
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], text)
    # An empty block leaves its placeholder line blank
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.rstrip("\n") + "\n"
