"""Dependency direction: the web interface sits on top, nothing imports it."""

import ast
from pathlib import Path

import pytest

from appkit_vault.hosts import host_header_form

PACKAGE = Path(__file__).parents[1] / "appkit_vault"
BELOW_THE_UI = ["api", "auth", "crypto", "storage"]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


@pytest.mark.parametrize("layer", BELOW_THE_UI)
def test_layer_does_not_import_the_ui(layer: str) -> None:
    offenders = {
        str(path.relative_to(PACKAGE)): sorted(
            name for name in _imports(path) if name.startswith("appkit_vault.ui")
        )
        for path in (PACKAGE / layer).rglob("*.py")
    }

    assert {file: names for file, names in offenders.items() if names} == {}


@pytest.mark.parametrize(
    ("name", "header"),
    [("localhost", "localhost"), ("127.0.0.1", "127.0.0.1"), ("::1", "[::1]")],
)
def test_host_header_form(name: str, header: str) -> None:
    assert host_header_form(name) == header
