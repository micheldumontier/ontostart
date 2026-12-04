import re
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import write
from ontostart.cli import main
from ontostart.config import ConfigError, load_config
from ontostart.htaccess import render_htaccess

ROOT = Path(__file__).resolve().parents[1]


def config():
    return load_config(ROOT / "ontostart.yaml")


def rules(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("RewriteRule")]


def test_render_matches_committed_file():
    committed = (ROOT / "apache/web/ontostart/.htaccess").read_text()
    assert render_htaccess(config()) == committed


def test_render_has_no_forbidden_constructs():
    text = render_htaccess(config())
    assert "{{" not in text
    for line in rules(text):
        for bad in ("R=301", "REQUEST_URI", "HTTP_HOST", "https://w3id.org"):
            assert bad not in line, line
        target = line.split()[2]
        if target != "-":
            assert target.startswith("https://micheldumontier.github.io/ontostart/"), line
            assert line.endswith("[R=303,L]"), line
    for header in ('Header always set Access-Control-Allow-Origin "*"',
                   'Header always merge Vary "Accept"', "Options -MultiViews", "RewriteEngine On"):
        assert header in text.splitlines()


def test_render_lists_no_ontology_names():
    text = render_htaccess(config())
    for name in ("pizza", "pro", "suloized-pizza"):
        assert not re.search(rf"\b{re.escape(name)}\b", text), name


def test_render_states_it_is_generated():
    text = render_htaccess(config())
    assert text.startswith("###")
    assert "ontostart htaccess" in text.split("\n\n")[0]
    assert "ontostart.yaml" in text.split("\n\n")[0]


def test_alias_and_legacy_root_rendered():
    text = render_htaccess(config())
    assert "^testo(/.*)?$" in text and "E=P:sandbox/testo%1" in text
    assert "E=B:main" in text and "E=BONTO:ontostart" in text
    assert r"^(\d+\.\d+\.\d+(/.*)?|versions(/.*)?|docs(/.*)?|ontostart\." in text
    bare = render_htaccess(replace(config(), legacy_root=None, aliases={}))
    assert "testo" not in bare
    assert "Legacy root" not in bare and "E=B:main" not in bare and "BONTO:ontostart" not in bare


def test_sandbox_disabled_renders_no_sandbox_rules():
    text = render_htaccess(replace(config(), sandbox=False, aliases={}))
    assert "sandbox/[a-z0-9]" not in text
    assert "^sandbox/?$" not in text
    # /sandbox... is still never taken for an ontology
    assert "sandbox|" in text


def test_term_docs_parameter():
    assert "[E=TERM_DOCS:ontospy]" in render_htaccess(config())
    assert "[E=TERM_DOCS:site]" in render_htaccess(replace(config(), term_docs="site"))


@pytest.mark.parametrize("aliases", [{"te sto": "sandbox/testo"}, {"testo": "sandbox/te,sto"},
                                     {"testo": ""}, {"testo": "../x"}])
def test_unsafe_alias_rejected(aliases):
    with pytest.raises(ConfigError):
        render_htaccess(replace(config(), aliases=aliases))


def test_cli_writes_htaccess(tmp_path, monkeypatch):
    write(tmp_path / "ontostart.yaml", (ROOT / "ontostart.yaml").read_text())
    monkeypatch.chdir(tmp_path)
    assert main(["htaccess"]) == 0
    assert (tmp_path / "apache/web/ontostart/.htaccess").read_text() == render_htaccess(config())
    assert main(["htaccess", "--out", "x/h.txt"]) == 0
    assert (tmp_path / "x/h.txt").read_text() == render_htaccess(config())


def root_config():
    from ontostart.config import RootOntology
    return replace(config(), w3id="tasteo", pages="https://alice.github.io/tasteo", legacy_root=None,
                   aliases={}, home="", term_docs="site", root_ontology=RootOntology("tasteo", "TASTEO_"))


def test_root_ontology_rendered():
    text = render_htaccess(root_config())
    assert ("RewriteCond %{ENV:P} ^(|\\d+\\.\\d+\\.\\d+(/.*)?|versions(/.*)?|docs(/.*)?"
            "|tasteo\\.(ttl|owl|jsonld|nt)|TASTEO_[A-Za-z0-9_-]*)$") in text
    assert "RewriteRule ^ - [E=B:tasteo,E=REST:%1]" in text
    # the root is the ontology's, so the catalogue answers at /catalog/ only
    assert "RewriteCond %{ENV:P} ^$\n" not in text
    assert "RewriteCond %{ENV:P} ^catalog/?$" in text
    assert "###   /                        ontology tasteo" in text


def test_collections_without_a_root_ontology_render_as_before():
    text = render_htaccess(config())
    assert "Root ontology" not in text and "RewriteCond %{ENV:P} ^$\n" in text


def test_root_render_names_its_test_table():
    assert "apache/tests/root-redirects.tsv" in render_htaccess(root_config())
    assert "apache/tests/root-redirects.tsv" not in render_htaccess(config())


TASTEO_RULES = """# knowledge-graph files of the collection
RewriteRule ^data/void$ https://raw.githubusercontent.com/alice/tasteo/main/kg/void.ttl [R=303,L]
RewriteCond %{ENV:EXT} ^html$
RewriteRule ^shapes/.*$ https://github.com/alice/tasteo/blob/main/shapes/claims.shacl.ttl [R=303,L]
RewriteRule ^shapes/.*$ https://raw.githubusercontent.com/alice/tasteo/main/shapes/claims.shacl.ttl [R=303,L]
"""


def with_rules(tmp_path, text, name="w3id/rules.htaccess"):
    write(tmp_path / name, text)
    return replace(root_config(), w3id_rules=name)


def test_collection_rules_come_first(tmp_path):
    text = render_htaccess(with_rules(tmp_path, TASTEO_RULES), repo=tmp_path)
    assert "### Collection rules, copied from w3id/rules.htaccess" in text
    assert "### The collection rules (w3id/rules.htaccess) may redirect elsewhere." in text
    first = text.index("RewriteRule ^data/void$ https://raw.githubusercontent.com/alice/tasteo/main/kg/void.ttl")
    # after the content negotiation and P, before every OntoStart path rule
    assert text.index("RewriteRule ^(.*)$ - [E=P:$1]") < first < text.index("### Catalogue")
    assert first < text.index("### Root ontology")
    assert "RewriteCond %{ENV:EXT} ^html$\nRewriteRule ^shapes/.*$ https://github.com/" in text


def test_collection_rules_absent_by_default():
    assert "Collection rules" not in render_htaccess(root_config())


def test_collection_rules_file_must_exist(tmp_path):
    cfg = replace(root_config(), w3id_rules="w3id/missing.htaccess")
    with pytest.raises(ConfigError, match="cannot read w3id/missing.htaccess"):
        render_htaccess(cfg, repo=tmp_path)


def test_cli_reads_collection_rules_from_the_repository(tmp_path, monkeypatch):
    write(tmp_path / "ontostart.yaml", "w3id: tasteo\npages: https://alice.github.io/tasteo\n"
                                       "w3id_rules: w3id/rules.htaccess\n")
    write(tmp_path / "w3id/rules.htaccess", TASTEO_RULES)
    monkeypatch.chdir(tmp_path)
    assert main(["htaccess"]) == 0
    assert "^data/void$" in (tmp_path / "apache/web/tasteo/.htaccess").read_text()


@pytest.mark.parametrize("line, message", [
    ("Options +FollowSymLinks", "only RewriteCond and RewriteRule"),
    ("RewriteEngine on", "only RewriteCond and RewriteRule"),
    ("Header set X y", "only RewriteCond and RewriteRule"),
    ("RewriteRule ^a$ https://example.org/a [R=301,L]", r"\[R=303,L\]"),
    ("RewriteRule ^a$ https://example.org/a [R=303]", r"\[R=303,L\]"),
    ("RewriteRule ^a$ https://example.org/a [P,L]", r"\[R=303,L\]"),
    ("RewriteRule ^a$ https://example.org/a [R=303,L,E=P:x]", r"\[R=303,L\]"),
    ("RewriteRule ^a$ https://example.org/a", "expected 'RewriteRule"),
    ("RewriteRule ^a$ - [E=P:x]", "https:// URL with a fixed host"),
    ("RewriteRule ^a$ /local/file.ttl [R=303,L]", "https:// URL with a fixed host"),
    ("RewriteRule ^a$ http://example.org/a [R=303,L]", "https:// URL with a fixed host"),
    ("RewriteRule ^(.*)$ https://%{HTTP_HOST}/$1 [R=303,L]", "https:// URL with a fixed host"),
    ("RewriteRule ^(.*)$ https://$1.example.org/ [R=303,L]", "https:// URL with a fixed host"),
    ("RewriteRule ^a$ https://w3id.org/tasteo/b [R=303,L]", "not redirect to w3id.org"),
    ("RewriteRule ^a$ https://W3ID.org/other [R=303,L]", "not redirect to w3id.org"),
    ('RewriteRule "^a b$" https://example.org/a [R=303,L]', "without quotes"),
    ("RewriteRule ^a$ \\", "without quotes"),
    ("RewriteCond %{HTTP_ACCEPT} html [NC,L]", "RewriteCond flags"),
    ("RewriteCond %{HTTP_ACCEPT} html", "has no RewriteRule"),
])
def test_collection_rules_are_checked(tmp_path, line, message):
    with pytest.raises(ConfigError, match=message) as e:
        render_htaccess(with_rules(tmp_path, f"# ok\n{line}\n"), repo=tmp_path)
    # the error names the file, and the line unless the file ends too early
    where = "w3id/rules.htaccess:" if message == "has no RewriteRule" else "w3id/rules.htaccess:2:"
    assert str(e.value).startswith(where)


def test_collection_rules_accept_the_allowed_forms(tmp_path):
    check = "\n".join([
        "RewriteCond %{HTTP_ACCEPT} text/html [NC,OR]",
        "RewriteCond %{ENV:EXT} ^html$",
        "RewriteRule ^(TERM_\\d+)$ https://example.org/doc.html#$1 [R=303,NE,L]",
        "RewriteRule ^m/(.*)$ https://example.org/m/$1 [R=303,L,NC,QSD]",
    ])
    render_htaccess(with_rules(tmp_path, check), repo=tmp_path)
