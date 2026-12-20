"""Fixtures of the packaging's tests: its modules, which import each other by name from their folder."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable
from typing import Any

import pytest

from app.models.path_utils import REPOSITORY_ROOT

_FOLDER = REPOSITORY_ROOT / "packaging"


@pytest.fixture
def packaging_module(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Any]:
    """Import a module of ``packaging/`` by name, anew for each test, with those it imports."""
    monkeypatch.syspath_prepend(str(_FOLDER))
    for file in _FOLDER.glob("*.py"):
        monkeypatch.delitem(sys.modules, file.stem, raising=False)
    return importlib.import_module
