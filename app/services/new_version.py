"""Whether a newer version of the program was published on GitHub.

The package knows its own version from the file the build puts in it (``packaging/build.py``): the tag
of the release. The source code has no such file, so nothing is asked there: Git brings its updates.

Only the number of the latest release is read, with one request that sends nothing about the player.
The address the player is sent to is the program's own, never one from the answer. Nothing is downloaded
or installed: the player replaces the folder. A failure is logged and never interrupts the application.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import requests

from ..models.path_utils import REPOSITORY_ROOT
from .https import HttpsSession

log = logging.getLogger(__name__)

VERSION_FILE = REPOSITORY_ROOT / "app" / "version.txt"  # only in a package
LATEST_RELEASE = "https://api.github.com/repos/eduVPetry/Dofus-Profits/releases/latest"  # no draft or pre-release
DOWNLOAD_PAGE = "https://github.com/eduVPetry/Dofus-Profits/releases/latest"
TIMEOUT_SECONDS = 15
_TAG = re.compile(r"v([0-9]{1,6}(?:\.[0-9]{1,6}){0,3})")


def version_of(tag: object) -> str | None:
    """The version a release's tag names (``1.0.1`` for ``v1.0.1``), or None when it names none."""
    named = _TAG.fullmatch(tag) if isinstance(tag, str) else None
    return named[1] if named else None


def package_version(file: Path = VERSION_FILE) -> str | None:
    """This package's version; None when run from the source code, or built from no release."""
    try:
        return version_of(file.read_text(encoding="utf-8").strip())
    except OSError, UnicodeDecodeError:
        return None


def is_newer(version: str, than: str) -> bool:
    """Whether ``version`` comes after ``than``, number by number: 1.10.0 comes after 1.9.0."""
    return _numbers(version) > _numbers(than)


def _numbers(version: str) -> tuple[int, ...]:
    """The version's numbers, to compare."""
    return tuple(int(number) for number in version.split("."))


def newer_version(current: str) -> str | None:
    """The latest version published, when it is newer than ``current``; None when it is not, or when
    GitHub could not be asked."""
    try:
        with HttpsSession() as session:
            headers = {"Accept": "application/vnd.github+json"}
            response = session.get(LATEST_RELEASE, headers=headers, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            release = response.json()
    except requests.RequestException as error:  # an answer that is not JSON too
        log.info("could not ask for the latest version: %s", error.__class__.__name__)
        return None
    latest = version_of(release.get("tag_name")) if isinstance(release, dict) else None
    return latest if latest is not None and is_newer(latest, current) else None
