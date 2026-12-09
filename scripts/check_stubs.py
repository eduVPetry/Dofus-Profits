"""Check the hand-written stubs in typings/ against the installed libraries, with mypy's stubtest.

Usage (from anywhere):
    python scripts/check_stubs.py

typings/ holds only libraries that ship no types and have none in typeshed (pyautogui,
pynput, pyperclip and python-xlib use typeshed's types-* packages, dev-requirements.txt).
The stubs declare only what the application calls, so only that is compared
(``--ignore-missing-stub``): a name the stub has, with a different signature or kind, fails.
Enums are the exception: they are declared in full, since with some members missing mypy
concludes that a value can only be one of those. stubtest neither reports a missing member
(--ignore-missing-stub) nor compares values, so each enum is compared here, name by name.
stubtest cannot see attributes set in ``__init__``: a misspelt one passes.
"""

from __future__ import annotations

import ast
import importlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TYPINGS = REPO_ROOT / "typings"
# A library is checked where it can be imported: pygetwindow refuses to be imported but on
# Windows, and jeepney (D-Bus) is installed on Linux only. CI checks both.
MODULES = ["pytesseract", "pygetwindow" if sys.platform == "win32" else "jeepney"]


ENUM_BASES = {"Enum", "IntEnum", "IntFlag", "Flag", "StrEnum"}


def enum_differences(modules: list[str]) -> list[str]:
    """Each enum of a stub against the library's: the same members, with the same values."""
    differences: list[str] = []
    for stub in sorted(TYPINGS.rglob("*.pyi")):
        module = ".".join(stub.relative_to(TYPINGS).with_suffix("").parts).removesuffix(".__init__")
        if module.split(".")[0] not in modules:
            continue
        for node in ast.parse(stub.read_text(encoding="utf-8")).body:
            if not isinstance(node, ast.ClassDef) or not any(
                isinstance(base, ast.Name) and base.id in ENUM_BASES for base in node.bases
            ):
                continue
            declared = {
                line.targets[0].id: ast.literal_eval(line.value)
                for line in node.body
                if isinstance(line, ast.Assign) and isinstance(line.targets[0], ast.Name)
            }
            members = getattr(importlib.import_module(module), node.name).__members__
            actual = {name: member.value for name, member in members.items()}
            if declared != actual:
                differences.append(f"{module}.{node.name}: the stub has {declared}, the library {actual}")
    return differences


def main() -> int:
    """Run stubtest on the hand-written stubs and compare their enums; 0 when they match the libraries."""
    # Not the project's mypy settings: under them stubtest passed stubs it should have refused
    # (checked with deliberately wrong stubs). Only typings/ is put on the path.
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder, "mypy.ini")
        config.write_text("[mypy]\n", encoding="utf-8")
        env = {**os.environ, "MYPYPATH": str(TYPINGS)}
        command = [
            sys.executable,
            "-m",
            "mypy.stubtest",
            *MODULES,
            "--ignore-missing-stub",
            "--mypy-config-file",
            str(config),
        ]
        failed = subprocess.run(command, env=env, cwd=REPO_ROOT, check=False).returncode
    differences = enum_differences(MODULES)
    for difference in differences:
        print(f"error: {difference}")
    return 1 if failed or differences else 0


if __name__ == "__main__":
    sys.exit(main())
