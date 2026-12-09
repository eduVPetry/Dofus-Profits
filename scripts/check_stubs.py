"""Check the hand-written stubs in typings/ against the installed libraries, with mypy's stubtest.

Usage (from anywhere):
    python scripts/check_stubs.py

typings/ holds only libraries that ship no types and have none in typeshed (pyautogui,
pynput, pyperclip and python-xlib use typeshed's types-* packages, dev-requirements.txt).
The stubs declare only what the application calls, so only that is compared
(``--ignore-missing-stub``): a name the stub has, with a different signature or kind, fails.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TYPINGS = REPO_ROOT / "typings"
MODULES = ["pytesseract"]


def main() -> int:
    # Not the project's mypy settings: under them stubtest passed stubs it should have refused
    # (checked 2026-12-08 with planted errors). Only typings/ is put on the path.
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
        return subprocess.run(command, env=env, cwd=REPO_ROOT, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
