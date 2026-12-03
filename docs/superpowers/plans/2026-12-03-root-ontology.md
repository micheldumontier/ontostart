# Root Ontology Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let one ontology own the collection's root IRI (`https://w3id.org/W/`), with root version and term IRIs, plus an opt-in seed release.

**Architecture:** A `root_ontology:` setting changes one target's `base_iri`; everything keyed on `base_iri` follows. The `.htaccess` template gains a root block modelled on `legacy_root`; the catalogue moves to `/catalog/`. Three places that rebuild IRIs from folders switch to `base_iri`.

**Tech Stack:** Python ≥3.11, rdflib, pytest, Apache 2.4 in Docker for redirect tests, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-03-root-ontology-design.md`

## Global Constraints

- The IRI layout table in the spec is fixed; generated rules must serve exactly it.
- Collections without `root_ontology` must render a byte-identical `.htaccess` and unchanged catalogue/site output (existing tests and `apache/tests/redirects.tsv` keep passing).
- `term_prefix`: `^[A-Za-z][A-Za-z0-9_-]*$` with at least one upper-case letter or `_`.
- `root_ontology` excludes `home:` and `legacy_root:` (ConfigError).
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A term at the root whose local name is the prefix alone or the prefix plus `-`/`_` characters → still routed as a term, not passed through. Test in Task 4 (Apache table).
2. `/catalog` without a slash and `/catalog/` with an RDF Accept → the catalogue, not the root ontology. Test in Task 4.
3. `seed_release` on an ontology whose committed version is `0.0.0` or missing → normal bump to `0.0.1`, not a release of `0.0.0`. Test in Task 3.
4. `root_ontology.target` naming a sandbox ontology or a folder that does not exist → ConfigError naming it. Test in Task 2.
5. The non-canonical `/N/` path keeps working for links already in the wild. Test in Task 4.

---

### Task 1: Configuration

**Files:** `src/ontostart/config.py`; Test `tests/test_config.py`
**Produces:** `@dataclass(frozen=True) RootOntology(target: str, term_prefix: str)`; `Config.root_ontology: RootOntology | None = None`; `OntologySettings.seed_release: bool = False`; `TERM_PREFIX_RE`.

- [ ] Tests: parsed; rejects (parametrized) prefix `tasteo` (no capital/underscore), `1ABC`, `A/B`, missing `term_prefix`, target `Bad Name`, with `home:`, with `legacy_root:`; `seed_release` must be a boolean; default `None`/`False`.
- [ ] Fail, implement, full suite, commit "Config: root_ontology and seed_release".

### Task 2: The root target's IRI

**Files:** `src/ontostart/targets.py`; Test `tests/test_targets.py`
**Produces:** in `find_targets`, the target whose `path == config.root_ontology.target` (non-sandbox) gets `base_iri = f"https://w3id.org/{w3id}/"`; ConfigError when no such non-sandbox target exists (message names the target).

- [ ] Tests: root target base_iri; others unchanged; missing target and sandbox target rejected.
- [ ] Fail, implement, suite, commit "Targets: the root ontology's IRI is the namespace root".

### Task 3: Seed release

**Files:** `src/ontostart/versioning.py`, `src/ontostart/cli.py` (`_version`), `src/ontostart/targets.py` (carry `seed_release` on `Target`, in to_json/from_json); Test `tests/test_versioning.py`, `tests/test_targets.py`
**Produces:** `bump_version(file, base_iri, versions_dir, now, seed: bool = False) -> str` — when `seed` and `versions_dir` has no `x.y.z` subfolder and the committed version is a semver other than 0.0.0, the version is kept (IRI and dates stamped, no priorVersion); otherwise unchanged behaviour. `Target.seed_release: bool = False`.

- [ ] Tests: seed keeps `2.0.0` with versionIRI `…/2.0.0`; second bump (a `versions/2.0.0` exists) gives `2.0.1`; seed with `0.0.0` or no versionInfo gives `0.0.1` (Review Focus 3); Target JSON round trip keeps `seed_release`.
- [ ] Fail, implement, suite, commit "Versioning: opt-in seed release".

### Task 4: Redirects

**Files:** `src/ontostart/htaccess.py`, `src/ontostart/templates/htaccess.tmpl`, `apache/test-redirects.sh` (`--table`), Create `apache/tests/root-redirects.tsv`, `tests/fixtures/root/ontostart.yaml`; Test `tests/test_htaccess.py`
**Produces:** root block (B=N for `""`, versions, `x.y.z(/…)`, `versions(/…)`, `docs(/…)`, `N.ext`, `P[A-Za-z0-9_-]*`); catalogue block serving `/catalog/?` (HTML → `{pages}/`, RDF → `{pages}/catalog.ext`) and `/catalog.ext`; layout comment rows for the root.

- [ ] Unit tests: a collection without root_ontology renders exactly as before (compare with the committed `apache/web/ontostart/.htaccess`); with root_ontology the text contains the root and catalogue rules and no `^$` catalogue rule.
- [ ] Apache table for the fixture covering every row of the spec's layout and Review Focus 1, 2, 5; run `apache/test-redirects.sh --htaccess <rendered> --folder tasteo --table apache/tests/root-redirects.tsv` and the existing table; both pass.
- [ ] Commit "Redirects: an ontology at the root IRI".

### Task 5: IRIs from base_iri everywhere

**Files:** `src/ontostart/catalogue.py`, `src/ontostart/registration.py`, `.github/workflows/build.yml`; Tests `tests/test_catalogue.py`, `tests/test_registries_cli.py`, `tests/test_workflows.py`
- [ ] Tests: catalogue IRI is `…/W/catalog/` with a root ontology (and `…/W/` without); `pull_location` for a root target is `https://w3id.org/W/N.ttl`; the OntoExplorer step reads `.base_iri` from the plan and no longer builds `w3id.org/$w3id/$name/`.
- [ ] Fail, implement, suite, commit "Use base_iri for the catalogue, OntoExplorer and portal URLs".

### Task 6: End-to-end check

**Files:** Test `tests/test_root_ontology.py`
- [ ] A root fixture collection run through plan → version (seed) → variants → site → catalogue → htaccess; assert the versioned files' `owl:Ontology` is `https://w3id.org/W/` with versionIRI `…/W/2.0.0`, and no output file contains `https://w3id.org/W/N/`.
- [ ] Commit "Tests: root ontology end to end".

### Task 7: Documentation

**Files:** `README.md`, `template/ontostart.yaml`
- [ ] README section, `seed_release`, gh-pages folders left alone; commented example in the template config. Commit "Docs: an ontology at the root IRI".
