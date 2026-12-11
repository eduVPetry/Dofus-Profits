"""Put the licences of the code by others inside Qt in the folder given to players.

Qt's wheels name only Qt's own licence, but its libraries have code by others inside, many of whose
licences ask for their text to go with it. Qt's source code says what that code is: each part has an
entry in a qt_attribution.json file, with its copyright and where its licence is. Called by the build
script after ``put_sources``, which downloads that source code, of the version bundled.

In the package, licenses/bundled/qt/ gets a folder for each part, and NOTICES.txt, with them all. It
covers all of the archives, so it also names parts that only Qt for another system has.
"""

from __future__ import annotations

import json
import posixpath
import re
import tarfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from bundle_licences import MissingLicence

ATTRIBUTION = "qt_attribution.json"

# Not in what is given to players
_NOT_BUNDLED_FOLDERS = {"examples", "tests"}


def put_qt_licences(package: Path, sources: Path) -> None:
    """Put in ``package`` the licences of the code inside Qt, taken from its archives in ``sources``.

    ``sources``: the folder of the sources file, from ``put_sources``. Raises ``MissingLicence`` when
    a part's licence text is not in its archive, or no part was found.
    """
    target = package / "licenses" / "bundled" / "qt"
    notices: list[str] = []
    for archive in sorted([*sources.glob("qt6/*.tar.xz"), *sources.glob("pyside6/*.tar.xz")]):
        notices += _put_archive_licences(archive, target)
    if not notices:
        raise MissingLicence("no notice of the code inside Qt was found in its source code")
    text = (
        "The code by others inside Qt, PySide6 and Shiboken6. The licence of each part is in the folder\n"
        "named with it. Some of these parts are only in Qt for other systems.\n\n"
    )
    (target / "NOTICES.txt").write_text(text + "\n".join(notices), encoding="utf-8", newline="\n")


def _put_archive_licences(archive: Path, target: Path) -> list[str]:
    """Copy the licences of the parts in one of Qt's archives. Returns the notice of each part."""
    # Twice from start to end: going back inside a compressed archive starts it all over
    attributions: dict[str, bytes] = {}
    names: set[str] = set()
    with tarfile.open(archive) as tar:
        for member in tar:
            if not member.isfile():
                continue
            names.add(member.name)
            if posixpath.basename(member.name) == ATTRIBUTION and (file := tar.extractfile(member)):
                attributions[member.name] = file.read()
    notices: list[str] = []
    wanted: dict[str, list[Path]] = {}
    for name, content in sorted(attributions.items()):
        if _NOT_BUNDLED_FOLDERS & set(name.split("/")):
            continue
        for part in bundled_parts(content):
            folder = f"{archive.name.split('-everywhere')[0]}/{re.sub(r'[^\w.-]+', '-', part['Id'])}"
            for text in licence_files(part, name, names):
                wanted.setdefault(text, []).append(target / folder / posixpath.basename(text))
            notices.append(notice(part, folder))
    with tarfile.open(archive) as tar:
        for member in tar:
            if member.name in wanted and (file := tar.extractfile(member)):
                content = file.read()
                for copy in wanted[member.name]:
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(content)
    return notices


def bundled_parts(attribution: bytes) -> list[dict[str, Any]]:
    """The entries of a qt_attribution.json, but those only for building or testing Qt."""
    # Not strict: Qt's files have line breaks and tabs inside texts
    entries = json.loads(attribution.decode("utf-8"), strict=False)
    parts = entries if isinstance(entries, list) else [entries]
    return [part for part in parts if "libs" in part.get("QtParts", ["libs"])]


def licence_files(part: dict[str, Any], attribution: str, names: set[str]) -> list[str]:
    """The files in the archive with a part's licence and copyright.

    ``attribution``: the path of its qt_attribution.json. ``names``: the archive's files. A part that
    names no file has its licences in the archive's LICENSES folder, under their SPDX names.
    """
    given = [*_several(part.get("LicenseFile")), *_several(part.get("LicenseFiles"))]
    folder = posixpath.dirname(attribution)
    if given:
        files = [posixpath.normpath(posixpath.join(folder, file)) for file in given]
    else:
        licences = [word for word in re.findall(r"[\w.+-]+", part.get("LicenseId", "")) if word not in _SPDX_WORDS]
        files = [f"{attribution.split('/')[0]}/LICENSES/{licence}.txt" for licence in licences]
    if not files:
        raise MissingLicence(f"{part['Id']}, in Qt, names no licence ({attribution})")
    files += [posixpath.normpath(posixpath.join(folder, file)) for file in _several(part.get("CopyrightFile"))]
    for file in files:
        if file not in names:
            raise MissingLicence(f"{part['Id']}, in Qt, has no licence text: {file}")
    return files


_SPDX_WORDS = {"AND", "OR", "WITH"}


def notice(part: dict[str, Any], folder: str) -> str:
    """What NOTICES.txt says of a part."""
    lines = [f"{part['Name']} {part.get('Version', '')}".strip()]
    lines.append(f"    {part.get('QtUsage', '')}")
    lines.append(f"    Licence: {part.get('License') or part.get('LicenseId')}, in {folder}/")
    copyrights = [line for text in _several(part.get("Copyright")) for line in text.splitlines()]
    lines += [f"    {line.strip()}" for line in copyrights if line.strip()]
    return "\n".join(lines) + "\n"


def _several(value: str | Iterable[str] | None) -> list[str]:
    """A field of an entry that may hold one text, several or none."""
    return [value] if isinstance(value, str) else list(value or ())
