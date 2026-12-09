"""Check the hand-written stubs in typings/ against the installed libraries, with mypy's stubtest.

Usage (from the repository):
    python scripts/check_stubs.py              # every stubbed library; needs a graphical session
    python scripts/check_stubs.py --headless   # without pyautogui and pynput (as in CI)

The stubs declare only what the application calls, so only that is compared
(``--ignore-missing-stub``): a name the stub has, with a different signature or
kind, fails. pyautogui and pynput connect to the display server when imported,
so a machine without one (CI) checks the other libraries only.
Intended differences are listed, each with its reason, in typings/stubtest_allowlist.txt.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TYPINGS = REPO_ROOT / "typings"
HEADLESS = ["pyperclip", "pytesseract"]
NEEDS_DISPLAY = ["pyautogui", "pynput"]


def command(modules: list[str], *, headless: bool) -> list[str]:
    checked = [sys.executable, "-m", "mypy.stubtest", *modules, "--ignore-missing-stub"]
    allowlist = ["--allowlist", str(TYPINGS / "stubtest_allowlist.txt")]
    # The pynput entries are unused when pynput is skipped
    return checked + allowlist + (["--ignore-unused-allowlist"] if headless else [])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--headless", action="store_true", help="skip the libraries that need a display")
    args = parser.parse_args(argv)
    modules = HEADLESS if args.headless else HEADLESS + NEEDS_DISPLAY
    # Not the project's mypy settings: under them stubtest passed stubs it should have refused
    # (checked 2026-12-08 with planted errors). Only typings/ is put on the path.
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder, "mypy.ini")
        config.write_text("[mypy]\n", encoding="utf-8")
        env = {**os.environ, "MYPYPATH": str(TYPINGS)}
        checked = command(modules, headless=args.headless) + ["--mypy-config-file", str(config)]
        return subprocess.run(checked, env=env, cwd=REPO_ROOT, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
