from pathlib import Path

import pytest

CONFIG = """\
w3id: ontostart
pages: https://micheldumontier.github.io/ontostart/
gist_id: abc
aliases:
  testo: sandbox/testo
ontologies:
  suloized-pizza:
    status: experimental
    compare_unsatisfiable_with: imports/pizza.owl
"""


def write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    write(tmp_path / "ontostart.yaml", CONFIG)
    write(tmp_path / "ontologies/pizza/pizza.ttl")
    write(tmp_path / "ontologies/suloized-pizza/suloized-pizza.ttl")
    write(tmp_path / "ontologies/suloized-pizza/catalog-v001.xml")
    write(tmp_path / "sandbox/testo/testo.ttl")
    return tmp_path


@pytest.fixture(autouse=True)
def offline(request, monkeypatch):
    """Tests never reach real registries: requests answer as if the network were down,
    unless a test installs its own fake or is marked real_http."""
    if request.node.get_closest_marker("real_http"):
        return
    from ontostart import registries
    monkeypatch.setattr(registries, "http", lambda *a, **k: (0, b""))
