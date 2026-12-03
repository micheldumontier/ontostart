# An ontology at the collection root IRI (issue #21)

## Intent

Single-ontology projects such as TasteO want their ontology IRI to be the w3id namespace
root, `https://w3id.org/tasteo/`, with versions at `/2.0.1` and terms at `/TASTEO_0000111`,
while the source stays in `ontologies/tasteo/tasteo.ttl` and the site in the `tasteo/` Pages
folder. TasteO will file hand-written w3id redirects for exactly these IRIs before this ships,
so the layout below is a commitment: the generated rules must serve it unchanged.

## Decided (user, 2026-12-03)

1. The IRI layout below is confirmed.
2. A root ontology and `home:` cannot be combined: a browser at the ontology IRI sees the
   ontology's page.
3. Releasing a seed version as written is opt-in, per ontology.
4. The reply on #21 is drafted for the user to read before it is posted.
Everything else raised in the #21 review is the builder's call, recorded below.

## Configuration

```yaml
w3id: tasteo
root_ontology:
  target: tasteo          # an ontology in ontologies/
  term_prefix: TASTEO_    # local names of the ontology's terms at the root
term_docs: site
ontologies:
  tasteo:
    seed_release: true    # first publish keeps owl:versionInfo as committed
```

Validation (ConfigError): `target` must be a plain name (`NAME_RE`) and an existing
non-sandbox ontology (checked where targets are found); `term_prefix` matches
`^[A-Za-z][A-Za-z0-9_-]*$` and contains an upper-case letter or `_` (so no root term can be
read as an ontology folder, a reserved name or a version); `root_ontology` with `home:` or
`legacy_root:` is rejected.

## IRI layout (W = w3id name, N = root target, P = term prefix, ext = ttl|owl|jsonld|nt)

| IRI | RDF clients | Browsers |
|---|---|---|
| `/` | latest `N.ext` | N's landing page |
| `/x.y.z` | that version's file | that version's landing page |
| `/P…` (e.g. `/TASTEO_0000111`) | latest `N.ext` | per `term_docs` (as `/N/T` today) |
| `/N.ext` | latest file in that syntax | same |
| `/versions/…`, `/docs/…` | as `/N/versions/…`, `/N/docs/…` | same |
| `/catalog/` | `catalog.ext` | the catalogue page (Pages root) |
| `/catalog.ext` | unchanged | unchanged |
| `/N/…` | still works (generic rules); **not canonical**, never published | |
| other ontologies `/M/…`, `/sandbox/…`, anything else | unchanged | unchanged |

## Canonical IRI

The root target's `base_iri` is `https://w3id.org/W/`. Everything that uses `base_iri`
follows (IRI check, version IRIs `…/W/x.y.z`, site, meta.json, catalogue entries, portal
registration). Places that rebuild the IRI from the folder change to use `base_iri`:
- `catalogue.py`: the catalogue's own IRI becomes `https://w3id.org/W/catalog/` when there
  is a root ontology (so the same IRI is never both `dcat:Catalog` and `owl:Ontology`);
- `build.yml` OntoExplorer step: take `base_iri` from the plan;
- `registration.py` `pull_location`: `base_iri + N.ttl`.
No generated file may contain `https://w3id.org/W/N/` as an identifier.

## Seed release

With `seed_release: true` and no released version yet (no `x.y.z` folder in the target's
`versions/`), the first bump keeps the committed `owl:versionInfo` (a semver other than
0.0.0) and stamps the version IRI and dates as usual; later bumps are unchanged.

## Redirects

Rendered from `htaccess.tmpl` like today, reusing the legacy-root rule shape: a root block
maps `""`, `x.y.z(/…)`, `versions(/…)`, `docs(/…)`, `N.ext` and `P[A-Za-z0-9_-]*` to B=N,
and the catalogue block serves `/catalog/` instead of `/`. Tested with real Apache
(`apache/test-redirects.sh`) against a second table for a root-ontology fixture.

## Documentation

README: a "An ontology at the root IRI" section (configuration, layout, the non-canonical
`/N/` path, `home`/`legacy_root` exclusions), `seed_release`, and that a publish leaves
`gh-pages` folders that are not targets alone (so e.g. `data/` instance pages can live there).
Template: a commented example in `template/ontostart.yaml` after the release.

## Non-goals

Redirects from old identifiers (TasteO has none published); more than one root ontology;
changing other collections' layouts.
