import json
from pathlib import Path

import pytest

from ontostart.checks import CheckReport, ReasonResult
from ontostart.cli import main
from ontostart.site import SiteContext, build_site
from ontostart.targets import Target

IRI = "https://w3id.org/ontostart/pizza/"
TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
<%s> a owl:Ontology ; rdfs:label "%s" ; dcterms:description "A <pizza> ontology" ;
  dcterms:modified "2026-11-13" ; owl:versionInfo "1.0.2" .
"""
CTX = SiteContext("o/r", "main", "https://github.com", "https://gist/raw/", True)


def make(tmp_path, status="stable", label="Pizza", name="pizza", path=None, versions=("1.0.2", "1.0.10", "1.0.1")):
    folder = tmp_path / "ontologies" / name
    folder.mkdir(parents=True)
    file = folder / f"{name}.ttl"
    file.write_text(TTL % (IRI, label))
    for v in versions:
        d = folder / "versions" / v
        d.mkdir(parents=True)
        for e in ("ttl", "jsonld", "nt", "owl"):
            (d / f"{name}.{e}").write_text(v)
    return Target(name, path or name, folder, file, status, name, IRI, None, None)


def build(tmp_path, **kw):
    t = make(tmp_path, **kw)
    out = tmp_path / "site"
    build_site(t, "1.0.2", out, CTX)
    return t, out


def test_index_has_title_description_and_source(tmp_path):
    _, out = build(tmp_path)
    page = (out / "index.html").read_text()
    assert "<h1>Pizza</h1>" in page
    assert "A &lt;pizza&gt; ontology" in page
    assert 'href="https://github.com/o/r/tree/main/ontologies/pizza"' in page
    assert 'href="https://github.com/o/r/blob/main/ontologies/pizza/pizza.ttl"' in page
    assert 'href="versions/1.0.2/pizza.ttl"' in page and 'href="docs/pylode/"' in page
    assert 'href="foops/"' in page and "ontology-ci-foops-pizza.json" in page
    assert page.count("<img") == 7


def test_no_badges_or_foops_when_disabled(tmp_path):
    t = make(tmp_path)
    build_site(t, "1.0.2", tmp_path / "s", SiteContext("o/r", "main", "https://github.com", "", False))
    page = (tmp_path / "s" / "index.html").read_text()
    assert "<img" not in page and "foops" not in page


def test_index_escapes_html(tmp_path):
    _, out = build(tmp_path, label="<b>x</b>")
    page = (out / "index.html").read_text()
    assert "&lt;b&gt;x&lt;/b&gt;" in page and "<b>x</b>" not in page


def test_status_banners(tmp_path):
    _, out = build(tmp_path, status="experimental")
    assert ('<div class="banner banner-experimental">Experimental: this ontology is generated or '
            "still changing, and may change without notice.</div>") in (out / "index.html").read_text()
    _, out = build(tmp_path / "b", status="sandbox", name="testo", path="sandbox/testo")
    assert ('<div class="banner banner-sandbox">Sandbox: a tutorial ontology. It is not persistent '
            "and may be removed.</div>") in (out / "index.html").read_text()
    _, out = build(tmp_path / "c")
    assert "banner banner-" not in (out / "index.html").read_text()


def test_meta_json(tmp_path):
    _, out = build(tmp_path)
    meta = json.loads((out / "meta.json").read_text())
    assert set(meta) == {"name", "path", "status", "title", "description", "iri", "version",
                         "versions", "modified", "source", "license"}
    assert meta["license"] == ""
    assert meta["source"] == "https://github.com/o/r/tree/main/ontologies/pizza"
    assert meta["versions"] == ["1.0.10", "1.0.2", "1.0.1"]
    assert meta["iri"] == IRI and meta["modified"] == "2026-11-13" and meta["title"] == "Pizza"


def test_version_landing_pages(tmp_path):
    _, out = build(tmp_path)
    page = (out / "1.0.1" / "index.html").read_text()
    assert 'href="pizza.ttl"' in page and 'href="../1.0.2/"' in page
    assert (out / "versions" / "latest" / "pizza.ttl").read_text() == "1.0.2"
    assert (out / "versions" / "1.0.10" / "pizza.owl").exists()


def test_missing_version_folder(tmp_path):
    t = make(tmp_path)
    with pytest.raises(FileNotFoundError, match="9.9.9"):
        build_site(t, "9.9.9", tmp_path / "s", CTX)


def test_site_cli_and_badges_cli(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    report = CheckReport(True, ReasonResult("consistent"), None, None, None)
    (tmp_path / "report.json").write_text(json.dumps(report.to_json()))
    (tmp_path / "foops.json").write_text((Path(__file__).parent / "fixtures" / "foops.json").read_text())
    rc = main(["site", "--target-json", json.dumps(t.to_json()), "--version", "1.0.2",
               "--out", "site", "--report", "report.json", "--step", "ontospy=true",
               "--step", "pylode=false", "--foops-json", "foops.json", "--result", "result.json",
               "--repo", "o/r", "--ref", "main"])
    assert rc == 0
    assert (tmp_path / "site" / "foops" / "index.html").exists()
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["steps"] == {"ontospy": True, "pylode": False}
    assert result["foops"]["label"] == "75.0% (1.50 in 2 tests)"

    pushed = []
    monkeypatch.setattr("ontostart.cli.push_badges", lambda g, tok, files: pushed.append((g, tok, files)))
    monkeypatch.delenv("GIST_TOKEN", raising=False)
    assert main(["badges", "--results", ".", "--gist", "g"]) == 0 and not pushed
    monkeypatch.setenv("GIST_TOKEN", "tok")
    assert main(["badges", "--results", ".", "--gist", "g", "--deployed", "pizza"]) == 0
    g, tok, files = pushed[0]
    assert (g, tok) == ("g", "tok") and len(files) == 7
    assert files["ontology-ci-deploy-pizza.json"]["message"] == "success"


def test_site_cli_bad_foops(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "report.json").write_text(json.dumps(
        CheckReport(True, ReasonResult("consistent"), None, None, None).to_json()))
    (tmp_path / "bad.json").write_text("not json <")
    assert main(["site", "--target-json", json.dumps(t.to_json()), "--version", "1.0.2",
                 "--out", "site", "--report", "report.json", "--foops-json", "bad.json",
                 "--result", "result.json", "--repo", "o/r", "--ref", "main"]) == 0
    assert json.loads((tmp_path / "result.json").read_text())["foops"] is None
    assert "Could not load FOOPS results" in (tmp_path / "site/foops/index.html").read_text()


def test_site_cli_result_only(tmp_path, monkeypatch):
    t = make(tmp_path, versions=())
    monkeypatch.chdir(tmp_path)
    (tmp_path / "report.json").write_text(json.dumps(
        CheckReport(False, ReasonResult("error"), None, None, None).to_json()))
    assert main(["site", "--target-json", json.dumps(t.to_json()), "--version", "",
                 "--report", "report.json", "--result-only", "--result", "result.json",
                 "--repo", "o/r", "--ref", "main"]) == 0
    assert not (tmp_path / "site").exists()
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["steps"] == {} and result["foops"] is None and result["version"] == ""
    assert result["report"]["profile_ok"] is False


def test_site_cli_requires_out_unless_result_only(tmp_path, monkeypatch, capsys):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "report.json").write_text(json.dumps(
        CheckReport(True, ReasonResult("consistent"), None, None, None).to_json()))
    assert main(["site", "--target-json", json.dumps(t.to_json()), "--version", "1.0.2",
                 "--report", "report.json", "--result", "result.json",
                 "--repo", "o/r", "--ref", "main"]) == 1
    assert "--out" in capsys.readouterr().err


def test_page_links_to_the_catalogue(tmp_path):
    _, out = build(tmp_path)
    assert '<a href="../">← All ontologies</a>' in (out / "index.html").read_text()


def test_nested_page_links_to_a_catalogue_beside_a_home_page(tmp_path):
    t = make(tmp_path, name="testo", path="sandbox/testo", status="sandbox")
    ctx = SiteContext("o/r", "main", "https://github.com", "", False, catalogue="catalog/")
    build_site(t, "1.0.2", tmp_path / "s", ctx)
    assert '<a href="../../catalog/">← All ontologies</a>' in (tmp_path / "s" / "index.html").read_text()


def test_site_cli_reads_the_catalogue_location_from_the_config(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ontostart.yaml").write_text("w3id: x\npages: https://o.github.io/r\nhome: site/index.html\n")
    report = CheckReport(True, ReasonResult("consistent"), None, None, None)
    (tmp_path / "report.json").write_text(json.dumps(report.to_json()))
    assert main(["site", "--target-json", json.dumps(t.to_json()), "--version", "1.0.2",
                 "--out", "out", "--report", "report.json", "--result", "result.json",
                 "--repo", "o/r", "--ref", "main"]) == 0
    assert '<a href="../catalog/">← All ontologies</a>' in (tmp_path / "out" / "index.html").read_text()


def test_meta_json_carries_the_license(tmp_path):
    t = make(tmp_path)
    t.file.write_text(t.file.read_text().replace(
        'owl:versionInfo "1.0.2" .', 'owl:versionInfo "1.0.2" ; dcterms:license <https://creativecommons.org/licenses/by/4.0/> .'))
    out = tmp_path / "site"
    build_site(t, "1.0.2", out, CTX)
    assert json.loads((out / "meta.json").read_text())["license"] == "https://creativecommons.org/licenses/by/4.0/"


def _report(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps(
        CheckReport(True, ReasonResult("consistent"), None, None, None).to_json()))


def test_site_with_foops_pending_links_a_placeholder(tmp_path, monkeypatch):
    # Review: FOOPS! ran before the new release was live, so it assessed the previous one.
    # The build now leaves a placeholder that the post-publish assessment replaces.
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    _report(tmp_path)
    assert main(["site", "--target-json", json.dumps(t.to_json()), "--version", "1.0.2", "--out", "site",
                 "--report", "report.json", "--foops-pending", "--result", "result.json",
                 "--repo", "o/r", "--ref", "main"]) == 0
    assert 'href="foops/"' in (tmp_path / "site" / "index.html").read_text()
    assert "1.0.2" in (tmp_path / "site" / "foops" / "index.html").read_text()
    assert "<!-- foops-pending -->" in (tmp_path / "site" / "foops" / "index.html").read_text()
    assert json.loads((tmp_path / "result.json").read_text())["foops"] is None


def test_foops_command_writes_the_report_and_a_summary(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "foops.json").write_text((Path(__file__).parent / "fixtures" / "foops.json").read_text())
    assert main(["foops", "--target-json", json.dumps(t.to_json()), "--foops-json", "foops.json",
                 "--out", "live/pizza", "--summary", "foops-pizza.json"]) == 0
    assert "FOOPS!" in (tmp_path / "live/pizza/foops/index.html").read_text()
    summary = json.loads((tmp_path / "foops-pizza.json").read_text())
    assert summary["safe"] == "pizza" and summary["label"] == "75.0% (1.50 in 2 tests)"


def test_foops_command_without_results_writes_an_error_page(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["foops", "--target-json", json.dumps(t.to_json()), "--foops-json", "missing.json",
                 "--out", "live/pizza", "--summary", "foops-pizza.json",
                 "--error", "version 1.0.2 was not live after 10 minutes"]) == 0
    assert "not live after 10 minutes" in (tmp_path / "live/pizza/foops/index.html").read_text()


def test_badges_take_the_post_publish_foops_result(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    _report(tmp_path)
    main(["site", "--target-json", json.dumps(t.to_json()), "--version", "1.0.2", "--out", "site",
          "--report", "report.json", "--foops-pending", "--result", "result.json", "--repo", "o/r", "--ref", "main"])
    (tmp_path / "foops").mkdir()
    (tmp_path / "foops" / "foops-pizza.json").write_text(json.dumps({"safe": "pizza", "label": "90.0% (x)", "checks": []}))
    pushed = []
    monkeypatch.setattr("ontostart.cli.push_badges", lambda g, tok, files: pushed.append(files))
    monkeypatch.setenv("GIST_TOKEN", "tok")
    assert main(["badges", "--results", ".", "--gist", "g", "--foops", "foops"]) == 0
    assert pushed[0]["ontology-ci-foops-pizza.json"]["message"] == "90.0% (x)"


def test_a_failed_assessment_gives_a_grey_badge_not_a_stale_one(tmp_path, monkeypatch):
    t = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["foops", "--target-json", json.dumps(t.to_json()), "--foops-json", "missing.json",
                 "--out", "live/pizza", "--summary", "foops-pizza.json", "--error", "FOOPS! did not answer"]) == 0
    assert json.loads((tmp_path / "foops-pizza.json").read_text())["label"] == "n/a"
