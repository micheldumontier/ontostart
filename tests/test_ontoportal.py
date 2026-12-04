import json

import pytest

from ontostart import ontoportal as op
from ontostart.config import PortalAccount
from ontostart.registries import SourceError

API = "https://data.example.org"
ACCOUNT = PortalAccount("bioportal", "jdoe", API)
NS = "https://w3id.org/onto/"
ONTOLOGIES = API + "/ontologies?display=acronym,name,administeredBy&include_views=true"
SUBMISSIONS = API + "/submissions?display=uri,ontology&include_status=RDF"
ONE = API + "/ontologies/NEWONE?display=acronym,name,administeredBy"


def fake(responses):
    """Http answering {(method, url): (status, body)}; records calls; anything else is 404."""
    calls = []

    def http(method, url, headers=None, data=None):
        calls.append((method, url, headers or {}, json.loads(data) if data else None))
        status, body = responses.get((method, url), (404, b""))
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()

    http.calls = calls
    return http


LISTING = [
    {"acronym": "MINE", "name": "My Ontology", "administeredBy": [API + "/users/jdoe"]},
    {"acronym": "PIZZA", "name": "Pizza Ontology", "administeredBy": [API + "/users/someone"]},
]
SUBS = [
    {"uri": "https://w3id.org/onto/mine/", "ontology": {"acronym": "MINE"}},
    {"uri": "https://w3id.org/onto/stolen/", "@id": API + "/ontologies/OTHER/submissions/3"},
    {"uri": "http://www.co-ode.org/ontologies/pizza/pizza.owl", "ontology": {"acronym": "PIZZA"}},
]


def index():
    return op.load_index(ACCOUNT, "K", fake({("GET", ONTOLOGIES): (200, LISTING),
                                             ("GET", SUBMISSIONS): (200, SUBS)}), with_uris=True)


def test_load_index_parses_entries_admins_and_uris():
    http = fake({("GET", ONTOLOGIES): (200, LISTING), ("GET", SUBMISSIONS): (200, SUBS)})
    idx = op.load_index(ACCOUNT, "K", http, with_uris=True)
    assert idx.entries == {"MINE": ("My Ontology", {"jdoe"}), "PIZZA": ("Pizza Ontology", {"someone"})}
    assert ("OTHER", "https://w3id.org/onto/stolen/") in idx.uris and len(idx.uris) == 3
    assert all(c[2]["Authorization"] == "apikey token=K" for c in http.calls)


def test_load_index_without_uris_makes_one_call():
    http = fake({("GET", ONTOLOGIES): (200, LISTING)})
    assert op.load_index(ACCOUNT, "K", http, with_uris=False).uris == []
    assert len(http.calls) == 1


@pytest.mark.parametrize("status, body", [(401, b"{}"), (0, b""), (200, b"<html>")])
def test_load_index_failure_is_a_source_error(status, body):
    with pytest.raises(SourceError):
        op.load_index(ACCOUNT, "K", fake({("GET", ONTOLOGIES): (status, body)}), with_uris=False)


def test_acronym_taken_by_someone_else_is_a_conflict_with_a_suggestion():
    f = op.entry_findings(ACCOUNT, index(), "PIZZA", "Jane's Pizza", suggestion="ONTOPIZZA")
    assert [x.level for x in f] == ["conflict"]
    assert "PIZZA" in f[0].message and "Pizza Ontology" in f[0].message and "ONTOPIZZA" in f[0].message


def test_our_acronym_is_information():
    assert [x.level for x in op.entry_findings(ACCOUNT, index(), "MINE", "My Ontology")] == ["info"]


def test_free_acronym_has_no_findings():
    assert op.entry_findings(ACCOUNT, index(), "NEWONE", "Brand New") == []


def test_name_used_by_another_ontology_is_a_conflict():
    f = op.entry_findings(ACCOUNT, index(), "NEWONE", "Pizza Ontology")
    assert [x.level for x in f] == ["conflict"] and "Pizza Ontology" in f[0].message


def test_foreign_entry_inside_our_namespace_is_a_conflict():
    f = op.namespace_findings(ACCOUNT, index(), NS)
    assert [(x.level, x.source) for x in f] == [("conflict", "bioportal")]
    assert "OTHER" in f[0].message and "https://w3id.org/onto/stolen/" in f[0].message


@pytest.mark.parametrize("taken, expected", [
    (set(), "ONTOSTARTPIZZA"),
    ({"ONTOSTARTPIZZA"}, "ONTOSTARTPIZZA2"),
    ({"ONTOSTARTPIZZA", "ONTOSTARTPIZZA2"}, "ONTOSTARTPIZZA3"),
])
def test_suggest_acronym(taken, expected):
    assert op.suggest_acronym("ontostart", "pizza", taken) == expected


def test_suggest_acronym_trims_to_sixteen_and_starts_with_a_letter():
    s = op.suggest_acronym("my-long-namespace", "ontology", {"MYLONGNAMESPACEO"})
    assert s == "MYLONGNAMESPACE2" and len(s) == 16
    assert op.suggest_acronym("4d", "x", set()) == "O4DX"


SUB = op.submission_body("Jane", "jane@example.org", "https://w3id.org/onto/new/new.ttl",
                         "https://p.example/new/", "", "2026-12-03T00:00:00Z")


def test_submission_body():
    assert SUB == {
        "hasOntologyLanguage": "OWL", "status": "production", "released": "2026-12-03T00:00:00Z",
        "contact": [{"name": "Jane", "email": "jane@example.org"}],
        "pullLocation": "https://w3id.org/onto/new/new.ttl", "homepage": "https://p.example/new/",
    }
    # BioPortal rejects a JSON string for `uri` ("must be RDF::URI", found on the first real
    # registration) and reads the ontology IRI from the file anyway, so it is not sent.
    assert "URI" not in SUB and "uri" not in SUB
    assert op.submission_body("J", "j@x", "u", "h", "About it", "t")["description"] == "About it"


def test_register_new_ontology_creates_then_submits():
    http = fake({("PUT", API + "/ontologies/NEWONE"): (201, {}),
                 ("POST", API + "/ontologies/NEWONE/submissions"): (201, {})})
    assert op.register(ACCOUNT, "K", http, index(), "NEWONE", "Brand New", SUB) == "registered"
    lookup, *writes = http.calls
    assert (lookup[0], lookup[1]) == ("GET", ONE)  # not listed, so looked up first (404 here)
    (m1, _, h1, b1), (m2, _, _, b2) = writes
    assert (m1, b1) == ("PUT", {"acronym": "NEWONE", "name": "Brand New", "administeredBy": ["jdoe"]})
    assert h1["Authorization"] == "apikey token=K" and h1["Content-Type"] == "application/json"
    assert (m2, b2) == ("POST", SUB)


def test_register_ours_with_same_pull_location_requests_a_refresh():
    http = fake({("GET", API + "/ontologies/MINE/latest_submission?display=pullLocation,version"):
                 (200, {"pullLocation": SUB["pullLocation"]}),
                 ("POST", API + "/ontologies/MINE/pull"): (204, b"")})
    assert op.register(ACCOUNT, "K", http, index(), "MINE", "My Ontology", SUB) == "refresh requested"
    assert [c[0] for c in http.calls] == ["GET", "POST"]


def test_register_ours_with_moved_pull_location_submits_again():
    http = fake({("GET", API + "/ontologies/MINE/latest_submission?display=pullLocation,version"):
                 (200, {"pullLocation": "https://old.example/mine.ttl"}),
                 ("POST", API + "/ontologies/MINE/submissions"): (201, {})})
    assert op.register(ACCOUNT, "K", http, index(), "MINE", "My Ontology", SUB) == \
        "new submission (URL https://old.example/mine.ttl -> https://w3id.org/onto/new/new.ttl)"


@pytest.mark.parametrize("status", [409, 500, 0])
def test_register_failure_raises(status):
    http = fake({("PUT", API + "/ontologies/NEWONE"): (status, b'{"errors": ["nope"]}')})
    with pytest.raises(op.RegistrationError, match=str(status) if status else "reached"):
        op.register(ACCOUNT, "K", http, index(), "NEWONE", "Brand New", SUB)


def test_register_refuses_an_acronym_administered_by_someone_else():
    http = fake({})
    with pytest.raises(op.RegistrationError, match="PIZZA"):
        op.register(ACCOUNT, "K", http, index(), "PIZZA", "Jane's Pizza", SUB)
    assert http.calls == []


def test_a_failed_submissions_listing_keeps_the_entries():
    # Review: the slow /submissions call failing dropped the whole index, so nothing registered.
    http = fake({("GET", ONTOLOGIES): (200, LISTING), ("GET", SUBMISSIONS): (504, b"")})
    idx = op.load_index(ACCOUNT, "K", http, with_uris=True)
    assert set(idx.entries) == {"MINE", "PIZZA"} and idx.uris == []
    assert "504" in idx.uris_error



def test_register_finds_our_entry_missing_from_the_listing():
    # Found on BioPortal: an ontology without a submission is left out of /ontologies, so a
    # registration whose submission failed looked free and the next PUT got 409.
    http = fake({("GET", ONE): (200, {"acronym": "NEWONE", "name": "Brand New",
                                      "administeredBy": [API + "/users/jdoe"]}),
                 ("POST", API + "/ontologies/NEWONE/submissions"): (201, {})})
    assert op.register(ACCOUNT, "K", http, index(), "NEWONE", "Brand New", SUB) == "new submission (no earlier submission)"
    assert "PUT" not in [c[0] for c in http.calls]


def test_register_refuses_an_unlisted_entry_of_someone_else():
    http = fake({("GET", ONE): (200, {"acronym": "NEWONE", "administeredBy": [API + "/users/bob"]})})
    with pytest.raises(op.RegistrationError, match="NEWONE"):
        op.register(ACCOUNT, "K", http, index(), "NEWONE", "Brand New", SUB)
    assert "PUT" not in [c[0] for c in http.calls]


def test_submission_body_carries_the_version():
    # Found on BioPortal: without it the submission's version shows as "unknown".
    body = op.submission_body("J", "j@x", "u", "h", "", "t", version="1.0.3")
    assert body["version"] == "1.0.3"
    assert "version" not in op.submission_body("J", "j@x", "u", "h", "", "t")


def test_register_submits_again_when_the_version_changed():
    # A pull keeps the previous submission's metadata, so a new version needs a submission.
    latest = API + "/ontologies/MINE/latest_submission?display=pullLocation,version"
    sub = {**SUB, "version": "1.0.3"}
    http = fake({("GET", latest): (200, {"pullLocation": SUB["pullLocation"], "version": "1.0.2"}),
                 ("POST", API + "/ontologies/MINE/submissions"): (201, {})})
    assert op.register(ACCOUNT, "K", http, index(), "MINE", "My Ontology", sub) == "new submission (version 1.0.2 -> 1.0.3)"
    http = fake({("GET", latest): (200, {"pullLocation": SUB["pullLocation"], "version": "1.0.3"}),
                 ("POST", API + "/ontologies/MINE/pull"): (204, b"")})
    assert op.register(ACCOUNT, "K", http, index(), "MINE", "My Ontology", sub) == "refresh requested"


@pytest.mark.parametrize("codes, expected", [
    (["UPLOADED"], "waiting to be processed"),
    (["UPLOADED", "RDF", "RDF_LABELS"], "parsed"),
    (["UPLOADED", "RDF", "RDF_LABELS", "INDEXED", "METRICS"], "parsed and indexed"),
    (["UPLOADED", "ERROR_RDF"], "error: ERROR_RDF"),
    (["UPLOADED", "RDF", "ERROR_INDEXED", "ERROR_METRICS"], "parsed; error: ERROR_INDEXED, ERROR_METRICS"),
])
def test_describe_status(codes, expected):
    assert op.describe_status(codes) == expected


LATEST_STATUS = API + "/ontologies/MINE/latest_submission?display=version,submissionStatus,submissionId"


@pytest.mark.parametrize("status_field", [
    [{"code": "UPLOADED"}, {"code": "RDF"}],
    ["http://data.bioontology.org/submission_statuses/UPLOADED", "http://data.bioontology.org/submission_statuses/RDF"],
])
def test_latest_status(status_field):
    http = fake({("GET", LATEST_STATUS): (200, {"submissionId": 2, "version": "1.0.3", "submissionStatus": status_field})})
    assert op.latest_status(ACCOUNT, "K", http, "MINE") == "submission 2 (version 1.0.3): parsed"


@pytest.mark.parametrize("status, body, expected", [
    (200, {}, "no submission yet"),
    (404, b"", "no submission yet"),
    (500, b"", "status unavailable (HTTP 500)"),
])
def test_latest_status_without_a_submission(status, body, expected):
    assert op.latest_status(ACCOUNT, "K", fake({("GET", LATEST_STATUS): (status, body)}), "MINE") == expected


def test_register_treats_the_ontology_iri_as_the_same_pull_location():
    # Found on BioPortal: after processing, the latest submission reports the ontology IRI
    # as its pullLocation, so every publish looked like a moved URL and submitted again.
    latest = API + "/ontologies/MINE/latest_submission?display=pullLocation,version"
    http = fake({("GET", latest): (200, {"pullLocation": "https://w3id.org/onto/new/", "version": "1.0.3"}),
                 ("POST", API + "/ontologies/MINE/pull"): (204, b"")})
    sub = {**SUB, "version": "1.0.3"}
    assert op.register(ACCOUNT, "K", http, index(), "MINE", "My Ontology", sub,
                       iri="https://w3id.org/onto/new/") == "refresh requested"


def test_requests_bypass_the_portal_response_cache():
    # Found on BioPortal: its API caches responses per URL (Rack::Cache, allow_reload), and
    # two latest_submission URLs disagreed about the latest version.
    http = fake({("GET", ONTOLOGIES): (200, LISTING), ("GET", SUBMISSIONS): (200, SUBS)})
    op.load_index(ACCOUNT, "K", http, with_uris=True)
    op.latest_status(ACCOUNT, "K", http, "MINE")
    assert all(c[2].get("Cache-Control") == "no-cache" for c in http.calls)


def test_submission_status_follows_the_ontology_status():
    assert op.submission_body("J", "j@x", "u", "h", "", "t", status="alpha")["status"] == "alpha"
    assert op.submission_body("J", "j@x", "u", "h", "", "t")["status"] == "production"


def test_name_used_by_another_ontology_of_yours_says_so():
    f = op.entry_findings(ACCOUNT, index(), "NEWONE", "My Ontology")
    assert [x.level for x in f] == ["conflict"]
    assert "used by MINE, which is also yours" in f[0].message
