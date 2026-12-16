"""List the newer versions of the pinned dependencies, changing nothing.

Usage (from anywhere):
    python scripts/check_updates.py            # check now
    python scripts/check_updates.py --weekly   # only if the last check that worked is a week old

Runs the command constraints.txt gives to regenerate itself, with ``--upgrade``, and compares its
versions with the pinned ones. A pre-push hook runs it with ``--weekly``, which never fails: neither
an update nor a missing network may stop a push. It does not say which updates fix a vulnerability.
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONSTRAINTS = REPO_ROOT / "constraints.txt"
# Its modification time is when the last check that worked ended. Git ignores .cache/
STAMP = REPO_ROOT / ".cache" / "updates-checked"
WEEK = 7 * 24 * 3600
TIMEOUT = 60  # seconds: a push must not hang on a slow network


def upgrade_command(constraints: str) -> list[str]:
    """The command in the header of constraints.txt, upgrading, its result printed and not written."""
    match = re.search(r"^# Regenerate: (uv pip compile .+) -o constraints\.txt", constraints, flags=re.MULTILINE)
    if match is None:
        raise ValueError("constraints.txt no longer gives the command that regenerates it")
    return [*shlex.split(match.group(1)), "--upgrade", "--quiet"]


def pins(text: str) -> dict[str, set[str]]:
    """Each package's pinned versions: several when they differ by system."""
    found: dict[str, set[str]] = {}
    for name, version in re.findall(r"^([A-Za-z0-9][\w.-]*)==([^\s;\\]+)", text, flags=re.MULTILINE):
        found.setdefault(name, set()).add(version)
    return found


def differences(old: dict[str, set[str]], new: dict[str, set[str]]) -> list[str]:
    """One line for each package whose versions change, or that is added or removed."""

    def shown(versions: set[str] | None) -> str:
        return ", ".join(sorted(versions)) if versions else "none"

    return [
        f"{name}: {shown(old.get(name))} -> {shown(new.get(name))}"
        for name in sorted(old.keys() | new.keys())
        if old.get(name) != new.get(name)
    ]


def checked_this_week() -> bool:
    """Whether a check worked in the last week. A time in the future (a clock put back) does not count."""
    try:
        return 0 <= time.time() - STAMP.stat().st_mtime < WEEK
    except FileNotFoundError:
        return False


def available_updates() -> list[str]:
    """Ask uv for the newest versions the requirements allow, and compare them with the pinned ones."""
    constraints = CONSTRAINTS.read_text(encoding="utf-8")
    result = subprocess.run(
        upgrade_command(constraints),
        cwd=REPO_ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=TIMEOUT,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"uv ended with code {result.returncode}")
    newest = pins(result.stdout)
    if not newest:
        raise RuntimeError("uv listed no package")
    return differences(pins(constraints), newest)


def main(arguments: list[str] | None = None) -> int:
    """Print the updates; 1 when they could not be checked, but always 0 with --weekly."""
    parser = argparse.ArgumentParser(description="List the newer versions of the pinned dependencies.")
    parser.add_argument("--weekly", action="store_true", help="skip if checked in the last week; never fail")
    weekly: bool = parser.parse_args(arguments).weekly
    if weekly and checked_this_week():
        return 0
    try:
        updates = available_updates()
        STAMP.parent.mkdir(exist_ok=True)
        STAMP.touch()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"Dependency updates could not be checked: {error}")
        return 0 if weekly else 1
    if updates:
        print("Dependency updates available:")
        for update in updates:
            print(f"  {update}")
        print("To apply them, see Updating dependencies in CONTRIBUTING.md.")
    else:
        print("The pinned dependencies are up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
