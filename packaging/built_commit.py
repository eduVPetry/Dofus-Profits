"""Which commit the package is built from, and its release's tag, to write in it (bundle_sources.py, build.py).

release.py compares it with the release's tag. Run as a script, it prints the commit, or with
``--tag`` the tag: build.sh hands them to the container, which has no copy of the repository.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# All that the package depends on: a change elsewhere, as in docs/, makes no other package
BUILD_FILES = (
    "app", "config", "licenses", "packaging", "window.py", "LICENSE", "THIRD_PARTY_NOTICES.md",
    "requirements.txt", "constraints.txt", "overrides.txt",
)  # fmt: skip


def built_commit(root: Path = ROOT) -> str:
    """The commit checked out in ``root``, or "" if the files to build from are not those of a commit."""
    changes = _git(root, "status", "--porcelain", "--untracked-files=all", "--", *BUILD_FILES)
    if changes is None or changes:
        return ""
    return _git(root, "rev-parse", "HEAD") or ""


def built_tag(root: Path = ROOT) -> str:
    """The release's tag (``v1.0.1``) on the commit that ``built_commit`` gives, the highest if there
    are several, or "" if there is none."""
    tags = (_git(root, "tag", "--points-at", "HEAD") or "").split() if built_commit(root) else []
    versions = [tag for tag in tags if re.fullmatch(r"v[0-9]+(\.[0-9]+)*", tag)]
    return max(versions, key=lambda tag: [int(number) for number in tag[1:].split(".")], default="")


def _git(root: Path, *arguments: str) -> str | None:
    """What git answers, or ``None`` if it cannot."""
    try:
        done = subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


if __name__ == "__main__":
    print(built_tag() if "--tag" in sys.argv[1:] else built_commit())
