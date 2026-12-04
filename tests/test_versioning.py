import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, OWL
import rdflib.namespace as rdfns

from ontostart.cli import main
from ontostart.versioning import (
    OntologyIRIError,
    bump_version,
    check_ontology_iri,
    current_version,
    write_variants,
)

BASE = "https://w3id.org/ontostart/sandbox/testo/"
ONTO = URIRef(BASE)
FIXTURE = Path(__file__).parent / "fixtures" / "minimal.ttl"
NOW = datetime(2026, 11, 13, 10, 30, tzinfo=timezone.utc)


@pytest.fixture
def ttl(tmp_path):
    folder = tmp_path / "sandbox" / "testo"
    folder.mkdir(parents=True)
    f = folder / "testo.ttl"
    shutil.copy(FIXTURE, f)
    return f


def load(f):
    return Graph().parse(f)


def test_bump_patch(ttl):
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW) == "0.0.2"
    g = load(ttl)
    assert g.value(ONTO, OWL.versionIRI) == URIRef(BASE + "0.0.2")
    assert [str(o) for o in g.objects(ONTO, OWL.versionInfo)] == ["0.0.2"]
    assert g.value(ONTO, DCTERMS.issued) == Literal("2026-11-13", datatype=rdfns.XSD.date)
    assert g.value(ONTO, DCTERMS.modified).toPython() == NOW


def test_bump_rejects_naive_now(ttl):
    with pytest.raises(ValueError, match="timezone-aware"):
        bump_version(ttl, BASE, ttl.parent / "versions", datetime(2026, 11, 13))


def test_bump_links_prior_version(ttl):
    prior = ttl.parent / "versions" / "0.0.1"
    prior.mkdir(parents=True)
    (prior / "testo.ttl").write_text(FIXTURE.read_text())
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    g = load(ttl)
    assert g.value(ONTO, OWL.priorVersion) == URIRef(BASE + "0.0.1")
    assert g.value(ONTO, OWL.backwardCompatibleWith) == URIRef(BASE + "0.0.1")


def test_bump_no_prior_without_snapshot(ttl):
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    assert load(ttl).value(ONTO, OWL.priorVersion) is None


def test_bump_keeps_created(ttl):
    g = load(ttl)
    created = Literal("2020-01-01T00:00:00+00:00", datatype=rdfns.XSD.dateTime)
    g.add((ONTO, DCTERMS.created, created))
    g.serialize(ttl, format="turtle")
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    g = load(ttl)
    assert [str(o) for o in g.objects(ONTO, DCTERMS.created)] == [str(created)]
    assert g.value(ONTO, DCTERMS.modified).toPython() == NOW


def test_bump_sets_created_when_missing(ttl):
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    assert load(ttl).value(ONTO, DCTERMS.created).toPython() == NOW


@pytest.mark.parametrize("old", [None, "v2"])
def test_bump_without_version_info(ttl, old):
    g = load(ttl)
    g.remove((ONTO, OWL.versionInfo, None))
    if old:
        g.add((ONTO, OWL.versionInfo, Literal(old)))
    g.serialize(ttl, format="turtle")
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW) == "0.0.1"


def test_bump_rejects_wrong_ontology_iri(ttl):
    with pytest.raises(OntologyIRIError, match="https://w3id.org/ontostart/sandbox/alice/"):
        bump_version(ttl, "https://w3id.org/ontostart/sandbox/alice/", ttl.parent / "v", NOW)


def test_check_ontology_iri(ttl):
    check_ontology_iri(ttl, BASE)
    with pytest.raises(OntologyIRIError, match="found: " + BASE):
        check_ontology_iri(ttl, BASE + "other/")


def test_current_version(ttl):
    assert current_version(ttl, BASE) == "0.0.1"
    g = load(ttl)
    g.remove((ONTO, OWL.versionInfo, None))
    g.serialize(ttl, format="turtle")
    assert current_version(ttl, BASE) is None


def test_write_variants(ttl, tmp_path):
    out = tmp_path / "out"
    paths = write_variants(ttl, out, "testo")
    assert [p.name for p in paths] == ["testo.ttl", "testo.jsonld", "testo.nt", "testo.owl"]
    n = len(load(ttl))
    for p in paths:
        assert len(Graph().parse(p)) == n


def _target_json(ttl):
    root = ttl.parents[2]
    return json.dumps({
        "name": "testo", "path": "sandbox/testo", "folder": "sandbox/testo",
        "file": "sandbox/testo/testo.ttl", "status": "sandbox", "safe": "sandbox-testo",
        "base_iri": BASE, "catalog": None, "compare_with": None,
    }), root


def test_cli_version_and_variants(ttl, monkeypatch, capsys):
    tj, root = _target_json(ttl)
    monkeypatch.chdir(root)
    assert main(["version", "--target-json", tj]) == 0
    assert capsys.readouterr().out.strip() == "0.0.1"
    assert main(["version", "--target-json", tj, "--bump"]) == 0
    assert capsys.readouterr().out.strip() == "0.0.2"
    assert main(["variants", "--target-json", tj, "--version", "0.0.2"]) == 0
    lines = capsys.readouterr().out.split()
    assert len(lines) == 4 and all(Path(p).exists() for p in lines)


def test_cli_reports_iri_error(ttl, monkeypatch, capsys):
    tj, root = _target_json(ttl)
    data = json.loads(tj)
    data["base_iri"] = "https://w3id.org/ontostart/sandbox/alice/"
    monkeypatch.chdir(root)
    assert main(["version", "--target-json", json.dumps(data), "--bump"]) == 1
    assert "expected owl:Ontology" in capsys.readouterr().err


def test_cli_version_without_version_info(ttl, monkeypatch, capsys):
    g = load(ttl)
    g.remove((ONTO, OWL.versionInfo, None))
    g.serialize(ttl, format="turtle")
    tj, root = _target_json(ttl)
    monkeypatch.chdir(root)
    assert main(["version", "--target-json", tj]) == 1
    assert "no owl:versionInfo" in capsys.readouterr().err


def set_version(ttl, value):
    g = load(ttl)
    g.remove((ONTO, OWL.versionInfo, None))
    if value is not None:
        g.add((ONTO, OWL.versionInfo, Literal(value)))
    g.serialize(ttl, format="turtle")


def test_seed_release_keeps_the_committed_version(ttl):
    set_version(ttl, "2.0.0")
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW, seed=True) == "2.0.0"
    g = load(ttl)
    assert g.value(ONTO, OWL.versionIRI) == URIRef(BASE + "2.0.0")
    assert g.value(ONTO, DCTERMS.modified).toPython() == NOW
    assert g.value(ONTO, OWL.priorVersion) is None


def test_seed_release_only_once(ttl):
    set_version(ttl, "2.0.0")
    (ttl.parent / "versions" / "2.0.0").mkdir(parents=True)
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW, seed=True) == "2.0.1"


@pytest.mark.parametrize("old", [None, "0.0.0", "v2"])  # Review Focus 3
def test_seed_release_needs_a_real_version(ttl, old):
    set_version(ttl, old)
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW, seed=True) == "0.0.1"


def test_cli_version_bump_uses_the_seed_setting(tmp_path, monkeypatch, capsys):
    from ontostart.config import load_config
    from ontostart.targets import find_targets
    (tmp_path / "ontostart.yaml").write_text(
        "w3id: ontostart\npages: p\nontologies:\n  testo:\n    seed_release: true\n")
    folder = tmp_path / "ontologies" / "testo"
    folder.mkdir(parents=True)
    shutil.copy(FIXTURE, folder / "testo.ttl")
    text = (folder / "testo.ttl").read_text().replace(BASE, "https://w3id.org/ontostart/testo/")
    (folder / "testo.ttl").write_text(text)
    target = find_targets(tmp_path, load_config(tmp_path / "ontostart.yaml"))[0]
    assert target.seed_release
    monkeypatch.chdir(tmp_path)
    assert main(["version", "--target-json", json.dumps(target.to_json()), "--bump"]) == 0
    assert capsys.readouterr().out.strip() == "0.0.1"  # the fixture's committed version, kept


def release(ttl, version, extra=""):
    """Put a released copy of the fixture (plus extra Turtle) under versions/<version>/."""
    d = ttl.parent / "versions" / version
    d.mkdir(parents=True, exist_ok=True)
    (d / "testo.ttl").write_text(FIXTURE.read_text().replace('"0.0.1"', f'"{version}"') + extra)


def test_a_version_set_by_the_author_is_released_as_written(ttl):
    # Review: an author who set 2.0.0 got 2.0.1, with no link to the previous release.
    release(ttl, "1.0.3")
    set_version(ttl, "2.0.0")
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW) == "2.0.0"
    g = load(ttl)
    assert g.value(ONTO, OWL.versionIRI) == URIRef(BASE + "2.0.0")
    assert g.value(ONTO, OWL.priorVersion) == URIRef(BASE + "1.0.3")


def test_the_prior_version_is_the_latest_release(ttl):
    release(ttl, "0.0.9")
    release(ttl, "0.0.12")
    set_version(ttl, "0.0.12")
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW) == "0.0.13"
    assert load(ttl).value(ONTO, OWL.priorVersion) == URIRef(BASE + "0.0.12")


def test_a_version_below_the_latest_release_continues_from_it(ttl):
    release(ttl, "1.0.3")
    set_version(ttl, "1.0.0")
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW) == "1.0.4"
    assert load(ttl).value(ONTO, OWL.priorVersion) == URIRef(BASE + "1.0.3")


def test_backward_compatible_only_when_no_term_was_removed(ttl):
    # Review: owl:backwardCompatibleWith was asserted on every release without a check.
    release(ttl, "0.0.1")
    set_version(ttl, "0.0.1")
    with open(ttl, "a") as f:
        f.write(f"\n<{BASE}Other> a <http://www.w3.org/2002/07/owl#Class> .\n")
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    g = load(ttl)
    assert g.value(ONTO, OWL.backwardCompatibleWith) == URIRef(BASE + "0.0.1")
    assert g.value(ONTO, OWL.incompatibleWith) is None


def test_a_removed_term_makes_the_release_incompatible(ttl):
    release(ttl, "0.0.1", extra=f"\n<{BASE}Gone> a <http://www.w3.org/2002/07/owl#ObjectProperty> .\n")
    set_version(ttl, "0.0.1")
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    g = load(ttl)
    assert g.value(ONTO, OWL.backwardCompatibleWith) is None
    assert g.value(ONTO, OWL.incompatibleWith) == URIRef(BASE + "0.0.1")
    assert g.value(ONTO, OWL.priorVersion) == URIRef(BASE + "0.0.1")


def test_compatibility_links_do_not_accumulate(ttl):
    release(ttl, "0.0.1", extra=f"\n<{BASE}Gone> a <http://www.w3.org/2002/07/owl#Class> .\n")
    set_version(ttl, "0.0.1")
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)          # 0.0.2, incompatible with 0.0.1
    (ttl.parent / "versions" / "0.0.2").mkdir()
    (ttl.parent / "versions" / "0.0.2" / "testo.ttl").write_text(ttl.read_text())
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)          # 0.0.3, compatible with 0.0.2
    g = load(ttl)
    assert list(g.objects(ONTO, OWL.incompatibleWith)) == []
    assert list(g.objects(ONTO, OWL.backwardCompatibleWith)) == [URIRef(BASE + "0.0.2")]


def test_removing_an_external_declaration_is_still_compatible(ttl):
    # Review: removing e.g. `dcterms:creator a owl:AnnotationProperty` is not a breaking change.
    release(ttl, "0.0.1", extra="\n<http://purl.org/dc/terms/creator> a <http://www.w3.org/2002/07/owl#AnnotationProperty> .\n")
    set_version(ttl, "0.0.1")
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    assert load(ttl).value(ONTO, OWL.backwardCompatibleWith) == URIRef(BASE + "0.0.1")


def test_a_term_whose_type_changed_is_incompatible(ttl):
    release(ttl, "0.0.1", extra=f"\n<{BASE}p> a <http://www.w3.org/2002/07/owl#ObjectProperty> .\n")
    set_version(ttl, "0.0.1")
    with open(ttl, "a") as f:
        f.write(f"\n<{BASE}p> a <http://www.w3.org/2002/07/owl#DatatypeProperty> .\n")
    bump_version(ttl, BASE, ttl.parent / "versions", NOW)
    assert load(ttl).value(ONTO, OWL.incompatibleWith) == URIRef(BASE + "0.0.1")


def test_an_author_set_version_is_normalised(ttl):
    release(ttl, "1.0.3")
    set_version(ttl, "1.03.0")
    assert bump_version(ttl, BASE, ttl.parent / "versions", NOW) == "1.3.0"
