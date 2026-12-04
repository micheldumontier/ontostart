"""Reading and bumping ontology versions, and writing syntax variants."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from xml.sax import SAXParseException

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, XSD
from rdflib.plugins.parsers.notation3 import BadSyntax

SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

# What rdflib raises for a file it cannot parse (Turtle/N3, RDF/XML, and the rest).
PARSE_ERRORS = (BadSyntax, SAXParseException, ValueError)


class OntologyIRIError(Exception):
    """The file has no owl:Ontology with the expected IRI."""


def describe_parse_error(e: Exception) -> str:
    """One line with the line number and the parser's message."""
    if isinstance(e, BadSyntax):
        return f"line {e.lines + 1}: {e._why}"
    if isinstance(e, SAXParseException):
        return f"line {e.getLineNumber()}: {e.getMessage()}"
    return " ".join(str(e).split())


def _load(file: Path, base_iri: str) -> Graph:
    g = Graph()
    g.parse(file)
    onto = URIRef(base_iri)
    if (onto, RDF.type, OWL.Ontology) not in g:
        found = ", ".join(sorted(str(s) for s in g.subjects(RDF.type, OWL.Ontology)))
        raise OntologyIRIError(
            f"expected owl:Ontology <{base_iri}> in {file}; found: {found or 'none'}"
        )
    return g


def check_ontology_iri(file: Path, base_iri: str) -> None:
    _load(file, base_iri)


def current_version(file: Path, base_iri: str) -> str | None:
    g = _load(file, base_iri)
    value = g.value(URIRef(base_iri), OWL.versionInfo)
    return None if value is None else str(value)


_DECLARED = (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty, OWL.NamedIndividual)


def _semver(value) -> tuple[int, int, int] | None:
    m = SEMVER_RE.match(str(value).strip()) if value is not None else None
    return tuple(map(int, m.groups())) if m else None


def _latest_release(versions_dir: Path) -> str | None:
    """The highest x.y.z folder under versions_dir: a folder per release."""
    d = Path(versions_dir)
    found = [p.name for p in d.iterdir() if p.is_dir() and _semver(p.name)] if d.is_dir() else []
    return max(found, key=_semver) if found else None


def _terms(g: Graph, base_iri: str) -> set[tuple[URIRef, URIRef]]:
    """The ontology's own declared terms, with their kind: removing one, or changing its kind
    (an object property becoming a datatype property), breaks compatibility. Declarations of
    terms from other namespaces (e.g. dcterms:creator as an annotation property) do not count."""
    return {(s, t) for t in _DECLARED for s in g.subjects(RDF.type, t)
            if isinstance(s, URIRef) and str(s).startswith(base_iri) and str(s) != base_iri}


def bump_version(file: Path, base_iri: str, versions_dir: Path, now: datetime, seed: bool = False) -> str:
    """Give the ontology its next version in place and return it.

    The next version is the patch after the latest release, unless the author set a higher
    version in the file, which is then released as written. With ``seed``, an ontology with no
    release yet keeps its committed version (a semver other than 0.0.0). The release records its
    predecessor (``owl:priorVersion``), and is ``owl:backwardCompatibleWith`` it when every term
    the predecessor declared is still declared, ``owl:incompatibleWith`` it otherwise.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    check_ontology_iri(file, base_iri)
    g = Graph()
    g.parse(file)
    onto = URIRef(base_iri)
    old = g.value(onto, OWL.versionInfo)
    current = _semver(old)
    latest = _latest_release(versions_dir)
    if latest is None:
        keep = seed and current is not None and current != (0, 0, 0)
        major, minor, patch = current or (0, 0, 0)
        new = f"{major}.{minor}.{patch}" if keep else f"{major}.{minor}.{patch + 1}"
    elif current is not None and current > _semver(latest):
        new = "%d.%d.%d" % current  # raised by the author: release it as written (normalised)
    else:
        major, minor, patch = _semver(latest)
        new = f"{major}.{minor}.{patch + 1}"

    for prop in (OWL.versionIRI, OWL.versionInfo, DCTERMS.modified, DCTERMS.issued,
                 OWL.priorVersion, OWL.backwardCompatibleWith, OWL.incompatibleWith):
        g.remove((onto, prop, None))

    stamp = Literal(now.isoformat(), datatype=XSD.dateTime)
    g.add((onto, OWL.versionIRI, URIRef(f"{base_iri}{new}")))
    g.add((onto, OWL.versionInfo, Literal(new, datatype=XSD.string)))
    if (onto, DCTERMS.created, None) not in g:
        g.add((onto, DCTERMS.created, stamp))
    g.add((onto, DCTERMS.modified, stamp))
    g.add((onto, DCTERMS.issued, Literal(now.date().isoformat(), datatype=XSD.date)))
    if latest is not None:
        prior = URIRef(f"{base_iri}{latest}")
        g.add((onto, OWL.priorVersion, prior))
        previous_file = Path(versions_dir) / latest / f"{Path(file).stem}.ttl"
        if previous_file.exists():
            removed = _terms(Graph().parse(previous_file), base_iri) - _terms(g, base_iri)
            g.add((onto, OWL.incompatibleWith if removed else OWL.backwardCompatibleWith, prior))

    g.serialize(destination=file, format="turtle")
    return new


def write_variants(file: Path, out_dir: Path, name: str) -> list[Path]:
    """Write <name>.ttl, .jsonld, .nt and .owl (RDF/XML) into out_dir."""
    g = Graph()
    g.parse(file)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    formats = [("ttl", "turtle"), ("jsonld", "json-ld"), ("nt", "nt"), ("owl", "xml")]
    paths = []
    for ext, fmt in formats:
        path = out_dir / f"{name}.{ext}"
        g.serialize(destination=path, format=fmt, encoding="utf-8")
        paths.append(path)
    return paths
