import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ontostart import registries as r

NS = "https://w3id.org/onto/"
OURS = ["https://w3id.org/onto/pizza/"]
CONTENTS = "https://api.github.com/repos/perma-id/w3id.org/contents/ids/onto"
RAW = CONTENTS + "/"


def fake(responses):
    """An Http answering from {url: (status, body)}; other URLs are 404. Records calls."""
    calls = []

    def http(method, url, headers=None, data=None):
        calls.append((method, url, headers or {}, data))
        status, body = responses.get(url, (404, b""))
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()

    http.calls = calls
    return http


def levels(findings):
    return [(f.level, f.source) for f in findings]


def test_same_or_inside_ignores_scheme_and_respects_path_boundaries():
    assert r.same_or_inside("http://w3id.org/onto/", NS)  # Review Focus 5
    assert r.same_or_inside("https://w3id.org/onto/pizza#x", NS)
    assert r.same_or_inside("https://w3id.org/onto", NS)
    assert not r.same_or_inside("https://w3id.org/ontology/", NS)


def test_entry_inside_our_namespace_but_not_ours_is_a_conflict():
    f = r.overlap_findings("Bioregistry", NS, OURS, [("x", "https://w3id.org/onto/other/")], claimed=True)
    assert levels(f) == [("conflict", "Bioregistry")]
    assert "x" in f[0].message and "https://w3id.org/onto/other/" in f[0].message


def test_entry_for_our_ontology_or_namespace_is_information():
    entries = [("pz", "https://w3id.org/onto/pizza/"), ("pzh", "https://w3id.org/onto/pizza#"),
               ("onto", "http://w3id.org/onto/")]
    f = r.overlap_findings("Bioregistry", NS, OURS, entries, claimed=True)
    assert [x.level for x in f] == ["info"] * 3


def test_our_namespace_inside_theirs_is_a_conflict():
    f = r.overlap_findings("prefix.cc", "https://w3id.org/onto/sub/", [], [("o", "https://w3id.org/onto/")],
                           claimed=True)
    assert levels(f) == [("conflict", "prefix.cc")]


def test_hosting_roots_are_ignored():
    entries = [("w3id", "https://w3id.org/"), ("w", "http://w3id.org")]
    assert r.overlap_findings("Bioregistry", NS, OURS, entries, claimed=False) == []


def test_before_the_name_is_claimed_every_overlap_is_a_conflict():
    f = r.overlap_findings("Bioregistry", NS, [], [("onto", "https://w3id.org/onto/")], claimed=False)
    assert levels(f) == [("conflict", "Bioregistry")]


def test_unrelated_entries_are_ignored():
    assert r.overlap_findings("Bioregistry", NS, OURS, [("go", "http://purl.obolibrary.org/obo/GO_")],
                              claimed=False) == []


def test_prefix_used_for_another_namespace_is_a_warning():
    entries = [("ONTO", "http://example.org/onto#"), ("onto", "https://w3id.org/onto/")]
    f = r.prefix_findings("prefix.cc", "onto", NS, entries)
    assert levels(f) == [("warning", "prefix.cc")]
    assert "http://example.org/onto#" in f[0].message


def test_bioregistry_entries_include_synonyms():
    epm = [{"prefix": "a", "prefix_synonyms": ["A2"], "uri_prefix": "http://a/",
            "uri_prefix_synonyms": ["https://a/"], "pattern": None}]
    entries = r.bioregistry_entries(fake({r.BIOREGISTRY: (200, epm)}))
    assert set(entries) == {("a", "http://a/"), ("a", "https://a/"), ("A2", "http://a/")}


def test_prefixcc_entries():
    entries = r.prefixcc_entries(fake({r.PREFIXCC: (200, {"foaf": "http://xmlns.com/foaf/0.1/"})}))
    assert entries == [("foaf", "http://xmlns.com/foaf/0.1/")]


@pytest.mark.parametrize("status, body", [(500, b""), (200, b"<html>nope</html>"), (200, b"[1, 2]")])
def test_bad_source_raises_source_error(status, body):
    with pytest.raises(r.SourceError):
        r.prefixcc_entries(fake({r.PREFIXCC: (status, body)}))


def test_w3id_free():
    assert r.w3id_claim("onto", "alice/repo", "https://alice.github.io/repo", fake({})) == ("free", [])


def test_w3id_ours_by_readme():
    http = fake({CONTENTS: (200, [{"name": "README.md"}, {"name": ".htaccess"}]),
                 RAW + "README.md": (200, b"Maintained at https://github.com/Alice/Repo by @alice"),
                 RAW + ".htaccess": (200, b"RewriteRule ^ https://example.org/ [R=303,L]")})
    state, findings = r.w3id_claim("onto", "alice/repo", "https://alice.github.io/repo", http)
    assert state == "ours" and levels(findings) == [("info", "w3id.org")]


def test_w3id_ours_by_htaccess_after_a_rename():  # Review Focus 4
    http = fake({CONTENTS: (200, [{"name": "README.md"}, {"name": ".htaccess"}]),
                 RAW + "README.md": (200, b"https://github.com/alice/old-name"),
                 RAW + ".htaccess": (200, b"RewriteRule ^ https://alice.github.io/repo/ [R=303,L]")})
    assert r.w3id_claim("onto", "alice/new-name", "https://alice.github.io/repo", http)[0] == "ours"


def test_w3id_taken():
    http = fake({CONTENTS: (200, [{"name": ".htaccess"}]),
                 RAW + ".htaccess": (200, b"RewriteRule ^ https://bob.example/ [R=303,L]")})
    state, findings = r.w3id_claim("onto", "alice/repo", "https://alice.github.io/repo", http)
    assert state == "taken" and levels(findings) == [("conflict", "w3id.org")]


def test_w3id_sends_the_token():
    http = fake({})
    r.w3id_claim("onto", "alice/repo", "", http, token="T")
    assert http.calls[0][2]["Authorization"] == "Bearer T"


def test_open_source_findings_keep_going_when_one_source_fails():  # Review Focus 1
    http = fake({r.PREFIXCC: (200, b"<html>"),
                 r.BIOREGISTRY: (200, [{"prefix": "x", "uri_prefix": "https://w3id.org/onto/x/"}])})
    f = r.open_source_findings("onto", OURS, "alice/repo", "https://alice.github.io/repo", http)
    assert ("warning", "prefix.cc") in levels(f)
    assert ("conflict", "Bioregistry") in levels(f)  # unclaimed name: any overlap conflicts


def test_unreachable_w3id_is_a_warning_and_not_a_false_conflict():
    http = fake({CONTENTS: (0, b""), r.BIOREGISTRY: (200, [{"prefix": "onto", "uri_prefix": NS}]),
                 r.PREFIXCC: (200, {})})
    f = r.open_source_findings("onto", OURS, "alice/repo", "", http)
    assert levels(f) == [("warning", "w3id.org"), ("info", "Bioregistry")]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        code = 200 if self.path == "/ok" else 404
        self.send_response(code)
        self.end_headers()
        self.wfile.write(b"hello" if code == 200 else b"missing")

    def log_message(self, *a):
        pass


@pytest.mark.real_http
def test_http_returns_status_and_body_and_zero_when_unreachable():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert r.http("GET", base + "/ok") == (200, b"hello")
        assert r.http("GET", base + "/nope") == (404, b"missing")
    finally:
        server.shutdown()
        server.server_close()
    assert r.http("GET", base + "/ok", timeout=2)[0] == 0


def test_name_taken_on_w3id_makes_registry_overlaps_conflicts():
    # Found live with "aio": w3id.org says the name is someone else's, so a Bioregistry entry
    # for exactly that namespace is theirs too, not ours.
    http = fake({CONTENTS: (200, [{"name": ".htaccess"}]), RAW + ".htaccess": (200, b"https://bob.example/"),
                 r.BIOREGISTRY: (200, [{"prefix": "onto", "uri_prefix": NS}]), r.PREFIXCC: (200, {})})
    f = r.open_source_findings("onto", [], "alice/repo", "https://alice.github.io/repo", http)
    assert levels(f) == [("conflict", "w3id.org"), ("conflict", "Bioregistry")]


def test_prefix_warnings_ignore_curies_and_resolver_urls_and_say_it_once():
    # Found live: Bioregistry lists "AIO:", "aio:" and https://bioregistry.io/aio: as synonyms.
    entries = [("onto", "ONTO:"), ("onto", "onto:"), ("onto", "http://bioregistry.io/onto:"),
               ("onto", "https://bioregistry.io/onto:"), ("onto", "http://example.org/a#"),
               ("onto", "http://example.org/b#")]
    f = r.prefix_findings("Bioregistry", "onto", NS, entries)
    assert len(f) == 1 and "http://example.org/a#" in f[0].message


def test_one_overlap_finding_per_prefix_and_plain_words_for_an_exact_match():
    entries = [("onto", "https://w3id.org/onto/"), ("onto", "http://w3id.org/onto/"),
               ("ONTO", "https://w3id.org/onto/")]
    f = r.overlap_findings("Bioregistry", NS, [], entries, claimed=False)
    assert len(f) == 1
    assert f[0].message == "prefix 'onto' already uses your namespace https://w3id.org/onto/"


def test_w3id_file_unreadable_is_a_warning_not_a_conflict():
    # Review: a 429 on the README made the collection's own name look taken.
    http = fake({CONTENTS: (200, [{"name": "README.md"}]), RAW + "README.md": (429, b""),
                 r.BIOREGISTRY: (200, []), r.PREFIXCC: (200, {})})
    with pytest.raises(r.SourceError):
        r.w3id_claim("onto", "alice/repo", "https://alice.github.io/repo", http)
    f = r.open_source_findings("onto", [], "alice/repo", "https://alice.github.io/repo", http)
    assert levels(f) == [("warning", "w3id.org")]


def test_w3id_files_are_read_through_the_api_with_the_token():
    http = fake({CONTENTS: (200, [{"name": "README.md"}]),
                 RAW + "README.md": (200, b"https://github.com/alice/repo")})
    assert r.w3id_claim("onto", "alice/repo", "", http, token="T")[0] == "ours"
    headers = http.calls[1][2]
    assert http.calls[1][1] == RAW + "README.md"
    assert headers["Authorization"] == "Bearer T" and headers["Accept"] == "application/vnd.github.raw"


@pytest.mark.real_http
def test_http_never_raises(monkeypatch):
    # Review: a URL without a scheme, or a body cut off mid-read, raised instead of returning 0.
    import http.client
    import urllib.request
    assert r.http("GET", "data.example.org/ontologies") == (0, b"")

    def cut_off(*a, **k):
        raise http.client.IncompleteRead(b"partial")

    monkeypatch.setattr(r, "_open", cut_off)
    assert r.http("GET", "https://example.org/") == (0, b"")


def test_w3id_readme_must_name_exactly_this_repository():
    http = fake({CONTENTS: (200, [{"name": "README.md"}]),
                 RAW + "README.md": (200, b"Maintained at https://github.com/alice/repo-tools")})
    assert r.w3id_claim("onto", "alice/repo", "", http)[0] == "taken"
    http = fake({CONTENTS: (200, [{"name": "README.md"}]),
                 RAW + "README.md": (200, b"Maintained at https://github.com/alice/repo.")})
    assert r.w3id_claim("onto", "alice/repo", "", http)[0] == "ours"


def test_host_names_compare_regardless_of_case():
    assert r.same_or_inside("https://W3ID.org/onto/x", NS)
    assert not r.same_or_inside("https://w3id.org/ONTO/x", NS)  # paths stay case-sensitive
    http = fake({CONTENTS: (200, [{"name": ".htaccess"}]),
                 RAW + ".htaccess": (200, b"RewriteRule ^ https://Alice.GitHub.io/repo/ [R=303,L]")})
    assert r.w3id_claim("onto", "", "https://alice.github.io/repo", http)[0] == "ours"


def _server(handler):
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


@pytest.mark.real_http
def test_http_drops_the_key_when_a_redirect_changes_host():
    seen = []

    class Target(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    target, target_url = _server(Target)

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            # /away goes to another host:port; /near stays on this one
            location = f"{target_url}/landed" if self.path == "/away" else "/stay"
            if self.path == "/stay":
                seen.append((self.path, self.headers.get("Authorization")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
                return
            self.send_response(302)
            self.send_header("Location", location)
            self.end_headers()

        def log_message(self, *a):
            pass

    redirect, redirect_url = _server(Redirect)
    try:
        key = {"Authorization": "apikey token=SECRET"}
        assert r.http("GET", redirect_url + "/away", key)[0] == 200
        assert r.http("GET", redirect_url + "/near", key)[0] == 200
    finally:
        for s in (target, redirect):
            s.shutdown()
            s.server_close()
    assert seen == [("/landed", None), ("/stay", "apikey token=SECRET")]
