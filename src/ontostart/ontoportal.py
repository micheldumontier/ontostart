"""Registering ontologies in OntoPortal instances (BioPortal, AgroPortal, ...), and the
clash checks that come first.

Registration creates the ontology entry and a submission whose ``pullLocation`` the portal
re-reads every night, so CI only needs to act when an ontology is new to a portal or its URL
moves; otherwise it asks the portal to pull now.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import PortalAccount
from .registries import Finding, Http, SourceError, _is_root, same_or_inside


class RegistrationError(Exception):
    """The portal refused a registration step."""


@dataclass
class PortalIndex:
    entries: dict[str, tuple[str, set[str]]] = field(default_factory=dict)  # acronym -> (name, admins)
    uris: list[tuple[str, str]] = field(default_factory=list)  # (acronym, ontology IRI)
    uris_error: str = ""  # why the IRIs could not be listed; the entries are still usable


def _headers(apikey: str, body: bool = False) -> dict[str, str]:
    # The API caches responses per URL; no-cache makes it answer from the current data.
    headers = {"Authorization": f"apikey token={apikey}", "Accept": "application/json", "Cache-Control": "no-cache"}
    if body:
        headers["Content-Type"] = "application/json"
    return headers


def _get(account: PortalAccount, apikey: str, http: Http, path: str):
    url = account.api + path
    status, body = http("GET", url, _headers(apikey), None)
    if status != 200:
        raise SourceError(f"HTTP {status} from {url}" if status else f"{account.api} could not be reached")
    try:
        return json.loads(body)
    except ValueError:
        raise SourceError(f"{url} did not return JSON") from None


def _last_segment(value) -> str:
    return str(value).rstrip("/").rsplit("/", 1)[-1]


def load_index(account: PortalAccount, apikey: str, http: Http, with_uris: bool) -> PortalIndex:
    listing = _get(account, apikey, http, "/ontologies?display=acronym,name,administeredBy&include_views=true")
    if not isinstance(listing, list):
        raise SourceError(f"{account.api}/ontologies did not return a list")
    index = PortalIndex()
    for o in listing:
        if isinstance(o, dict) and o.get("acronym"):
            admins = {_last_segment(a) for a in o.get("administeredBy") or []}
            index.entries[str(o["acronym"])] = (str(o.get("name") or ""), admins)
    if with_uris:
        # Listing every submission can be slow; failing it must not stop registration.
        try:
            # `uri` is lower case (an unknown attribute in display= fails on the server), and
            # only parsed submissions: without a status the portal loads every submission ever made.
            subs = _get(account, apikey, http, "/submissions?display=uri,ontology&include_status=RDF")
            if not isinstance(subs, list):
                raise SourceError(f"{account.api}/submissions did not return a list")
        except SourceError as e:
            index.uris_error = str(e)
            subs = []
        for s in subs:
            if not isinstance(s, dict) or not s.get("uri"):
                continue
            onto = s.get("ontology")
            acronym = onto.get("acronym") if isinstance(onto, dict) else None
            if not acronym:
                m = re.search(r"/ontologies/([^/]+)/submissions/", str(s.get("@id") or ""))
                acronym = m.group(1) if m else ""
            index.uris.append((str(acronym), str(s["uri"])))
    return index


def entry_findings(account: PortalAccount, index: PortalIndex, acronym: str, name: str,
                   suggestion: str = "") -> list[Finding]:
    findings = []
    if acronym in index.entries:
        their_name, admins = index.entries[acronym]
        if account.user in admins:
            findings.append(Finding("info", account.name, f"{acronym} is registered to you"))
        else:
            hint = f"; {suggestion} is free" if suggestion else ""
            findings.append(Finding("conflict", account.name,
                                    f"acronym {acronym} is taken by '{their_name}'{hint}"))
    for other, (their_name, admins) in index.entries.items():
        if other != acronym and their_name == name:
            whose = ", which is also yours" if account.user in admins else ""
            findings.append(Finding("conflict", account.name,
                                    f"the name '{name}' is used by {other}{whose}; names must be unique in "
                                    f"{account.name}, so set a different 'name:' for {acronym}"))
    return findings


def namespace_findings(account: PortalAccount, index: PortalIndex, ns: str) -> list[Finding]:
    """Ontologies someone else administers whose IRI is inside our namespace, or contains it."""
    findings = []
    for acronym, uri in index.uris:
        if account.user in index.entries.get(acronym, ("", set()))[1] or _is_root(uri):
            continue
        if same_or_inside(uri, ns):
            findings.append(Finding("conflict", account.name,
                                    f"{acronym}, which is not yours, has the IRI {uri}, inside your namespace {ns}"))
        elif same_or_inside(ns, uri):
            findings.append(Finding("conflict", account.name,
                                    f"your namespace {ns} is inside the IRI {uri} of {acronym}"))
    return findings


def describe_status(codes: list[str]) -> str:
    """Plain words for a submission's status codes (UPLOADED, RDF, INDEXED, ERROR_..., ...)."""
    errors = [c for c in codes if c.startswith("ERROR")]
    done = "parsed and indexed" if "RDF" in codes and "INDEXED" in codes else "parsed" if "RDF" in codes else ""
    if errors:
        return f"{done + '; ' if done else ''}error: {', '.join(errors)}"
    return done or "waiting to be processed"


def latest_status(account: PortalAccount, apikey: str, http: Http, acronym: str) -> str:
    """How the portal has processed the ontology's latest submission, in plain words."""
    status, resp = http("GET", f"{account.api}/ontologies/{acronym}/latest_submission"
                               "?display=version,submissionStatus,submissionId", _headers(apikey), None)
    if status == 404:
        return "no submission yet"
    if status != 200:
        return f"status unavailable (HTTP {status})" if status else "status unavailable (portal unreachable)"
    try:
        latest = json.loads(resp)
    except ValueError:
        return "status unavailable (unreadable answer)"
    if not isinstance(latest, dict) or not latest:
        return "no submission yet"
    codes = [s.get("code", "") if isinstance(s, dict) else _last_segment(s)
             for s in latest.get("submissionStatus") or []]
    label = f"submission {latest.get('submissionId', '?')}"
    if latest.get("version"):
        label += f" (version {latest['version']})"
    return f"{label}: {describe_status(codes)}"


def suggest_acronym(w3id: str, ontology: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Z0-9]", "", (w3id + ontology).upper())
    if not base[:1].isalpha():
        base = "O" + base
    base = base[:16]
    if base not in taken:
        return base
    n = 2
    while True:
        candidate = base[: 16 - len(str(n))] + str(n)
        if candidate not in taken:
            return candidate
        n += 1


def submission_body(contact_name: str, contact_email: str, pull_location: str,
                    homepage: str, description: str, released: str, version: str = "",
                    status: str = "production") -> dict:
    # No `uri`: BioPortal rejects it as a JSON string ("must be RDF::URI") and reads the
    # ontology IRI from the file.
    body = {
        "hasOntologyLanguage": "OWL",
        "status": status,
        "released": released,
        "contact": [{"name": contact_name, "email": contact_email}],
        "pullLocation": pull_location,
        "homepage": homepage,
    }
    if description:
        body["description"] = description
    if version:
        body["version"] = version
    return body


def _send(account: PortalAccount, apikey: str, http: Http, method: str, path: str,
          body: dict | None, ok: tuple[int, ...]) -> tuple[int, bytes]:
    data = json.dumps(body).encode() if body is not None else None
    status, resp = http(method, account.api + path, _headers(apikey, body is not None), data)
    if status not in ok:
        detail = resp.decode("utf-8", "replace")[:300] if resp else ""
        raise RegistrationError(
            f"{method} {path}: " + (f"HTTP {status} {detail}".strip() if status else f"{account.api} could not be reached")
        )
    return status, resp


def register(account: PortalAccount, apikey: str, http: Http, index: PortalIndex, acronym: str,
             name: str, submission: dict, iri: str = "") -> str:
    """Create the ontology and its first submission, or refresh one we administer.

    ``iri`` is the ontology's IRI: BioPortal reports it as the pullLocation once it has
    processed a submission, so it counts as the same location."""
    path = f"/ontologies/{acronym}"
    if acronym not in index.entries:
        # The listing leaves out ontologies that have no submission yet (such as one whose
        # first submission failed), so ask for this acronym before creating it.
        status, resp = http("GET", account.api + path + "?display=acronym,name,administeredBy",
                            _headers(apikey), None)
        if status == 200:
            try:
                found = json.loads(resp)
                admins = {_last_segment(a) for a in found.get("administeredBy") or []}
                index.entries[acronym] = (str(found.get("name") or ""), admins)
            except (ValueError, AttributeError):
                raise RegistrationError(f"GET {path}: unreadable answer") from None
    if acronym in index.entries:
        if account.user not in index.entries[acronym][1]:
            raise RegistrationError(f"{acronym} is administered by someone else")
        status, resp = http("GET", account.api + path + "/latest_submission?display=pullLocation,version",
                            _headers(apikey), None)
        try:
            latest = json.loads(resp) if status == 200 else {}
            current = (latest.get("pullLocation"), latest.get("version"))
        except (ValueError, AttributeError):
            current = (None, None)
        # A pull keeps the latest submission's metadata, so a new version (or URL) needs a
        # new submission; otherwise asking the portal to pull now is enough.
        same_version = "version" not in submission or current[1] == submission["version"]
        same_url = current[0] == submission["pullLocation"] or bool(
            iri and current[0] and same_or_inside(current[0], iri) and same_or_inside(iri, current[0]))
        if same_url and same_version:
            _send(account, apikey, http, "POST", path + "/pull", None, (200, 201, 202, 204))
            return "refresh requested"
        if current == (None, None):
            reason = "no earlier submission"
        elif not same_url:
            reason = f"URL {current[0] or 'none'} -> {submission['pullLocation']}"
        else:
            reason = f"version {current[1] or 'none'} -> {submission['version']}"
        _send(account, apikey, http, "POST", path + "/submissions", submission, (200, 201))
        return f"new submission ({reason})"
    _send(account, apikey, http, "PUT", path,
          {"acronym": acronym, "name": name, "administeredBy": [account.user]}, (200, 201))
    _send(account, apikey, http, "POST", path + "/submissions", submission, (200, 201))
    return "registered"
