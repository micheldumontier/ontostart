# Registries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Opt-in per-ontology registration in OntoPortal instances, plus namespace clash checks against w3id.org, Bioregistry, prefix.cc and OntoPortal at `init`, on demand, and after every publish to `main`.

**Architecture:** Two new modules, `registries.py` (HTTP seam, open-source lookups, clash rules) and `ontoportal.py` (portal index, per-ontology checks, registration), driven by new CLI commands `clashes` and `register` and by `init`. One new job, `registries`, in `build.yml` runs `ontostart register` after `publish`.

**Tech Stack:** Python ≥3.11 stdlib `urllib` (no new dependencies), rdflib (already used), pytest, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-03-registries-design.md`

## Global Constraints

- No new runtime dependencies; HTTP through one injectable function so every test runs offline.
- An unreachable or malformed source is a warning, never a conflict and never a crash.
- Publishing is never blocked: the new job runs after `publish` and only on `main`.
- Sandbox targets (`status == "sandbox"`) are never registered.
- Acronyms: `^[A-Z][A-Z0-9_-]{0,15}$`. Known portals: `bioportal` `https://data.bioontology.org`, `agroportal` `https://data.agroportal.eu`, `ecoportal` `https://data.ecoportal.lifewatch.eu`, `matportal` `https://rest.matportal.org`.
- Secret name `ONTOPORTAL_APIKEYS`, JSON object portal → key; header `Authorization: apikey token=KEY`.
- Sources: `https://w3id.org/biopragmatics/bioregistry.epm.json`, `http://prefix.cc/popular/all.file.json`, `https://api.github.com/repos/perma-id/w3id.org/contents/ids/{name}`, raw files at `https://raw.githubusercontent.com/perma-id/w3id.org/master/ids/{name}/{file}`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A source returns HTML or truncated JSON (prefix.cc serves HTML on some paths) → warning naming the source, other checks still run. Test in Task 2.
2. `ONTOPORTAL_APIKEYS` unset, empty, not JSON, or missing a listed portal → that portal skipped with a warning; namespace checks still run; exit 0. Test in Task 4.
3. Lower-case or 17-character acronym in `ontostart.yaml` → ConfigError naming the ontology and portal. Test in Task 1.
4. w3id folder whose README names another repo but whose `.htaccess` names our `pages` (a renamed repo) → ours, no conflict. Test in Task 2.
5. A registered entry exactly equal to `https://w3id.org/NAME/` written with `http://` → treated as the same namespace. Test in Task 2.

---

### Task 1: Configuration

**Files:** Modify `src/ontostart/config.py`; Test `tests/test_config.py`

**Interfaces — Produces:**
- `KNOWN_PORTALS: dict[str, str]` (constant above), `ACRONYM_RE`.
- `@dataclass(frozen=True) PortalAccount(name: str, user: str, api: str)`
- `@dataclass(frozen=True) PortalEntry(acronym: str, name: str = "")`
- `@dataclass(frozen=True) OntoPortalConfig(contact_name: str, contact_email: str, accounts: dict[str, PortalAccount])`
- `OntologySettings.ontoportal: dict[str, PortalEntry]` (default empty); `Config.ontoportal: OntoPortalConfig | None = None`.

- [ ] Tests: `test_ontoportal_config_parsed` (string acronym and `{acronym, name}` forms; `accounts: {bioportal: jdoe}` → api from KNOWN_PORTALS; `{user, api}` form for an unknown portal); `test_ontoportal_rejects` parametrized over: lower-case acronym `"pizza"`, `"ABCDEFGHIJKLMNOPQ"` (17), acronym starting with a digit, portal listed without an account, unknown portal without `api`, listed ontology with no `contact`, contact without `email` — each `pytest.raises(ConfigError, match=<ontology or key name>)`; `test_config_without_ontoportal_unchanged` (`config.ontoportal is None`, settings `ontoportal == {}`).
- [ ] Run, see them fail; implement parsing in `load_config` (validation after all ontologies are read, since accounts are collection-level); run all tests; commit "Config: ontoportal accounts, contact and per-ontology acronyms".

### Task 2: Open-source clash checks

**Files:** Create `src/ontostart/registries.py`; Test `tests/test_registries.py`

**Interfaces — Produces:**
- `Http = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]` — (method, url, headers, body) → (status, body); status 0 on a connection error. `http(method, url, headers=None, data=None, timeout=30) -> tuple[int, bytes]` (urllib, follows redirects, User-Agent `ontostart`).
- `@dataclass(frozen=True) Finding(level: str, source: str, message: str)` with level in `"conflict" | "warning" | "info"`.
- `same_or_inside(uri: str, ns: str) -> bool` — scheme-insensitive prefix test.
- `overlap_findings(source: str, ns: str, ours: list[str], entries: list[tuple[str, str]], claimed: bool) -> list[Finding]` — entries are (prefix, namespace); rules exactly as the spec's Clash rules (hosting roots with no path ignored; when not `claimed`, every overlap is a conflict).
- `prefix_findings(source: str, name: str, ns: str, entries) -> list[Finding]` — warning when a prefix equal to `name` (case-insensitive) maps to a namespace other than `ns`.
- `bioregistry_entries(http: Http) -> list[tuple[str, str]]`, `prefixcc_entries(http: Http) -> list[tuple[str, str]]` — raise `SourceError` on non-200 or bad JSON.
- `w3id_claim(name: str, owner_repo: str, pages: str, http: Http, token: str = "") -> tuple[str, list[Finding]]` — returns state `"free" | "ours" | "taken"`; `taken` yields a conflict.
- `open_source_findings(name: str, ours: list[str], owner_repo: str, pages: str, http: Http, token: str = "") -> list[Finding]` — w3id first; `claimed = state == "ours"`; then Bioregistry and prefix.cc; a `SourceError` becomes a warning `"<source> could not be checked: …"`.

- [ ] Tests (fake `Http` returning canned bodies by URL): inside-our-namespace conflict; equal-to-ontology-namespace info; our namespace inside theirs conflict; `https://w3id.org/` root ignored; `http://` vs `https://` equal (Review Focus 5); unclaimed init: exact `ns` match is a conflict; prefix warning; w3id free (404), ours by README `github.com/alice/repo`, ours by `.htaccess` containing pages (Review Focus 4), taken; prefix.cc returning HTML → one warning, Bioregistry still checked (Review Focus 1).
- [ ] Run failing; implement; run all; commit "Clash checks against w3id.org, Bioregistry and prefix.cc".

### Task 3: OntoPortal index, checks and registration

**Files:** Create `src/ontostart/ontoportal.py`; Test `tests/test_ontoportal.py`

**Interfaces — Consumes:** Task 1 types, Task 2 `Http`, `Finding`, `SourceError`, `same_or_inside`. **Produces:**
- `@dataclass PortalIndex(entries: dict[str, tuple[str, set[str]]], uris: list[tuple[str, str]])` — acronym → (name, admin user names); (acronym, submission URI).
- `load_index(account: PortalAccount, apikey: str, http: Http, with_uris: bool) -> PortalIndex` — `GET {api}/ontologies?display=acronym,name,administeredBy&include_views=true`, and when `with_uris` `GET {api}/submissions?display=URI,ontology`; admin user name = last path segment of each `administeredBy` IRI; raises `SourceError`.
- `entry_findings(account: PortalAccount, index: PortalIndex, acronym: str, name: str) -> list[Finding]` — acronym taken by others → conflict with a suggestion; name used by another acronym → conflict; acronym ours → info.
- `namespace_findings(account: PortalAccount, index: PortalIndex, ns: str, ours: dict[str, str]) -> list[Finding]` — `ours` acronym → base IRI; a URI inside `ns` on an acronym we do not administer → conflict.
- `suggest_acronym(w3id: str, ontology: str, taken: set[str]) -> str` — `(w3id + ontology)` upper-cased, non `[A-Z0-9]` dropped, trimmed to 16, then `…2`, `…3` trimmed to fit.
- `register(account, apikey, http, index, acronym, name, submission: dict) -> str` — returns `"registered"`, `"new submission"` or `"refresh requested"`; raises `RegistrationError(str)` with the HTTP status and body. Absent: `PUT /ontologies/{A}` `{acronym, name, administeredBy: [user]}` then `POST /ontologies/{A}/submissions`. Ours: `GET /ontologies/{A}/latest_submission?display=pullLocation`; a different `pullLocation` → POST submission, else `POST /ontologies/{A}/pull`.
- `submission_body(contact_name, contact_email, pull_location, uri, homepage, description, released) -> dict` — `hasOntologyLanguage: "OWL"`, `status: "production"`, `contact: [{name, email}]`, `released`; `description` omitted when empty.

- [ ] Tests (fake `Http` recording calls): index parsing; acronym taken/ours; name clash; foreign URI in our namespace; suggestion `suggest_acronym("ontostart", "pizza", {"ONTOSTARTPIZZA"}) == "ONTOSTARTPIZZA2"` and 16-char trimming; register absent → PUT then POST with auth header `apikey token=K`; ours with same pullLocation → POST pull only; ours with different pullLocation → POST submission; 409/500 → `RegistrationError`.
- [ ] Run failing; implement; run all; commit "OntoPortal: clash checks and registration".

### Task 4: Commands `clashes`, `register`, and the init check

**Files:** Modify `src/ontostart/cli.py`, `src/ontostart/init.py`; Test `tests/test_registries_cli.py`, `tests/test_init.py`

**Interfaces — Consumes:** Tasks 1–3. **Produces:**
- `collection_findings(root: Path, config: Config, http: Http, apikeys: dict[str, str], owner_repo: str, token: str) -> list[Finding]` in `registries.py`: open-source findings + for each account with a key, `load_index(with_uris=True)`, `namespace_findings`, and `entry_findings` for every listed (ontology, portal).
- `apikeys_from_env(value: str | None) -> tuple[dict[str, str], list[Finding]]` — bad JSON → warning.
- `ontostart clashes [--root DIR]` → prints findings (`conflict:`/`warning:`/`info:` prefixes; `::error`/`::warning` annotations when `GITHUB_ACTIONS=true`); exit 1 on any conflict.
- `ontostart register --plan JSON --deployed "safe ..."` → per deployed non-sandbox target with entries: skip on an entry conflict, else `register`; `pullLocation` = `https://w3id.org/{w3id}/{path}/{name}.ttl` when it answers 200, else `{pages}/{path}/versions/latest/{name}.ttl`; homepage `{pages}/{path}/`; title/description via `site._metadata`. Then `collection_findings`. Summary table to `$GITHUB_STEP_SUMMARY` when set. Exit 1 on any conflict, else 0 (registration errors are warnings).
- `init_repo(..., http: Http | None = None)`: when `http` is given, run `open_source_findings(w3id, [], f"{owner}/{repo}", pages, http)` before writing; any conflict → `ConfigError` listing them. CLI `init` passes `registries.http` unless `--no-clash-check`; warnings print to stderr.
- `owner_repo` for `clashes`/`register`: `$GITHUB_REPOSITORY`, else parsed from a `https://OWNER.github.io/REPO` pages URL, else "". GitHub token from `$GITHUB_TOKEN`.

- [ ] Tests: `clashes` exit codes with a fake http (monkeypatch `registries.http`); `register` skips sandbox, skips a conflicting acronym, registers a free one, falls back to the Pages pullLocation when w3id is 404, writes the summary file; missing/bad `ONTOPORTAL_APIKEYS` → warnings, exit 0 (Review Focus 2); init refuses a taken w3id name and writes nothing; `--no-clash-check` skips; existing init tests keep passing offline (http only used from the CLI path, `init_repo` default `None`).
- [ ] Run failing; implement; run all; commit "CLI: clashes and register commands; init checks the w3id name".

### Task 5: Workflow and template wiring

**Files:** Modify `.github/workflows/build.yml`, `template/.github/workflows/ontostart.yml`, `template/ontostart.yaml`; Test `tests/test_workflows.py`

- [ ] Test `test_registries_job`: job `registries` exists, `needs` includes `publish`, `environment: ontostart-secrets`, has `timeout-minutes`, its `if` requires `refs/heads/main`, and it runs `ontostart register`; `ONTOPORTAL_APIKEYS` declared under `workflow_call.secrets` and passed in the template caller.
- [ ] Implement the job modelled on `ontoexplorer` (checkout plan sha, setup-python 3.11, engine install case block, `ontostart register --plan "$PLAN" --deployed "$DEPLOYED_SAFES"` with `ONTOPORTAL_APIKEYS`, `GITHUB_TOKEN: ${{ github.token }}`); add a commented `ontoportal:` example to `template/ontostart.yaml`. Run tests and actionlint; commit "Workflow: registries job after publish".

### Task 6: Documentation

**Files:** Modify `README.md`, `template/README.md`

- [ ] README "Register in ontology repositories": OntoPortal setup (account, acronym with `ontostart clashes` suggestions, contact, secret), what happens on publish, clash rules in plain words, the init check and `--no-clash-check`; table of LOV, Ontobee, OLS, OBO Foundry, DBpedia Archivo, Bioregistry, prefix.cc with how to submit and a link. Template README: a short version pointing to it. Unreleased note for the next release row: collections add `ONTOPORTAL_APIKEYS: ${{ secrets.ONTOPORTAL_APIKEYS }}` to their caller.
- [ ] Commit "Docs: registering in ontology repositories".

### Task 7: Live verification

- [ ] `uv run ontostart clashes` in this repo against the live sources: expect w3id `ours`, no conflicts, exit 0. Note the output.
- [ ] `uv run ontostart init` into a scratch copy of `template/` with `--w3id ontostart` (taken by this repo, other owner) → refused; with a fresh name → accepted.
- [ ] Push the branch, open a PR, confirm CI (engine tests + full ontology check) passes. Merging and releasing are the user's call.
