"""The packages of app/ depend one way only (D-29): models on nothing else, services on models,
controllers on models and services, views on any. A model that imported the screen, the game or the
window could no longer be tested, nor reused, on its own."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"
MAY_USE = {
    "models": {"models"},
    "services": {"models", "services"},
    "controllers": {"models", "services", "controllers"},
    "views": {"models", "services", "controllers", "views"},
}


def _packages_used(module: Path) -> set[str]:
    """The packages of app/ that a module imports, also inside functions."""
    package = module.parent.name
    used: set[str] = set()
    for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1:
                used.add(package)
            elif node.level == 2:
                if node.module:
                    used.add(node.module.split(".")[0])
                else:  # from .. import models
                    used.update(alias.name for alias in node.names)
            elif node.module and node.module.startswith("app."):
                used.add(node.module.split(".")[1])
        elif isinstance(node, ast.Import):
            used.update(alias.name.split(".")[1] for alias in node.names if alias.name.startswith("app."))
    return used & set(MAY_USE)


MODULES = sorted(path for path in APP.glob("*/*.py") if path.parent.name in MAY_USE)


def test_every_module_is_in_one_of_the_four_packages() -> None:
    assert sorted(path.name for path in APP.glob("*.py")) == ["__init__.py"]
    assert {path.parent.name for path in MODULES} == set(MAY_USE)


@pytest.mark.parametrize("module", MODULES, ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_a_module_uses_only_the_layers_below_it(module: Path) -> None:
    package = module.parent.name
    assert _packages_used(module) <= MAY_USE[package], f"app/{package}/{module.name} imports a layer above it"
