"""A single-ontology collection whose ontology owns the namespace root (issue #21), from
source to published files: the ontology's own IRI is https://w3id.org/tasteo/, its first
release keeps the committed version, and no output uses https://w3id.org/tasteo/tasteo/."""

import json
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF

from ontostart.catalogue import build_catalogue
from ontostart.config import load_config
from ontostart.htaccess import render_htaccess
from ontostart.site import SiteContext, build_site
from ontostart.targets import Target, make_plan
from ontostart.versioning import bump_version, write_variants

FIXTURE = Path(__file__).parent / "fixtures" / "root" / "ontostart.yaml"
ROOT = "https://w3id.org/tasteo/"
SOURCE = f"""@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix dcterms: <http://purl.org/dc/terms/> .

<{ROOT}> a owl:Ontology ;
    dcterms:title "Human Taste Ontology" ;
    owl:versionInfo "2.0.0" .

<{ROOT}TASTEO_0000111> a owl:Class ; rdfs:label "sweet taste" .
<{ROOT}TASTEO_0000200> a owl:ObjectProperty ; rdfs:label "has taste" .
"""


def test_root_ontology_end_to_end(tmp_path):
    repo = tmp_path / "repo"
    (repo / "ontologies" / "tasteo").mkdir(parents=True)
    (repo / "ontostart.yaml").write_text(
        FIXTURE.read_text() + "ontologies:\n  tasteo:\n    seed_release: true\n")
    (repo / "ontologies" / "tasteo" / "tasteo.ttl").write_text(SOURCE)
    config = load_config(repo / "ontostart.yaml")
    # As CI does: plan the push, then hand each target to the next step as JSON.
    plan = make_plan(repo, config, "main", "push", ["ontologies/tasteo/tasteo.ttl"])
    (planned,) = plan.targets
    target = Target.from_json(json.loads(json.dumps(planned.to_json())), repo)
    assert target.base_iri == ROOT and target.seed_release and target.bump

    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    version = bump_version(target.file, target.base_iri, target.folder / "versions", now,
                           seed=target.seed_release)
    assert version == "2.0.0"
    write_variants(target.file, target.folder / "versions" / version, target.name)
    site = tmp_path / "site"
    build_site(target, version, site / target.path, SiteContext("alice/tasteo", "main", "https://github.com", "", False))
    build_catalogue(site, config)
    (site / ".htaccess").write_text(render_htaccess(config, repo=FIXTURE.parent))

    g = Graph().parse(site / "tasteo" / "versions" / "latest" / "tasteo.ttl")
    assert (URIRef(ROOT), RDF.type, OWL.Ontology) in g
    assert g.value(URIRef(ROOT), OWL.versionIRI) == URIRef(ROOT + "2.0.0")

    catalogue = Graph().parse(site / "catalog.ttl")
    assert (URIRef(ROOT + "catalog/"), None, None) in catalogue
    assert (URIRef(ROOT), None, None) in catalogue  # the ontology is listed under its root IRI

    leaked = [p.relative_to(tmp_path) for p in list(site.rglob("*")) + list((repo / "ontologies").rglob("*"))
              if p.is_file() and f"{ROOT}tasteo/" in p.read_text(errors="replace")]
    assert leaked == []
