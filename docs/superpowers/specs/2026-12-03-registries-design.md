# Registering ontologies in OntoPortal, and checking for namespace clashes

## Intent

A collection's owner wants their ontologies findable in the ontology repositories their
community uses, without registering each one by hand, and without anyone ending up minting
IRIs in a namespace someone else already uses. OntoStart already registers published
ontologies in OntoExplorer (opt-in, `ONTOEXPLORER_TOKEN`). This adds:

1. **Registration in the OntoPortal family** (BioPortal, AgroPortal, EcoPortal, MatPortal,
   and any other OntoPortal instance): opt-in **per ontology**, automatic on each publish to `main`.
2. **Clash checks** against w3id.org, Bioregistry, prefix.cc and the OntoPortal instances:
   at `ontostart init` (before any IRI exists), on demand (`ontostart clashes`), and on every
   publish to `main`.
3. **Documentation** of how to submit to the repositories that cannot be automated
   (LOV, Ontobee, OLS, OBO Foundry, DBpedia Archivo, Bioregistry, prefix.cc).

## Goals, non-goals, anti-goals

- Goal: an owner lists an ontology and an acronym per portal in `ontostart.yaml`, adds one
  secret, and the ontology appears in that portal and stays current.
- Goal: a namespace conflict is found before IRIs are minted, and noticed if it appears later.
- Non-goal: automating LOV, Ontobee, OLS, OBO Foundry, Archivo (human-curated or form-based).
- Non-goal: changing the OntoExplorer job.
- Anti-goal: a registry outage, or a registration problem, blocks or fails publishing.
  Publishing never waits for these checks.
- Anti-goal: the engine invents acronyms or registers ontologies nobody listed. Sandbox
  ontologies are never registered.

## Decided in conversation

- OntoPortal family only, automated; the others documented.
- Opt-in per ontology.
- Automatic clash search, including w3id.org, Bioregistry and prefix.cc (user's addition).
- Both readings of "no IRIs in a shared namespace": namespace overlap in any registry is a
  conflict, and `init` checks the w3id name before IRIs exist.
- Approach 2 (below).

## Approaches

1. Checks only at `init` and by hand; CI checks only acronyms before registering. Simplest,
   but blind to someone moving into the namespace later.
2. **Chosen.** Checks at `init`, by hand, and on every publish to `main` in the job that
   registers. A conflict turns that job red and skips the affected registration; publishing
   is never blocked.
3. Checks gate publishing. Rejected: every publish would depend on four outside services.

Implementation: a Python module and CLI commands (unit-testable with injected HTTP, like
`badges.py`), called from one new job in `build.yml`. Not more shell in the workflow.

## Facts the design rests on (recon, 2026-12-03)

OntoPortal API (`ncbo/ontologies_api`, `ncbo/ontologies_linked_data`):
- Auth header `Authorization: apikey token=KEY`; each portal has its own accounts and keys.
- Create: `PUT /ontologies/{ACRONYM}` with `name`, `administeredBy: [username]`; 409 if the
  acronym exists; 409 if the name is used by another ontology. Acronym: starts with a letter,
  `[A-Z0-9_-]`, at most 16 characters (uppercased by the server).
- Submit: `POST /ontologies/{ACRONYM}/submissions` with `hasOntologyLanguage: "OWL"`,
  `released` (ISO date-time), `contact: [{name, email}]` (required), `pullLocation`, and
  optionally `description`, `version`, `homepage`, `URI`, `status`.
- With `pullLocation` set the portal re-pulls nightly; `POST /ontologies/{ACRONYM}/pull`
  forces a pull now (write access needed; 404 if not remotely pulled).
- `GET /ontologies?display=acronym,name,administeredBy` lists all; `GET /submissions?display=URI,ontology`
  gives every ontology's latest submission (expected slow on BioPortal; not measured, no key).
- API bases verified live: `https://data.bioontology.org`, `https://data.agroportal.eu`,
  `https://data.ecoportal.lifewatch.eu`, `https://rest.matportal.org`.

Open sources (timed: ~0.5 s, ~0.3 s, ~0.4 s):
- Bioregistry extended prefix map `https://w3id.org/biopragmatics/bioregistry.epm.json`
  (records with `prefix`, `prefix_synonyms`, `uri_prefix`, `uri_prefix_synonyms`).
- prefix.cc `http://prefix.cc/popular/all.file.json` (prefix → namespace).
- w3id.org: GitHub contents API `repos/perma-id/w3id.org/contents/ids/NAME` (404 = free).
- `https://w3id.org/NAME/<path>/<name>.ttl` redirects to the latest Turtle file regardless of
  the Accept header: a stable `pullLocation`.

## Configuration (`ontostart.yaml`)

```yaml
ontoportal:
  contact: {name: Jane Doe, email: jane@example.org}   # required once any ontology is listed
  accounts:                       # your user name on each portal you use
    bioportal: jdoe
    myportal: {user: jdoe, api: https://data.myportal.org}   # any other OntoPortal instance
ontologies:
  pizza:
    ontoportal:
      bioportal: JDPIZZA                          # acronym
      agroportal: {acronym: JDPIZZA, name: "Jane's Pizza Ontology"}   # name defaults to the ontology's title
```

Validation (ConfigError): acronym format; a listed portal must have an account; contact
needed when anything is listed; an unknown portal name without `api:`. Sandbox ontologies
take no settings from `ontologies:`, so they cannot be listed.

Secret: `ONTOPORTAL_APIKEYS`, JSON `{"bioportal": "KEY", ...}`, in the `ontostart-secrets`
environment; declared in `build.yml`, passed by the template's `ontostart.yml`.

## Clash rules

"Your namespace" is `ns = https://w3id.org/NAME/`; ontology namespaces are each target's
`base_iri`. A registry namespace `u` (Bioregistry `uri_prefix` and synonyms, prefix.cc
values, OntoPortal submission `URI`s); both http and https forms of `ns` are compared.
Hosting roots (`https://w3id.org/`, `http://w3id.org/`, `https://purl.org/` …: no path
segment) are ignored.

- **Conflict**
  - w3id.org `ids/NAME` exists and is not this collection's (its README names another
    `github.com/OWNER/REPO` and its `.htaccess` does not mention our `pages` URL).
  - `u` is strictly inside `ns` and not equal to, or inside, one of our ontology namespaces.
  - `ns` is strictly inside `u` (our namespace is someone else's).
  - OntoPortal: an entry not administered by our account has a submission `URI` inside `ns`.
  - OntoPortal (per listed ontology): the acronym is taken by an ontology we do not
    administer, or the name is used by another ontology.
- **Already registered (information):** `u` equals `ns` or an ontology namespace (or lies
  inside one): reported with its registry and prefix. In OntoPortal, an acronym we administer.
- **Warning:** a registry prefix equal to NAME (case-insensitive) maps to a different namespace.
- **Unreachable source:** a warning, never a conflict.

At `init`, before the collection has claimed its w3id name, every overlap is a conflict.

## Behaviour

- `ontostart init`: runs the open-source checks (w3id, Bioregistry, prefix.cc) for the new
  NAME; refuses on conflict (exit 2, nothing written); `--no-clash-check` skips; unreachable
  sources warn and init proceeds.
- `ontostart clashes [--root .]`: runs every check for the collection (portals only for
  accounts with a key in `ONTOPORTAL_APIKEYS`), prints a report, and suggests free acronyms
  (`<NAME><NAME-OF-ONTOLOGY>` uppercased, trimmed to 16, then numbered) for taken ones.
  Exit 1 on conflict.
- `ontostart register --plan PLAN --deployed SAFES`: CI. For each deployed, non-sandbox
  target with `ontoportal:` entries and a key for that portal: skip on a per-ontology
  conflict; create (PUT, then POST submission) if absent; if ours, POST a new submission when
  the latest one's `pullLocation` differs, otherwise POST `/pull`. `pullLocation` is the w3id
  file URL when it resolves, else the Pages `versions/latest` URL. Registration failures
  warn. Writes a summary to `$GITHUB_STEP_SUMMARY`. Then runs the collection checks; exit 1
  on any conflict.
- `build.yml`: new job `registries` after `publish`, on `main` when something was deployed,
  environment `ontostart-secrets`, 10-minute limit. Runs even without keys (the open-source
  checks still run). Its failure does not affect publishing (it runs after).

## Documentation

README and template README: a "Register in ontology repositories" section covering the
OntoPortal setup (accounts, acronyms, secret, what happens on publish), the clash checks,
and a table of the other repositories with how to submit, which metadata helps, and links.
Release notes say existing collections add the `ONTOPORTAL_APIKEYS` line to their
`ontostart.yml` to use portals.

## Left to the builder

Module layout, HTTP helper shape, report wording, test fixtures. Live OntoPortal calls are
not testable without a key: unit tests mock HTTP; the open sources are exercised live once.
