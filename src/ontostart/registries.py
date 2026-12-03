"""Clash checks against public registries of namespaces and prefixes.

A collection's namespace is ``https://w3id.org/NAME/``. Before it is claimed on w3id.org any
registry entry overlapping it is a conflict; once claimed, entries for the collection's own
ontologies are only reported, and anything else inside it (or containing it) is a conflict.
"""

from __future__ import annotations

import json
from http.client import HTTPException
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

# (method, url, headers, body) -> (status, body); status 0 when the server could not be reached.
Http = Callable[[str, str, "dict[str, str] | None", "bytes | None"], "tuple[int, bytes]"]

BIOREGISTRY = "https://w3id.org/biopragmatics/bioregistry.epm.json"
PREFIXCC = "http://prefix.cc/popular/all.file.json"
W3ID_CONTENTS = "https://api.github.com/repos/perma-id/w3id.org/contents/ids/{name}"


@dataclass(frozen=True)
class Finding:
    level: str  # "conflict" | "warning" | "info"
    source: str
    message: str


class SourceError(Exception):
    """A registry could not be read."""


class _KeepKeysOnHost(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but drop the Authorization header when one leads to another host:
    urllib would otherwise send an API key to wherever a server redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and (urllib.parse.urlsplit(newurl).netloc.lower()
                                != urllib.parse.urlsplit(req.full_url).netloc.lower()):
            new.remove_header("Authorization")
        return new


_OPENER = urllib.request.build_opener(_KeepKeysOnHost)


def _open(req: urllib.request.Request, timeout: float):
    return _OPENER.open(req, timeout=timeout)


def http(method: str, url: str, headers: dict[str, str] | None = None, data: bytes | None = None,
         timeout: float = 30) -> tuple[int, bytes]:
    """Never raises: a server that cannot be reached, a bad URL or a cut-off body is status 0."""
    try:
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"User-Agent": "ontostart", **(headers or {})})
        with _open(req, timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read()
        except (OSError, HTTPException):
            return e.code, b""
    except (urllib.error.URLError, OSError, HTTPException, ValueError):
        return 0, b""


def _bare(uri: str) -> str:
    """The URI without its scheme, with the host in lower case (paths stay case-sensitive)."""
    host, sep, rest = re.sub(r"^https?://", "", uri.strip(), flags=re.I).partition("/")
    return host.lower() + sep + rest


def same_or_inside(uri: str, ns: str) -> bool:
    """True when ``uri`` is ``ns`` or lies under it, ignoring http/https and a trailing / or #."""
    u, n = _bare(uri), _bare(ns).rstrip("/#")
    return u.rstrip("/#") == n or (u.startswith(n) and u[len(n)] in "/#")


def _is_root(uri: str) -> bool:
    """A bare host such as https://w3id.org/: a hosting service, not anyone's namespace."""
    return "/" not in _bare(uri).rstrip("/")


def overlap_findings(source: str, ns: str, ours: list[str], entries: list[tuple[str, str]],
                     claimed: bool) -> list[Finding]:
    findings, seen = [], set()
    for prefix, uri in entries:
        if not uri or _is_root(uri) or prefix.lower() in seen:
            continue
        overlaps = same_or_inside(uri, ns) or same_or_inside(ns, uri)
        if overlaps:
            seen.add(prefix.lower())
        if same_or_inside(uri, ns) and same_or_inside(ns, uri) and not claimed:
            findings.append(Finding("conflict", source, f"prefix '{prefix}' already uses your namespace {ns}"))
        elif same_or_inside(uri, ns):
            mine = same_or_inside(ns, uri) or any(same_or_inside(uri, o) for o in ours)
            if claimed and mine:
                findings.append(Finding("info", source, f"prefix '{prefix}' is registered for {uri}"))
            elif claimed:
                findings.append(Finding("conflict", source,
                                        f"prefix '{prefix}' uses {uri}, inside your namespace {ns}, "
                                        "but it is not one of your ontologies"))
            else:
                findings.append(Finding("conflict", source,
                                        f"prefix '{prefix}' already uses {uri}, inside {ns}"))
        elif same_or_inside(ns, uri):
            findings.append(Finding("conflict", source,
                                    f"your namespace {ns} is inside {uri}, which prefix '{prefix}' uses"))
    return findings


def _is_namespace(uri: str) -> bool:
    """An http(s) namespace: not a CURIE form like "GO:" nor a Bioregistry resolver URL."""
    return bool(re.match(r"https?://", uri, re.I)) and not re.match(r"https?://bioregistry\.io/", uri, re.I)


def prefix_findings(source: str, name: str, ns: str, entries: list[tuple[str, str]]) -> list[Finding]:
    """One warning when the prefix NAME already stands for another namespace."""
    for prefix, uri in entries:
        if (prefix.lower() == name.lower() and _is_namespace(uri)
                and not (same_or_inside(uri, ns) and same_or_inside(ns, uri))):
            return [Finding("warning", source, f"prefix '{prefix}' already stands for {uri}, not {ns}; "
                                               f"using '{name}' as your prefix would be ambiguous")]
    return []


def _get_json(http: Http, url: str):
    status, body = http("GET", url, {"Accept": "application/json"}, None)
    if status != 200:
        raise SourceError(f"HTTP {status} from {url}" if status else f"{url} could not be reached")
    try:
        return json.loads(body)
    except ValueError:
        raise SourceError(f"{url} did not return JSON") from None


def bioregistry_entries(http: Http) -> list[tuple[str, str]]:
    records = _get_json(http, BIOREGISTRY)
    if not isinstance(records, list) or not all(isinstance(x, dict) for x in records):
        raise SourceError(f"{BIOREGISTRY} is not a list of records")
    entries = []
    for rec in records:
        prefix, uri = str(rec.get("prefix") or ""), str(rec.get("uri_prefix") or "")
        entries += [(prefix, u) for u in [uri, *(rec.get("uri_prefix_synonyms") or [])] if u]
        entries += [(p, uri) for p in rec.get("prefix_synonyms") or [] if uri]
    return entries


def prefixcc_entries(http: Http) -> list[tuple[str, str]]:
    data = _get_json(http, PREFIXCC)
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise SourceError(f"{PREFIXCC} is not a prefix map")
    return [(str(k), v) for k, v in data.items()]


def w3id_claim(name: str, owner_repo: str, pages: str, http: Http, token: str = "") -> tuple[str, list[Finding]]:
    """Whether ids/NAME exists in perma-id/w3id.org, and whether it is this collection's:
    its README names github.com/OWNER/REPO or its .htaccess redirects to our Pages URL."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    url = W3ID_CONTENTS.format(name=name)
    status, body = http("GET", url, headers, None)
    if status == 404:
        return "free", []
    if status != 200:
        raise SourceError(f"HTTP {status} from {url}" if status else "GitHub could not be reached")
    try:
        files = {f["name"] for f in json.loads(body) if isinstance(f, dict)}
    except (ValueError, TypeError, KeyError):
        raise SourceError(f"{url} did not list a folder") from None
    text = ""
    for file in ("README.md", ".htaccess"):
        if file in files:
            # Through the API (with the token in CI), not raw.githubusercontent.com, whose
            # anonymous limits are tighter. An unread file must not make the name look taken.
            s, b = http("GET", f"{url}/{file}", {**headers, "Accept": "application/vnd.github.raw"}, None)
            if s != 200:
                raise SourceError(f"HTTP {s} reading ids/{name}/{file}" if s else "GitHub could not be reached")
            text += b.decode("utf-8", "replace")
    ns = f"https://w3id.org/{name}/"
    pages = pages.rstrip("/")
    # The repository exactly (not alice/repo-tools for alice/repo), or our Pages URL.
    repo = owner_repo and re.search(rf"github\.com/{re.escape(owner_repo)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])",
                                    text, re.I)
    if repo or (pages and pages.lower() in text.lower()):
        return "ours", [Finding("info", "w3id.org", f"{ns} is this collection's")]
    return "taken", [Finding("conflict", "w3id.org",
                             f"{ns} is already claimed by another project (ids/{name} in perma-id/w3id.org); "
                             "choose another name")]


def open_source_findings(name: str, ours: list[str], owner_repo: str, pages: str, http: Http,
                         token: str = "") -> list[Finding]:
    """w3id.org, Bioregistry and prefix.cc. An unreachable source is a warning. If w3id.org
    cannot be read the name counts as claimed, so the collection's own entries are not
    reported as conflicts. A name claimed by someone else is not ours: every overlap conflicts."""
    ns = f"https://w3id.org/{name}/"
    try:
        state, findings = w3id_claim(name, owner_repo, pages, http, token)
    except SourceError as e:
        state, findings = "unknown", [Finding("warning", "w3id.org", f"could not be checked: {e}")]
    for source, read in (("Bioregistry", bioregistry_entries), ("prefix.cc", prefixcc_entries)):
        try:
            entries = read(http)
        except SourceError as e:
            findings.append(Finding("warning", source, f"could not be checked: {e}"))
            continue
        findings += overlap_findings(source, ns, ours, entries, claimed=state in ("ours", "unknown"))
        findings += prefix_findings(source, name, ns, entries)
    return findings
