"""The source code published with a package (packaging/bundle_sources.py): that of every library under the
GPL or LGPL, of the version bundled, or an error."""

from __future__ import annotations

import hashlib
import importlib
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.models.path_utils import REPOSITORY_ROOT


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "packaging"))
    for name in ("bundle_licences", "bundle_sources"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("bundle_sources")


def _copyright(bundled: Path, package: str, text: str) -> None:
    (bundled / package).mkdir(parents=True)
    (bundled / package / "copyright").write_text(text, encoding="utf-8")


def test_the_debian_packages_under_the_gpl_or_lgpl_are_found(sources: Any, tmp_path: Path) -> None:
    _copyright(tmp_path, "libjbig0", "License: GPL-2+")
    _copyright(tmp_path, "libpango-1.0-0", "the GNU Lesser General\n Public License")
    _copyright(tmp_path, "libtiff6", "License: Hylafax")
    assert sources.copyleft_packages(tmp_path) == ["libjbig0", "libpango-1.0-0"]


def test_a_debian_package_that_only_names_the_gpl_is_left_out(sources: Any, tmp_path: Path) -> None:
    text = "Files: *\nLicense: MIT\n\nFiles: debian/*\nLicense: GPL-3"
    _copyright(tmp_path, "libicu72", text)
    _copyright(tmp_path, "libicu99", text)  # not read by hand: its source is gathered
    assert sources.copyleft_packages(tmp_path) == ["libicu99"]


def test_a_windows_dll_of_a_known_version_has_its_source(
    sources: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dll = tmp_path / "libjbig-0.dll"
    dll.write_bytes(b"jbig")
    monkeypatch.setitem(sources.WINDOWS_SOURCES["jbigkit"].dlls, dll.name, hashlib.sha256(b"jbig").hexdigest())
    other = tmp_path / "libtiff-6.dll"  # not under the GPL: any version
    other.write_bytes(b"tiff")
    assert sources.windows_libraries([dll, other]) == ["jbigkit"]


@pytest.mark.parametrize("name", ["libjbig-0.dll", "libpango-1.0-0.dll"])
def test_a_windows_dll_without_its_source_stops_the_build(sources: Any, tmp_path: Path, name: str) -> None:
    dll = tmp_path / name
    dll.write_bytes(b"another version")
    with pytest.raises(sources.MissingSource, match=name):
        sources.windows_libraries([dll])


def test_every_known_source_is_of_a_library_under_the_gpl_or_lgpl(sources: Any) -> None:
    assert set(sources.WINDOWS_SOURCES) <= sources.WINDOWS_COPYLEFT
    for library, source in sources.WINDOWS_SOURCES.items():
        assert {sources.library_of(dll) for dll in source.dlls} == {library}


_SITE = Path("/opt/venv/lib/python3.15/site-packages")


def test_the_python_packages_under_the_lgpl_are_found(sources: Any) -> None:
    files = [_SITE / "pynput" / "__init__.py", _SITE / "Xlib" / "display.py", _SITE / "numpy" / "__init__.py"]
    assert sources.copyleft_python_packages([*files, Path("/usr/lib/libz.so.1")]) == ["pynput", "python-xlib"]


@pytest.mark.parametrize("package", ["pynput", "python-xlib"])
def test_the_python_packages_files_have_pinned_hashes(sources: Any, package: str) -> None:
    constraints = (REPOSITORY_ROOT / "constraints.txt").read_text(encoding="utf-8")
    match = re.search(rf"^{package}==([0-9.]+)", constraints, flags=re.MULTILINE)
    assert match is not None
    assert len(sources.pinned_hashes(constraints, package, match[1])) == 2  # the wheel and the source


def test_only_the_hashes_of_that_package_and_version_are_taken(sources: Any) -> None:
    ours, other = "a" * 64, "b" * 64
    constraints = (
        f"six==1.0 \\\n    --hash=sha256:{other}\n"
        f"pynput==1.8.2 ; sys_platform == 'linux' \\\n    --hash=sha256:{ours}\n"
        f"pyrect==1.8.2 \\\n    --hash=sha256:{other}\n"
    )
    assert sources.pinned_hashes(constraints, "pynput", "1.8.2") == {ours}
    assert sources.pinned_hashes(constraints, "pynput", "1.8") == set()


def test_qts_files_are_traced_to_its_repositories(sources: Any) -> None:
    linux = [
        "Qt/lib/libQt6Core.so.6",
        "Qt/lib/libicudata.so.73",
        "Qt/plugins/imageformats/libqwebp.so",
        "Qt/plugins/wayland-shell-integration/libqt-shell.so",
        "Qt/translations/qtbase_pt_BR.qm",
        "QtCore.abi3.so",
        "libpyside6.abi3.so.6.12",
        "__init__.py",
    ]
    assert sources.qt_repositories(_SITE / "PySide6" / file for file in linux) == [
        "qtbase",
        "qtimageformats",
        "qttranslations",
        "qtwayland",
    ]
    windows = ["Qt6Svg.dll", "plugins/platforms/qwindows.dll", "QtCore.pyd", "msvcp140_1.dll", "vcruntime140.dll"]
    assert sources.qt_repositories(_SITE / "PySide6" / file for file in windows) == ["qtbase", "qtsvg"]
    assert sources.qt_repositories([_SITE / "opencv_python.libs" / "libQt5Core.so"]) == []


def test_a_qt_file_of_an_unknown_repository_stops_the_build(sources: Any) -> None:
    with pytest.raises(sources.MissingSource, match="Qt6Pdf"):
        sources.qt_repositories([_SITE / "PySide6" / "Qt" / "lib" / "libQt6Pdf.so.6"])


def test_qts_sources_are_of_the_version_bundled(sources: Any) -> None:
    assert sources.qt_downloads(["qtbase"], "6.12.1.2") == [
        (
            "pyside6",
            "https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1.2-src/"
            "pyside-setup-everywhere-src-6.12.1.2.tar.xz",
        ),
        (
            "qt6",
            "https://download.qt.io/archive/qt/6.12/6.12.1/submodules/qtbase-everywhere-src-6.12.1.tar.xz",
        ),
    ]


def test_a_download_that_is_not_the_file_expected_stops_the_build(sources: Any, tmp_path: Path) -> None:
    file = tmp_path / "pynput.tar.gz"
    file.write_bytes(b"source")
    target = tmp_path / "target"
    target.mkdir()
    sources.download(file.as_uri(), {hashlib.sha256(b"source").hexdigest()}, target)
    assert (target / file.name).read_bytes() == b"source"
    with pytest.raises(sources.MissingSource, match="not the file expected"):
        sources.download(file.as_uri(), set(), target)


def test_a_folder_with_a_clone_left_by_a_failed_build_is_emptied(sources: Any, tmp_path: Path) -> None:
    folder = tmp_path / "sources"
    sources._empty(folder)  # not there yet
    left = folder / "gcc-libs" / "clone" / "pack.idx"
    left.parent.mkdir(parents=True)
    left.touch()
    left.chmod(0o400)  # as Git's files are, which Windows refuses to delete
    sources._empty(folder)
    assert list(folder.iterdir()) == []


def test_gits_folder_cache_is_off_for_the_checkout(
    sources: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[list[str]] = []

    def run(command: list[str], cwd: Path, check: bool) -> None:
        ran.append(command[1:])
        (cwd / "recipe").mkdir(exist_ok=True)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(sources, "download", lambda *_: None)
    sources.download_windows_source(sources.WindowsSource("1", {}, "url", "sha256", "recipe", "commit"), tmp_path)
    checkout = next(i for i, command in enumerate(ran) if command[0] == "checkout")
    assert ["config", "core.fscache", "false"] in ran[:checkout]


def test_the_notice_says_where_the_sources_are(sources: Any) -> None:
    notice = sources.sources_notice("DofusProfits-linux-sources.tar", ["pango1.0 1.50", "cairo 1.16"], "")
    assert "DofusProfits-linux-sources.tar" in notice
    assert sources.RELEASES in notice
    assert notice.index("- cairo 1.16\n") < notice.index("- pango1.0 1.50\n")


def test_the_notice_names_the_commit(sources: Any) -> None:
    commit = "0123456789" * 4
    assert f"    {commit}\n" in sources.sources_notice("sources.tar", [], commit)
    assert "only to test" in sources.sources_notice("sources.tar", [], "")


def test_the_build_gathers_the_sources() -> None:
    assert "put_sources(" in (REPOSITORY_ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
