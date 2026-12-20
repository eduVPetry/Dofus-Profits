"""Loads the programs of ``scripts/``, which is not a package, for the tests to call their functions."""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType

from app.models.path_utils import REPOSITORY_ROOT


def load_script(name: str) -> ModuleType:
    """The module of ``scripts/<name>.py``."""
    spec = importlib.util.spec_from_file_location(name, REPOSITORY_ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # as an import would: dataclasses look their module up there
    spec.loader.exec_module(module)
    return module
