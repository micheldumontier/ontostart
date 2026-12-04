import pytest

from conftest import write
from ontostart.config import ConfigError, load_config


def test_load_config_defaults(repo):
    (repo / "ontostart.yaml").write_text("w3id: x\npages: https://p.example/x/\ngist_id: ''\n")
    c = load_config(repo / "ontostart.yaml")
    assert c.sandbox is True and c.foops is True and c.term_docs == "ontospy"
    assert c.aliases == {} and c.legacy_root is None and c.ontologies == {}
    assert c.pages == "https://p.example/x"


def test_load_config_full(repo):
    c = load_config(repo / "ontostart.yaml")
    assert c.pages == "https://micheldumontier.github.io/ontostart"
    assert c.ontologies["suloized-pizza"].compare_unsatisfiable_with == "imports/pizza.owl"
    assert c.aliases == {"testo": "sandbox/testo"}


def test_load_config_legacy_root(repo):
    (repo / "ontostart.yaml").write_text(
        "w3id: x\npages: p\nlegacy_root:\n  path: main\n  name: ontostart\n"
    )
    c = load_config(repo / "ontostart.yaml")
    assert (c.legacy_root.path, c.legacy_root.name) == ("main", "ontostart")


def test_load_config_rejects_missing_w3id(tmp_path):
    p = tmp_path / "ontostart.yaml"
    p.write_text("pages: https://x\n")
    with pytest.raises(ConfigError, match="w3id"):
        load_config(p)


@pytest.mark.parametrize("key", ["sandbox", "catalog", "docs", "versions", "main", "Testo", "te sto", "a/b"])
def test_load_config_rejects_bad_alias_key(tmp_path, key):
    p = tmp_path / "ontostart.yaml"
    p.write_text(f"w3id: x\npages: p\naliases:\n  '{key}': sandbox/testo\n")
    with pytest.raises(ConfigError, match="alias"):
        load_config(p)


def test_load_config_rejects_alias_to_alias(tmp_path):
    p = tmp_path / "ontostart.yaml"
    p.write_text("w3id: x\npages: p\naliases:\n  old: testo/x\n  testo: sandbox/testo\n")
    with pytest.raises(ConfigError, match="alias"):
        load_config(p)


def test_load_config_accepts_alias_to_sandbox(tmp_path):
    p = tmp_path / "ontostart.yaml"
    p.write_text("w3id: x\npages: p\naliases:\n  testo: sandbox/testo\n  old-pizza: pizza\n")
    assert load_config(p).aliases == {"testo": "sandbox/testo", "old-pizza": "pizza"}


def test_load_config_home(tmp_path):
    p = tmp_path / "ontostart.yaml"
    p.write_text("w3id: x\npages: https://x\nhome: site/index.html\n")
    assert load_config(p).home == "site/index.html"
    p.write_text("w3id: x\npages: https://x\n")
    assert load_config(p).home == ""


@pytest.mark.parametrize("home", ["/etc/passwd", "../index.html", "site/../../x.html", "site\\index.html"])
def test_load_config_rejects_bad_home(tmp_path, home):
    p = tmp_path / "ontostart.yaml"
    p.write_text(f"w3id: x\npages: https://x\nhome: '{home}'\n")
    with pytest.raises(ConfigError, match="home"):
        load_config(p)


ONTOPORTAL_OK = """w3id: x
pages: https://alice.github.io/r
ontoportal:
  contact: {name: Jane Doe, email: jane@example.org}
  accounts:
    bioportal: jdoe
    myportal: {user: jd, api: https://data.myportal.org/}
ontologies:
  pizza:
    ontoportal:
      bioportal: JDPIZZA
      myportal: {acronym: JD-PIZZA, name: "Jane's Pizza"}
"""


def test_ontoportal_config_parsed(tmp_path):
    from ontostart.config import PortalAccount, PortalEntry
    (tmp_path / "ontostart.yaml").write_text(ONTOPORTAL_OK)
    c = load_config(tmp_path / "ontostart.yaml")
    assert (c.ontoportal.contact_name, c.ontoportal.contact_email) == ("Jane Doe", "jane@example.org")
    assert c.ontoportal.accounts == {
        "bioportal": PortalAccount("bioportal", "jdoe", "https://data.bioontology.org"),
        "myportal": PortalAccount("myportal", "jd", "https://data.myportal.org"),
    }
    assert c.ontologies["pizza"].ontoportal == {
        "bioportal": PortalEntry("JDPIZZA"), "myportal": PortalEntry("JD-PIZZA", "Jane's Pizza")}


@pytest.mark.parametrize("old, new, match", [
    ("bioportal: JDPIZZA", "bioportal: jdpizza", "pizza.*bioportal"),
    ("bioportal: JDPIZZA", "bioportal: ABCDEFGHIJKLMNOPQ", "pizza.*bioportal"),
    ("bioportal: JDPIZZA", "bioportal: 1PIZZA", "pizza.*bioportal"),
    ("bioportal: JDPIZZA", "agroportal: JDPIZZA", "agroportal"),
    ("myportal: {user: jd, api: https://data.myportal.org/}", "myportal: jd", "myportal"),
    ("api: https://data.myportal.org/", "api: data.myportal.org", "myportal"),
    ("  contact: {name: Jane Doe, email: jane@example.org}\n", "", "contact"),
    ("email: jane@example.org", "email: ''", "contact"),
])
def test_ontoportal_rejects(tmp_path, old, new, match):
    assert old in ONTOPORTAL_OK
    (tmp_path / "ontostart.yaml").write_text(ONTOPORTAL_OK.replace(old, new))
    with pytest.raises(ConfigError, match=match):
        load_config(tmp_path / "ontostart.yaml")


def test_config_without_ontoportal_unchanged(repo):
    c = load_config(repo / "ontostart.yaml")
    assert c.ontoportal is None
    assert all(s.ontoportal == {} for s in c.ontologies.values())


ROOT_OK = """w3id: tasteo
pages: https://alice.github.io/tasteo
term_docs: site
root_ontology:
  target: tasteo
  term_prefix: TASTEO_
ontologies:
  tasteo:
    seed_release: true
"""


def test_root_ontology_parsed(tmp_path):
    from ontostart.config import RootOntology
    (tmp_path / "ontostart.yaml").write_text(ROOT_OK)
    c = load_config(tmp_path / "ontostart.yaml")
    assert c.root_ontology == RootOntology("tasteo", "TASTEO_")
    assert c.ontologies["tasteo"].seed_release is True


@pytest.mark.parametrize("old, new, match", [
    ("term_prefix: TASTEO_", "term_prefix: tasteo", "term_prefix"),
    ("term_prefix: TASTEO_", "term_prefix: 1ABC", "term_prefix"),
    ("term_prefix: TASTEO_", "term_prefix: A/B", "term_prefix"),
    ("  term_prefix: TASTEO_\n", "", "term_prefix"),
    ("target: tasteo", "target: Bad Name", "target"),
    ("term_docs: site\n", "term_docs: site\nhome: site/index.html\n", "home"),
    ("term_docs: site\n", "term_docs: site\nlegacy_root: {path: main, name: x}\n", "legacy_root"),
    ("seed_release: true", "seed_release: yes please", "seed_release"),
])
def test_root_ontology_rejects(tmp_path, old, new, match):
    assert old in ROOT_OK
    (tmp_path / "ontostart.yaml").write_text(ROOT_OK.replace(old, new))
    with pytest.raises(ConfigError, match=match):
        load_config(tmp_path / "ontostart.yaml")


def test_root_ontology_defaults(repo):
    c = load_config(repo / "ontostart.yaml")
    assert c.root_ontology is None and all(not s.seed_release for s in c.ontologies.values())


@pytest.mark.parametrize("old, new, match", [
    ("bioportal: JDPIZZA", 'bioportal: "JDPIZZA\\n"', "acronym"),  # $ would accept a trailing newline
    ("  accounts:\n    bioportal: jdoe\n    myportal: {user: jd, api: https://data.myportal.org/}\n",
     "  accounts: [jdoe]\n", "accounts"),
])
def test_ontoportal_rejects_more(tmp_path, old, new, match):
    assert old in ONTOPORTAL_OK
    (tmp_path / "ontostart.yaml").write_text(ONTOPORTAL_OK.replace(old, new))
    with pytest.raises(ConfigError, match=match):
        load_config(tmp_path / "ontostart.yaml")


@pytest.mark.parametrize("value", ["{}", "false", "[]", '""'])
def test_empty_root_ontology_is_rejected(tmp_path, value):
    (tmp_path / "ontostart.yaml").write_text(f"w3id: x\npages: p\nroot_ontology: {value}\n")
    with pytest.raises(ConfigError, match="root_ontology"):
        load_config(tmp_path / "ontostart.yaml")


def test_term_prefix_with_a_trailing_newline_is_rejected(tmp_path):
    (tmp_path / "ontostart.yaml").write_text(ROOT_OK.replace("term_prefix: TASTEO_", 'term_prefix: "TASTEO_\\n"'))
    with pytest.raises(ConfigError, match="term_prefix"):
        load_config(tmp_path / "ontostart.yaml")


def test_profile_setting(tmp_path):
    (tmp_path / "ontostart.yaml").write_text(
        "w3id: x\npages: p\nprofile: EL\nontologies:\n  skos-thing:\n    profile: Full\n")
    c = load_config(tmp_path / "ontostart.yaml")
    assert c.profile == "EL" and c.ontologies["skos-thing"].profile == "Full"


@pytest.mark.parametrize("yaml_text", ["w3id: x\npages: p\nprofile: dl\n",
                                       "w3id: x\npages: p\nontologies:\n  a:\n    profile: OWL2\n"])
def test_profile_must_be_known(tmp_path, yaml_text):
    (tmp_path / "ontostart.yaml").write_text(yaml_text)
    with pytest.raises(ConfigError, match="profile"):
        load_config(tmp_path / "ontostart.yaml")


def test_full_profile_cannot_compare_unsatisfiable_classes(tmp_path):
    (tmp_path / "ontostart.yaml").write_text(
        "w3id: x\npages: p\nontologies:\n  a:\n    profile: Full\n    compare_unsatisfiable_with: src.owl\n")
    with pytest.raises(ConfigError, match="compare_unsatisfiable_with"):
        load_config(tmp_path / "ontostart.yaml")


@pytest.mark.parametrize("value", ["/etc/rules", "../rules.htaccess", "w3id/../../x", "w3id\\rules"])
def test_w3id_rules_must_be_inside_the_repository(tmp_path, value):
    write(tmp_path / "ontostart.yaml", f"w3id: x\npages: https://a.github.io/x\nw3id_rules: '{value}'\n")
    with pytest.raises(ConfigError, match="w3id_rules"):
        load_config(tmp_path / "ontostart.yaml")


def test_w3id_rules_default_empty(tmp_path):
    write(tmp_path / "ontostart.yaml", "w3id: x\npages: https://a.github.io/x\nw3id_rules: w3id/rules.htaccess\n")
    assert load_config(tmp_path / "ontostart.yaml").w3id_rules == "w3id/rules.htaccess"
