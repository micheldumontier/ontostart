import json
import shutil
from pathlib import Path

import pytest

from conftest import CONFIG
from ontostart import registries
from ontostart.cli import main

API = "https://data.bioontology.org"
ONTOLOGIES = API + "/ontologies?display=acronym,name,administeredBy&include_views=true"
SUBMISSIONS = API + "/submissions?display=uri,ontology&include_status=RDF"
CONTENTS = "https://api.github.com/repos/perma-id/w3id.org/contents/ids/{}"
RAW = CONTENTS + "/README.md"
PIZZA_TTL = "https://w3id.org/ontostart/pizza/pizza.ttl"

PORTAL_CONFIG = CONFIG + """\
  pizza:
    ontoportal:
      bioportal: OSPIZZA
ontoportal:
  contact: {name: Jane Doe, email: jane@example.org}
  accounts:
    bioportal: jdoe
"""


def fake(responses):
    calls = []

    def http(method, url, headers=None, data=None):
        calls.append((method, url, headers or {}, json.loads(data) if data else None))
        status, body = responses.get((method, url), (404, b""))
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()

    http.calls = calls
    return http


def world(extra=None):
    """The outside world for the ontostart collection: w3id name is ours, registries clean."""
    responses = {
        ("GET", CONTENTS.format("ontostart")): (200, [{"name": "README.md"}]),
        ("GET", RAW.format("ontostart")): (200, b"https://github.com/micheldumontier/ontostart"),
        ("GET", registries.BIOREGISTRY): (200, []),
        ("GET", registries.PREFIXCC): (200, {}),
        ("GET", ONTOLOGIES): (200, [{"acronym": "PIZZA", "name": "Pizza Ontology",
                                     "administeredBy": [API + "/users/someone"]}]),
        ("GET", SUBMISSIONS): (200, []),
        ("HEAD", PIZZA_TTL): (200, b""),
        ("PUT", API + "/ontologies/OSPIZZA"): (201, {}),
        ("POST", API + "/ontologies/OSPIZZA/submissions"): (201, {}),
    }
    responses.update(extra or {})
    return fake(responses)


@pytest.fixture
def portal_repo(repo, monkeypatch):
    (repo / "ontostart.yaml").write_text(PORTAL_CONFIG)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GITHUB_REPOSITORY", "micheldumontier/ontostart")
    for var in ("ONTOPORTAL_APIKEYS", "GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "GITHUB_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    return repo


def use(monkeypatch, http):
    monkeypatch.setattr(registries, "http", http)
    return http


def plan(repo):
    from ontostart.config import load_config
    from ontostart.targets import make_plan
    p = make_plan(repo, load_config(repo / "ontostart.yaml"), "main", "workflow_dispatch", None)
    return json.dumps({"targets": [t.to_json() for t in p.targets]})


def test_clashes_clean_collection_exits_zero(portal_repo, monkeypatch, capsys):
    use(monkeypatch, world())
    assert main(["clashes"]) == 0
    assert "conflict" not in capsys.readouterr().out


def test_clashes_reports_a_registry_entry_inside_the_namespace(portal_repo, monkeypatch, capsys):
    use(monkeypatch, world({("GET", registries.BIOREGISTRY):
                              (200, [{"prefix": "xyz", "uri_prefix": "https://w3id.org/ontostart/xyz/"}])}))
    assert main(["clashes"]) == 1
    assert "conflict: [Bioregistry]" in capsys.readouterr().out


def test_clashes_checks_portals_only_with_a_key(portal_repo, monkeypatch, capsys):
    http = use(monkeypatch, world({("GET", ONTOLOGIES): (200, [
        {"acronym": "OSPIZZA", "name": "x", "administeredBy": [API + "/users/someone"]}])}))
    assert main(["clashes"]) == 0
    assert not any(API in c[1] for c in http.calls)
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["clashes"]) == 1
    out = capsys.readouterr().out
    assert "acronym OSPIZZA is taken" in out and "ONTOSTARTPIZZA is free" in out


def test_clashes_annotates_in_github_actions(portal_repo, monkeypatch, capsys):
    use(monkeypatch, world({("GET", registries.PREFIXCC): (500, b"")}))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert main(["clashes"]) == 0
    assert "::warning title=prefix.cc::" in capsys.readouterr().out


def test_register_registers_a_free_acronym_at_the_w3id_url(portal_repo, monkeypatch, tmp_path):
    http = use(monkeypatch, world())
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza sandbox-testo suloized-pizza"]) == 0
    puts = [c for c in http.calls if c[0] == "PUT"]
    assert [c[3] for c in puts] == [{"acronym": "OSPIZZA", "name": "pizza", "administeredBy": ["jdoe"]}]
    sub = next(c[3] for c in http.calls if c[0] == "POST")
    assert sub["pullLocation"] == PIZZA_TTL and "URI" not in sub
    assert sub["contact"] == [{"name": "Jane Doe", "email": "jane@example.org"}]
    assert sub["homepage"] == "https://micheldumontier.github.io/ontostart/pizza/"
    text = summary.read_text()
    assert "OSPIZZA" in text and "registered" in text


def test_register_falls_back_to_the_pages_url(portal_repo, monkeypatch):
    http = use(monkeypatch, world({("HEAD", PIZZA_TTL): (404, b"")}))
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    sub = next(c[3] for c in http.calls if c[0] == "POST")
    assert sub["pullLocation"] == "https://micheldumontier.github.io/ontostart/pizza/versions/latest/pizza.ttl"


def test_register_only_deployed_listed_ontologies(portal_repo, monkeypatch):
    http = use(monkeypatch, world())
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "sandbox-testo suloized-pizza"]) == 0
    assert not [c for c in http.calls if c[0] in ("PUT", "POST")]


def test_register_skips_a_taken_acronym_and_fails_the_job(portal_repo, monkeypatch, capsys):
    http = use(monkeypatch, world({("GET", ONTOLOGIES): (200, [
        {"acronym": "OSPIZZA", "name": "x", "administeredBy": [API + "/users/someone"]}])}))
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 1
    assert not [c for c in http.calls if c[0] in ("PUT", "POST")]
    assert "acronym OSPIZZA is taken" in capsys.readouterr().out


def test_register_failure_is_a_warning(portal_repo, monkeypatch, capsys):
    use(monkeypatch, world({("PUT", API + "/ontologies/OSPIZZA"): (500, b"boom")}))
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    assert "HTTP 500" in capsys.readouterr().out


@pytest.mark.parametrize("keys", [None, "", "not json", '{"agroportal": "K"}', '["K"]'])
def test_register_without_a_usable_key_warns_and_succeeds(portal_repo, monkeypatch, capsys, keys):
    http = use(monkeypatch, world())
    if keys is not None:
        monkeypatch.setenv("ONTOPORTAL_APIKEYS", keys)
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    assert not any(API in c[1] for c in http.calls)
    assert "bioportal" in capsys.readouterr().out


TEMPLATE = Path(__file__).resolve().parent.parent / "template"


@pytest.fixture
def template_repo(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(TEMPLATE, root)
    return root


INIT = ["init", "--owner", "alice", "--repo", "r"]


def test_init_refuses_a_taken_w3id_name(template_repo, monkeypatch, capsys):
    use(monkeypatch, world())  # ids/ontostart belongs to micheldumontier/ontostart
    assert main(INIT + ["--w3id", "ontostart", "--root", str(template_repo)]) == 2
    assert "already claimed" in capsys.readouterr().err
    assert "CHANGEME" in (template_repo / "ontostart.yaml").read_text()


def test_init_accepts_a_free_name_and_prints_warnings(template_repo, monkeypatch, capsys):
    use(monkeypatch, world({("GET", registries.PREFIXCC): (0, b"")}))
    assert main(INIT + ["--w3id", "freename", "--root", str(template_repo)]) == 0
    assert "prefix.cc" in capsys.readouterr().err


def test_init_no_clash_check_makes_no_requests(template_repo, monkeypatch):
    http = use(monkeypatch, world())
    assert main(INIT + ["--w3id", "ontostart", "--root", str(template_repo), "--no-clash-check"]) == 0
    assert http.calls == []


def test_register_skips_when_the_name_is_used_by_another_ontology(portal_repo, monkeypatch, capsys):
    # The acronym is free, so only the clash check stops the registration.
    http = use(monkeypatch, world({("GET", ONTOLOGIES): (200, [
        {"acronym": "OTHER", "name": "pizza", "administeredBy": [API + "/users/someone"]}])}))
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 1
    assert not [c for c in http.calls if c[0] in ("PUT", "POST")]
    assert "the name 'pizza' is used by OTHER" in capsys.readouterr().out


def test_register_proceeds_when_the_submissions_listing_fails(portal_repo, monkeypatch, capsys):
    http = use(monkeypatch, world({("GET", SUBMISSIONS): (504, b"")}))
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    assert [c[0] for c in http.calls if c[0] in ("PUT", "POST")] == ["PUT", "POST"]
    assert "namespace check skipped" in capsys.readouterr().out


def test_register_survives_an_unparsable_ontology(portal_repo, monkeypatch, capsys):
    (portal_repo / "ontologies/pizza/pizza.ttl").write_text("this is @not turtle .")
    http = use(monkeypatch, world())
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    assert next(c[3] for c in http.calls if c[0] == "PUT")["name"] == "pizza"
    assert "could not be read" in capsys.readouterr().out


def test_init_rerun_with_a_new_owner_is_not_refused(template_repo, monkeypatch):
    # Review: the w3id folder still names the old repository until the w3id PR is redone.
    use(monkeypatch, world())
    assert main(INIT + ["--w3id", "freename", "--root", str(template_repo)]) == 0
    use(monkeypatch, world({("GET", CONTENTS.format("freename")): (200, [{"name": "README.md"}]),
                            ("GET", CONTENTS.format("freename") + "/README.md"): (200, b"https://github.com/alice/r")}))
    assert main(["init", "--owner", "bob", "--repo", "onto", "--w3id", "freename",
                 "--root", str(template_repo)]) == 0


def test_pull_location_of_a_root_ontology(portal_repo):
    from ontostart.config import load_config
    from ontostart.registration import pull_location
    from ontostart.targets import find_targets
    (portal_repo / "ontostart.yaml").write_text(
        PORTAL_CONFIG + "root_ontology:\n  target: pizza\n  term_prefix: PZ_\n")
    config = load_config(portal_repo / "ontostart.yaml")
    pizza = next(t for t in find_targets(portal_repo, config) if t.path == "pizza")
    http = fake({("HEAD", "https://w3id.org/ontostart/pizza.ttl"): (200, b"")})
    assert pull_location(config, pizza, http) == "https://w3id.org/ontostart/pizza.ttl"


def test_root_ontology_still_flags_foreign_entries_inside_the_namespace(portal_repo, monkeypatch, capsys):
    # Review: with the root ontology's IRI equal to the namespace, every entry inside it
    # looked like ours. Only the namespace itself and the term prefix are the root ontology's.
    (portal_repo / "ontostart.yaml").write_text(PORTAL_CONFIG + "root_ontology:\n  target: pizza\n  term_prefix: PZ_\n")
    use(monkeypatch, world({("GET", registries.BIOREGISTRY): (200, [
        {"prefix": "mine", "uri_prefix": "https://w3id.org/ontostart/PZ_"},
        {"prefix": "whole", "uri_prefix": "https://w3id.org/ontostart/"},
        {"prefix": "other", "uri_prefix": "https://w3id.org/ontostart/other/"}])}))
    assert main(["clashes"]) == 1
    out = capsys.readouterr().out
    assert "conflict: [Bioregistry] prefix 'other'" in out
    assert "info: [Bioregistry] prefix 'mine'" in out and "info: [Bioregistry] prefix 'whole'" in out


def test_register_sends_the_published_version_from_the_build_results(portal_repo, monkeypatch, tmp_path):
    http = use(monkeypatch, world())
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    results = tmp_path / "artifacts" / "ontology-pizza"
    results.mkdir(parents=True)
    (results / "result.json").write_text(json.dumps({"target": {"safe": "pizza"}, "version": "1.0.3"}))
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza",
                 "--results", str(tmp_path / "artifacts")]) == 0
    assert next(c[3] for c in http.calls if c[0] == "POST")["version"] == "1.0.3"


def test_register_reports_how_the_previous_submission_was_processed(portal_repo, monkeypatch, capsys, tmp_path):
    latest = API + "/ontologies/OSPIZZA/latest_submission"
    use(monkeypatch, world({
        ("GET", ONTOLOGIES): (200, [{"acronym": "OSPIZZA", "name": "pizza", "administeredBy": [API + "/users/jdoe"]}]),
        ("GET", latest + "?display=version,submissionStatus,submissionId"):
            (200, {"submissionId": 1, "version": "1.0.2", "submissionStatus": [{"code": "UPLOADED"}, {"code": "ERROR_RDF"}]}),
        ("GET", latest + "?display=pullLocation,version"): (200, {"pullLocation": "x", "version": "1.0.2"}),
        ("POST", API + "/ontologies/OSPIZZA/submissions"): (201, {})}))
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    out = capsys.readouterr().out
    assert "pizza -> bioportal OSPIZZA: new submission (URL x -> https://w3id.org/ontostart/pizza/pizza.ttl)" in out
    assert "before: submission 1 (version 1.0.2): error: ERROR_RDF" in out
    assert "error: ERROR_RDF" in summary.read_text()


def test_alias_and_legacy_root_namespaces_are_ours(portal_repo, monkeypatch, capsys):
    (portal_repo / "ontostart.yaml").write_text(PORTAL_CONFIG + "legacy_root: {path: main, name: ontostart}\n")
    use(monkeypatch, world({("GET", registries.BIOREGISTRY): (200, [
        {"prefix": "testo", "uri_prefix": "https://w3id.org/ontostart/testo/"},
        {"prefix": "old", "uri_prefix": "https://w3id.org/ontostart/main/"}])}))
    assert main(["clashes"]) == 0
    assert "conflict" not in capsys.readouterr().out


def test_a_listing_for_a_name_that_is_not_an_ontology_is_reported(portal_repo, monkeypatch, capsys):
    (portal_repo / "ontostart.yaml").write_text(PORTAL_CONFIG.replace("  pizza:\n    ontoportal:", "  piza:\n    ontoportal:"))
    use(monkeypatch, world())
    assert main(["clashes"]) == 0
    assert "warning: [bioportal] ontologies: piza is listed for bioportal" in capsys.readouterr().out


def test_annotations_are_escaped():
    from ontostart.registration import format_findings
    from ontostart.registries import Finding
    lines = format_findings([Finding("warning", "my:portal,1", "HTTP 500 <html>\nboom 100%\r")], github=True)
    assert lines[1] == "::warning title=my%3Aportal%2C1::HTTP 500 <html>%0Aboom 100%25%0D"


@pytest.mark.parametrize("plan_arg", ["not json", "{}", '{"targets": [{"name": "x"}]}'])
def test_register_with_a_bad_plan_is_an_error(portal_repo, monkeypatch, capsys, plan_arg):
    use(monkeypatch, world())
    assert main(["register", "--plan", plan_arg, "--deployed", "pizza"]) == 1
    assert "error:" in capsys.readouterr().err


def test_htaccess_checks_the_root_target_exists(repo, monkeypatch, capsys, tmp_path):
    (repo / "ontostart.yaml").write_text(CONFIG + "root_ontology:\n  target: nope\n  term_prefix: NOPE_\n")
    monkeypatch.chdir(repo)
    assert main(["htaccess", "--out", str(tmp_path / ".htaccess")]) == 1
    assert "nope" in capsys.readouterr().err and not (tmp_path / ".htaccess").exists()


def test_experimental_ontologies_are_submitted_as_alpha(portal_repo, monkeypatch):
    (portal_repo / "ontostart.yaml").write_text(PORTAL_CONFIG.replace(
        "  pizza:\n    ontoportal:", "  pizza:\n    status: experimental\n    ontoportal:"))
    http = use(monkeypatch, world())
    monkeypatch.setenv("ONTOPORTAL_APIKEYS", '{"bioportal": "K"}')
    assert main(["register", "--plan", plan(portal_repo), "--deployed", "pizza"]) == 0
    assert next(c[3] for c in http.calls if c[0] == "POST")["status"] == "alpha"
