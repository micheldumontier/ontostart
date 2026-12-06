import os
import subprocess
from pathlib import Path

import pytest
import yaml

from ontostart.checks import CHECK_BUDGET

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"

# Steps that call slow or external tools and so need their own limit.
SLOW_STEPS = {
    "Download ROBOT (checksum-verified)",
    "Install OntoSpy and pyLODE",
    "OntoSpy docs",
    "pyLODE docs",
}
OTHER_STEPS_MINUTES = 8  # checkout, setup, engine install, version, variants, site, upload


def test_build_job_fits_its_time_limit():
    job = yaml.safe_load((WORKFLOWS / "build.yml").read_text())["jobs"]["build"]
    steps = {s["name"]: s for s in job["steps"]}
    assert SLOW_STEPS <= set(steps)
    limits = {name: steps[name].get("timeout-minutes") for name in SLOW_STEPS}
    assert all(limits.values()), limits
    worst_case = sum(limits.values()) + CHECK_BUDGET / 60 + OTHER_STEPS_MINUTES
    assert worst_case <= job["timeout-minutes"], (worst_case, job["timeout-minutes"])


ENGINE_PATHS = {"src/**", "pyproject.toml", "uv.lock", ".github/workflows/build.yml"}


def test_this_repository_checks_ontologies_on_engine_pull_requests():
    # Dependabot's pull requests for the engine's actions and packages change only these
    # files; the collection workflow must run on them and plan every ontology.
    workflow = yaml.safe_load((WORKFLOWS / "ontostart.yml").read_text())
    pr_paths = set(workflow[True]["pull_request"]["paths"])  # PyYAML reads "on" as True
    assert ENGINE_PATHS <= pr_paths
    assert ".github/workflows/ontostart.yml" in pr_paths
    plan = (WORKFLOWS / "build.yml").read_text()
    assert 'if [ -z "$ENGINE_REF" ]; then args+=(--self-engine); fi' in plan


def test_registries_job_runs_after_publish_on_main():
    build = yaml.safe_load((WORKFLOWS / "build.yml").read_text())
    job = build["jobs"]["registries"]
    assert "publish" in job["needs"] and "plan" in job["needs"]
    assert job["environment"] == "ontostart-secrets" and job["timeout-minutes"] <= 15
    assert "refs/heads/main" in job["if"]
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert "ontostart register" in run
    assert "ONTOPORTAL_APIKEYS" in build[True]["workflow_call"]["secrets"]


def test_template_passes_the_portal_keys():
    template = Path(__file__).resolve().parent.parent / "template"
    caller = yaml.safe_load((template / ".github/workflows/ontostart.yml").read_text())
    secrets = next(iter(caller["jobs"].values()))["secrets"]
    assert secrets["ONTOPORTAL_APIKEYS"] == "${{ secrets.ONTOPORTAL_APIKEYS }}"


def test_engine_tests_run_the_root_ontology_redirect_table():
    steps = yaml.safe_load((WORKFLOWS / "engine-tests.yml").read_text())["jobs"]["test"]["steps"]
    run = "\n".join(s.get("run", "") for s in steps)
    assert "apache/tests/root-redirects.tsv" in run and "tests/fixtures/root" in run


def test_ontoexplorer_takes_the_iri_from_the_plan():
    job = yaml.safe_load((WORKFLOWS / "build.yml").read_text())["jobs"]["ontoexplorer"]
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert ".base_iri" in run and "w3id.org/$w3id/$name/" not in run


def test_registries_job_reads_the_published_versions():
    job = yaml.safe_load((WORKFLOWS / "build.yml").read_text())["jobs"]["registries"]
    downloads = [s for s in job["steps"] if "download-artifact" in s.get("uses", "")]
    assert downloads and downloads[0]["with"]["pattern"] == "ontology-*"
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert "--results" in run


def test_foops_assesses_the_published_release():
    jobs = yaml.safe_load((WORKFLOWS / "build.yml").read_text())["jobs"]
    build_steps = " ".join(s.get("name", "") + s.get("run", "") for s in jobs["build"]["steps"])
    assert "foops.linkeddata.es" not in build_steps and "--foops-pending" in build_steps
    foops = jobs["foops"]
    assert "publish" in foops["needs"] and foops["timeout-minutes"] <= 45
    run = "\n".join(s.get("run", "") for s in foops["steps"])
    assert "foops.linkeddata.es" in run and "ontostart foops" in run and "versionInfo" in run
    assert "foops" in jobs["badges"]["needs"]


def test_w3id_pr_does_not_need_a_full_repo_token():
    # Review: gh auth login insists on the full 'repo' scope; GH_TOKEN does not, so the
    # W3ID_TOKEN can be a classic token with public_repo and workflow only.
    text = (WORKFLOWS / "w3id-pr.yml").read_text()
    assert "gh auth login --with-token" not in text
    job = yaml.safe_load(text)["jobs"]["make-pr"]
    assert job["env"]["GH_TOKEN"] == "${{ secrets.W3ID_TOKEN }}"
    readme = (WORKFLOWS.parent.parent / "README.md").read_text()
    assert "`public_repo` and `workflow`" in readme and "scopes `repo`" not in readme


@pytest.mark.parametrize("organization, exit_code", [(False, 0), (True, 0), (False, 47), (True, 47)])
def test_w3id_fork_uses_supported_flags_and_reports_failures(tmp_path, organization, exit_code):
    steps = yaml.safe_load((WORKFLOWS / "w3id-pr.yml").read_text())["jobs"]["make-pr"]["steps"]
    fork = next(step for step in steps if step["name"] == "Fork upstream (idempotent)")
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit "$FORK_EXIT_CODE"\n')
    gh.chmod(0o755)
    env = {
        **os.environ,
        "PATH": os.pathsep.join((str(tmp_path), os.environ["PATH"])),
        "TARGET_IS_ORG": str(organization).lower(),
        "FORK_OWNER": "test-owner",
        "W3ID_UPSTREAM_REPO": "perma-id/w3id.org",
        "FORK_EXIT_CODE": str(exit_code),
    }
    result = subprocess.run(["bash", "-e", "-c", fork["run"]], env=env, capture_output=True, text=True)
    expected_args = ["repo", "fork", "perma-id/w3id.org", "--clone=false"]
    if organization:
        expected_args += ["--org", "test-owner"]
    assert result.stdout.splitlines() == expected_args
    assert result.returncode == exit_code


def test_foops_job_handles_single_artifacts_and_unresolved_iris():
    # Review: with one artifact download-artifact drops the folder; a new collection's IRIs 404.
    jobs = yaml.safe_load((WORKFLOWS / "build.yml").read_text())["jobs"]
    run = "\n".join(s.get("run", "") for s in jobs["foops"]["steps"])
    assert "ontology-$safe/result.json" not in run and "-name result.json" in run
    assert "does not resolve" in run and 'grep -qF "\\"$version\\""' in run
    assert "find . -type d -name foops" not in run           # an ontology named foops is not wiped
    # a page without an assessment is retried, by the publish step and the foops job alike
    assert 'grep -qE "foops-(pending|retry)" "$page"' in run
    publish = "\n".join(s.get("run", "") for s in jobs["publish"]["steps"])
    assert 'grep -qE "foops-(pending|retry)" "$report"' in publish
    push = next(s for s in jobs["foops"]["steps"] if s.get("name") == "Add the reports to gh-pages")
    assert push["if"] == "always()"
