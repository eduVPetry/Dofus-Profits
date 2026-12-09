"""Guards against tooling drift between CI, pre-commit and local development (DEP-02)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _pinned(package: str) -> str:
    text = (ROOT / "constraints.txt").read_text(encoding="utf-8")
    match = re.search(rf"^{re.escape(package)}==([^\s;]+)", text, flags=re.MULTILINE)
    assert match, f"{package} is not pinned in constraints.txt"
    return match.group(1)


def test_pre_commit_ruff_matches_constraints() -> None:
    config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    match = re.search(r"ruff-pre-commit\s*\n\s*rev:\s*v?(\S+)", config)
    assert match, "ruff-pre-commit rev not found"
    assert match.group(1) == _pinned("ruff")


def test_single_mypy_configuration() -> None:
    # mypy reads mypy.ini before pyproject.toml; two configs silently disable one of them (TST-03).
    assert not (ROOT / "mypy.ini").exists()
    assert "[tool.mypy]" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_old_xlib_fork_is_never_installed() -> None:
    # python3-xlib (required by pyautogui) overwrites part of python-xlib (pynput's): both install "Xlib".
    overrides = (ROOT / "overrides.txt").read_text(encoding="utf-8")
    assert re.search(r"^python3-xlib ; sys_platform == \"never\"", overrides, flags=re.MULTILINE)
    constraints = (ROOT / "constraints.txt").read_text(encoding="utf-8")
    assert re.search(r"^python3-xlib==\S+ ; sys_platform == 'never'", constraints, flags=re.MULTILINE)
    assert _pinned("python-xlib")


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs the git repository")
def test_every_tracked_text_file_uses_lf() -> None:
    # D-31: one line ending, so diffs show only real changes. .gitattributes makes git store and
    # check out LF on every system; this catches a file committed before it, or an editor's CRLF.
    assert "* text=auto eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    listing = subprocess.run(
        ["git", "ls-files", "--eol"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    # Each line: "i/<index> w/<working tree> attr/...\t<path>"; a file with some CRLF lines is "mixed"
    not_lf = [
        line.split("\t")[-1]
        for line in listing
        if any(state.split("/")[1] in ("crlf", "mixed") for state in line.split()[:2])
    ]
    assert not_lf == [], f"CRLF line endings in: {not_lf}"
