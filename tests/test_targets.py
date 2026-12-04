import json

import pytest

from conftest import write
from ontostart.cli import main
from ontostart.config import ConfigError, load_config
from ontostart.targets import Target, find_targets, make_plan


def cfg(repo):
    return load_config(repo / "ontostart.yaml")


def paths(plan):
    return [t.path for t in plan.targets]


def test_find_targets(repo):
    t = {x.path: x for x in find_targets(repo, cfg(repo))}
    assert t["pizza"].base_iri == "https://w3id.org/ontostart/pizza/" and t["pizza"].status == "stable"
    assert t["sandbox/testo"].safe == "sandbox-testo" and t["sandbox/testo"].status == "sandbox"
    assert t["sandbox/testo"].base_iri == "https://w3id.org/ontostart/sandbox/testo/"
    assert t["suloized-pizza"].status == "experimental"
    assert t["suloized-pizza"].catalog.name == "catalog-v001.xml"
    assert t["suloized-pizza"].compare_with == repo / "ontologies/suloized-pizza/imports/pizza.owl"
    assert t["pizza"].catalog is None and t["pizza"].compare_with is None
    assert [x.path for x in find_targets(repo, cfg(repo))] == sorted(t)


def test_find_targets_empty_repo(tmp_path):
    write(tmp_path / "ontostart.yaml", "w3id: x\npages: p\n")
    assert find_targets(tmp_path, load_config(tmp_path / "ontostart.yaml")) == []


@pytest.mark.parametrize("bad", ["Alice", "main", "catalog", "testo", "versions", "docs", "sandbox"])
def test_invalid_and_reserved_names(repo, bad):
    write(repo / "ontologies" / bad / f"{bad}.ttl")
    with pytest.raises(ConfigError, match=bad):
        find_targets(repo, cfg(repo))


def test_folder_without_matching_file(repo):
    write(repo / "ontologies/x/y.ttl")
    with pytest.raises(ConfigError, match="x"):
        find_targets(repo, cfg(repo))


def test_plan_main_push_changed_only(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontologies/pizza/pizza.ttl"])
    assert paths(p) == ["pizza"] and p.publish and p.bump


def test_plan_multiple_changed_folders(repo):
    p = make_plan(repo, cfg(repo), "main", "push",
                  ["ontologies/pizza/pizza.ttl", "sandbox/testo/README.md", "README.md"])
    assert paths(p) == ["pizza", "sandbox/testo"]


def test_plan_prefix_is_not_folder_match(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontologies/pizza-other/x.ttl"])
    assert p.targets == []


def test_plan_config_change_builds_all(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontostart.yaml"])
    assert paths(p) == ["pizza", "sandbox/testo", "suloized-pizza"]


def test_plan_sandbox_branch(repo):
    p = make_plan(repo, cfg(repo), "sandbox/testo", "push", ["ontologies/pizza/pizza.ttl"])
    assert paths(p) == ["sandbox/testo"] and p.publish and p.bump


def test_sandbox_branch_without_folder(repo):
    with pytest.raises(ConfigError, match="sandbox/alice/alice.ttl"):
        make_plan(repo, cfg(repo), "sandbox/alice", "push", [])


def test_nested_sandbox_branch(repo):
    with pytest.raises(ConfigError):
        make_plan(repo, cfg(repo), "sandbox/a/b", "push", [])


def test_plan_pr_from_sandbox_branch_uses_changed_files(repo):
    p = make_plan(repo, cfg(repo), "sandbox/testo", "pull_request", ["ontologies/pizza/pizza.ttl"])
    assert paths(p) == ["pizza"] and not p.publish and not p.bump
    p = make_plan(repo, cfg(repo), "sandbox/a/b", "pull_request", ["sandbox/testo/testo.ttl"])
    assert paths(p) == ["sandbox/testo"] and not p.publish


def test_plan_dispatch_on_sandbox_branch(repo):
    p = make_plan(repo, cfg(repo), "sandbox/testo", "workflow_dispatch", None)
    assert paths(p) == ["sandbox/testo"] and p.publish and not p.bump


def test_plan_other_branch_and_pr(repo):
    p = make_plan(repo, cfg(repo), "feature", "push", ["ontologies/pizza/pizza.ttl"])
    assert paths(p) == ["pizza"] and not p.publish and not p.bump
    p = make_plan(repo, cfg(repo), "main", "pull_request", ["ontologies/pizza/pizza.ttl"])
    assert paths(p) == ["pizza"] and not p.publish and not p.bump


def test_plan_dispatch(repo):
    p = make_plan(repo, cfg(repo), "main", "workflow_dispatch", None, only="pizza", bump=False)
    assert paths(p) == ["pizza"] and p.publish and not p.bump
    p = make_plan(repo, cfg(repo), "main", "workflow_dispatch", None)
    assert len(p.targets) == 3 and p.publish and not p.bump
    p = make_plan(repo, cfg(repo), "main", "workflow_dispatch", None, bump=True)
    assert p.bump


def test_plan_only_unknown(repo):
    with pytest.raises(ConfigError, match="nope"):
        make_plan(repo, cfg(repo), "main", "workflow_dispatch", None, only="nope")


def test_sandbox_disabled(repo):
    (repo / "ontostart.yaml").write_text("w3id: ontostart\npages: p\nsandbox: false\n")
    assert [t.path for t in find_targets(repo, cfg(repo))] == ["pizza", "suloized-pizza"]
    with pytest.raises(ConfigError):
        make_plan(repo, cfg(repo), "sandbox/testo", "push", [])


def test_target_json_round_trip(repo):
    for t in find_targets(repo, cfg(repo)):
        data = json.loads(json.dumps(t.to_json()))
        assert data["file"] == f"{t.folder.relative_to(repo).as_posix()}/{t.name}.ttl"
        assert Target.from_json(data, repo) == t


def test_cli_plan(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo)
    (repo / "changed.txt").write_text("ontologies/pizza/pizza.ttl\n")
    assert main(["plan", "--ref", "main", "--event", "push", "--changed-file", "changed.txt"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    data = json.loads(out)
    assert [t["path"] for t in data["targets"]] == ["pizza"]
    assert data["publish"] is True and data["bump"] is True
    assert data["foops"] is True and data["gist_id"] == "abc"


@pytest.mark.parametrize("event,changed,expected", [
    ("push", ["site/index.html"], True),
    ("push", ["ontostart.yaml"], True),
    ("push", ["ontologies/pizza/pizza.ttl"], False),
    ("workflow_dispatch", None, True),
])
def test_plan_home_refresh(repo, monkeypatch, capsys, event, changed, expected):
    import json
    from ontostart.cli import main
    (repo / "ontostart.yaml").write_text((repo / "ontostart.yaml").read_text() + "home: site/index.html\n")
    monkeypatch.chdir(repo)
    args = ["plan", "--ref", "main", "--event", event]
    if changed is not None:
        (repo / "changed.txt").write_text("\n".join(changed) + "\n")
        args += ["--changed-file", str(repo / "changed.txt")]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["home"] is expected


def test_plan_home_false_without_home_or_publish(repo, monkeypatch, capsys):
    import json
    from ontostart.cli import main
    monkeypatch.chdir(repo)
    assert main(["plan", "--ref", "main", "--event", "workflow_dispatch"]) == 0
    assert json.loads(capsys.readouterr().out)["home"] is False
    (repo / "ontostart.yaml").write_text((repo / "ontostart.yaml").read_text() + "home: site/index.html\n")
    assert main(["plan", "--ref", "feature", "--event", "push"]) == 0
    assert json.loads(capsys.readouterr().out)["home"] is False


def bumped(p):
    return [t.path for t in p.targets if t.bump]


def test_config_change_rebuilds_all_but_bumps_none(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontostart.yaml"])
    assert len(p.targets) == 3 and p.publish
    assert bumped(p) == [] and not p.bump


def test_config_change_with_ontology_change_bumps_only_that_one(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontostart.yaml", "ontologies/pizza/pizza.ttl"])
    assert len(p.targets) == 3
    assert bumped(p) == ["pizza"] and p.bump


def test_changed_folders_are_bumped(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontologies/pizza/pizza.ttl"])
    assert bumped(p) == ["pizza"]


def test_sandbox_branch_push_bumps_its_target(repo):
    p = make_plan(repo, cfg(repo), "sandbox/testo", "push", ["README.md"])
    assert bumped(p) == ["sandbox/testo"]


def test_dispatch_bump_input_applies_to_every_target(repo):
    p = make_plan(repo, cfg(repo), "main", "workflow_dispatch", None, bump=True)
    assert len(bumped(p)) == 3
    p = make_plan(repo, cfg(repo), "main", "workflow_dispatch", None, bump=False)
    assert bumped(p) == []


def test_undiffable_push_bumps_every_target(repo):
    p = make_plan(repo, cfg(repo), "main", "push", None)
    assert len(bumped(p)) == 3


def test_target_json_round_trip_keeps_bump(repo):
    p = make_plan(repo, cfg(repo), "main", "push", ["ontologies/pizza/pizza.ttl"])
    t = p.targets[0]
    assert t.to_json()["bump"] is True
    assert Target.from_json(t.to_json(), repo) == t


def test_engine_upgrade_rebuilds_all_but_bumps_none(repo):
    # Merging an engine upgrade (the release in uses:) republishes every ontology with it.
    p = make_plan(repo, cfg(repo), "main", "push", [".github/workflows/ontostart.yml"])
    assert paths(p) == ["pizza", "sandbox/testo", "suloized-pizza"] and p.publish
    assert bumped(p) == [] and not p.bump


def test_engine_upgrade_pull_request_checks_all(repo):
    p = make_plan(repo, cfg(repo), "dependabot/github_actions/x", "pull_request",
                  [".github/workflows/ontostart.yml", ".github/workflows/w3id-pr.yml"])
    assert len(p.targets) == 3 and not p.publish


def test_other_workflow_changes_build_nothing(repo):
    p = make_plan(repo, cfg(repo), "main", "push", [".github/workflows/w3id-pr.yml"])
    assert p.targets == []


@pytest.mark.parametrize("engine_file", [
    "src/ontostart/site.py", "pyproject.toml", "uv.lock", ".github/workflows/build.yml"])
def test_self_engine_change_checks_every_ontology(repo, engine_file):
    # This repository builds with the engine in its own checkout, so changing the
    # engine may change every ontology's checks and pages.
    p = make_plan(repo, cfg(repo), "dependabot/x", "pull_request", [engine_file], self_engine=True)
    assert len(p.targets) == 3 and not p.publish


def test_self_engine_change_on_push_rebuilds_but_bumps_only_edited(repo):
    p = make_plan(repo, cfg(repo), "main", "push",
                  ["src/ontostart/site.py", "ontologies/pizza/pizza.ttl"], self_engine=True)
    assert len(p.targets) == 3 and bumped(p) == ["pizza"]


def test_engine_files_mean_nothing_to_other_collections(repo):
    p = make_plan(repo, cfg(repo), "main", "pull_request",
                  ["src/x.py", "pyproject.toml", "uv.lock", ".github/workflows/build.yml"])
    assert p.targets == []


def test_cli_plan_self_engine(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo)
    (repo / "changed.txt").write_text("uv.lock\n")
    args = ["plan", "--ref", "x", "--event", "pull_request", "--changed-file", "changed.txt"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["targets"] == []
    assert main(args + ["--self-engine"]) == 0
    assert len(json.loads(capsys.readouterr().out)["targets"]) == 3


def with_root(repo, target="pizza"):
    (repo / "ontostart.yaml").write_text(
        (repo / "ontostart.yaml").read_text() + f"root_ontology:\n  target: {target}\n  term_prefix: PZ_\n")
    return cfg(repo)


def test_root_ontology_owns_the_namespace_root(repo):
    t = {x.path: x for x in find_targets(repo, with_root(repo))}
    assert t["pizza"].base_iri == "https://w3id.org/ontostart/"
    assert t["suloized-pizza"].base_iri == "https://w3id.org/ontostart/suloized-pizza/"
    assert t["sandbox/testo"].base_iri == "https://w3id.org/ontostart/sandbox/testo/"


@pytest.mark.parametrize("target", ["nope", "testo"])  # missing; only a sandbox ontology
def test_root_ontology_target_must_be_a_public_ontology(repo, target):
    with pytest.raises(ConfigError, match=f"root_ontology.*{target}"):
        find_targets(repo, with_root(repo, target))


@pytest.mark.parametrize("changed, bumps", [
    (["ontologies/pizza/README.md"], False),            # documentation only: rebuild, no release
    (["ontologies/pizza/docs/notes.md"], False),
    (["ontologies/pizza/pizza.ttl"], True),
    (["ontologies/pizza/README.md", "ontologies/pizza/pizza.ttl"], True),
    (["ontologies/suloized-pizza/imports/pizza.owl"], True),
    (["ontologies/suloized-pizza/catalog-v001.xml"], True),
])
def test_only_ontology_files_make_a_release(repo, changed, bumps):
    p = make_plan(repo, cfg(repo), "main", "push", changed)
    target = changed[0].split("/")[1]
    assert [t.path for t in p.targets] == [target]
    assert bumped(p) == ([target] if bumps else [])


def test_targets_carry_their_profile(repo):
    (repo / "ontostart.yaml").write_text((repo / "ontostart.yaml").read_text()
                                         .replace("    status: experimental\n", "    status: experimental\n    profile: Full\n")
                                         + "profile: EL\n")
    t = {x.path: x for x in find_targets(repo, cfg(repo))}
    assert (t["pizza"].profile, t["suloized-pizza"].profile, t["sandbox/testo"].profile) == ("EL", "Full", "EL")
    assert Target.from_json(t["suloized-pizza"].to_json(), repo).profile == "Full"
