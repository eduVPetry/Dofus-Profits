"""The licences of the code by others inside Qt (packaging/qt_licences.py): each part's, taken from Qt's
source code, or an error naming what has none."""

from __future__ import annotations

import importlib
import io
import json
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest

from app.models.path_utils import REPOSITORY_ROOT

_TOP = "qtbase-everywhere-src-6.12.1"


@pytest.fixture
def qt(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "packaging"))
    for name in ("bundle_licences", "qt_licences"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("qt_licences")


def _part(name: str, **fields: Any) -> dict[str, Any]:
    return {"Id": name, "Name": name.upper(), "QtUsage": "Used in Qt.", "LicenseId": "MIT", "License": "MIT", **fields}


def _sources(tmp_path: Path, files: dict[str, str]) -> Path:
    """The folder of the sources file, with an archive of Qt's that holds these files."""
    folder = tmp_path / "sources" / "qt6"
    folder.mkdir(parents=True)
    with tarfile.open(folder / f"{_TOP}.tar.xz", "w:xz") as archive:
        for name, text in files.items():
            member = tarfile.TarInfo(f"{_TOP}/{name}")
            member.size = len(text.encode())
            archive.addfile(member, io.BytesIO(text.encode()))
    return tmp_path / "sources"


def test_each_part_gets_its_licence_and_its_notice(qt: Any, tmp_path: Path) -> None:
    # One names its file, which is elsewhere and before it in the archive; the other, only the licences
    parts = [
        _part("zlib", Version="1.3", LicenseFile="../zlib/LICENSE", Copyright=["(C) Mark", "(C) Jean-loup"]),
        _part("emoji", LicenseId="(Apache-2.0 OR MIT)"),
    ]
    files = {
        "src/zlib/LICENSE": "zlib text",
        "src/png/qt_attribution.json": json.dumps(parts),
        "LICENSES/Apache-2.0.txt": "apache text",
        "LICENSES/MIT.txt": "mit text",
    }
    qt.put_qt_licences(tmp_path / "package", _sources(tmp_path, files))
    folder = tmp_path / "package" / "licenses" / "bundled" / "qt"
    texts = {str(file.relative_to(folder).as_posix()): file.read_text() for file in folder.rglob("*/*/*")}
    assert texts == {
        "qtbase/zlib/LICENSE": "zlib text",
        "qtbase/emoji/Apache-2.0.txt": "apache text",
        "qtbase/emoji/MIT.txt": "mit text",
    }
    notices = (folder / "NOTICES.txt").read_text(encoding="utf-8")
    assert "ZLIB 1.3\n" in notices
    assert "    (C) Mark\n    (C) Jean-loup\n" in notices


def test_what_only_builds_or_tests_qt_is_left_out(qt: Any, tmp_path: Path) -> None:
    files = {
        "src/a/qt_attribution.json": json.dumps(_part("a")),
        "src/b/qt_attribution.json": json.dumps([_part("b", QtParts=["tools"])]),
        "tests/c/qt_attribution.json": json.dumps(_part("c")),
        "LICENSES/MIT.txt": "mit text",
    }
    qt.put_qt_licences(tmp_path / "package", _sources(tmp_path, files))
    folder = tmp_path / "package" / "licenses" / "bundled" / "qt" / "qtbase"
    assert [part.name for part in folder.iterdir()] == ["a"]


def test_qts_files_may_have_line_breaks_inside_texts(qt: Any) -> None:
    parts = qt.bundled_parts(b'{"Id": "x", "Copyright": "one\n\ttwo"}')
    assert parts == [{"Id": "x", "Copyright": "one\n\ttwo"}]


@pytest.mark.parametrize("fields", [{"LicenseFile": "GONE"}, {"LicenseId": "Gone-1.0"}, {"LicenseId": ""}])
def test_a_part_without_its_licence_stops_the_build(qt: Any, tmp_path: Path, fields: dict[str, str]) -> None:
    files = {"src/qt_attribution.json": json.dumps(_part("thing", **fields))}
    with pytest.raises(qt.MissingLicence, match="thing"):
        qt.put_qt_licences(tmp_path / "package", _sources(tmp_path, files))


def test_finding_no_parts_stops_the_build(qt: Any, tmp_path: Path) -> None:
    with pytest.raises(qt.MissingLicence, match="no notice"):
        qt.put_qt_licences(tmp_path / "package", _sources(tmp_path, {"README": ""}))


def test_the_build_puts_them_and_leaves_setuptools_out() -> None:
    build = (REPOSITORY_ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
    assert "put_qt_licences(" in build
    excluded = build.partition("EXCLUDED_MODULES = ")[2].partition("\n")[0]
    assert '"setuptools"' in excluded
    assert '"packaging"' not in excluded  # pytesseract imports it: the program would not start
