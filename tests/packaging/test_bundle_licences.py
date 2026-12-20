"""The licences put in a package (packaging/bundle_licences.py): the project's own and those of all it
bundles, or an error naming what has none."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.models.path_utils import REPOSITORY_ROOT

_SCRIPT = REPOSITORY_ROOT / "packaging" / "bundle_licences.py"


def _load_module() -> ModuleType:
    """The script, loaded from its file (packaging/ is not a package)."""
    spec = importlib.util.spec_from_file_location("bundle_licences", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def licences(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The module, with the parts that PyInstaller's presence decides replaced: it is not installed here."""
    module = _load_module()
    installed = importlib.metadata.distribution

    def distribution(name: str) -> importlib.metadata.Distribution:
        return installed("pytest" if name == "pyinstaller" else name)

    monkeypatch.setattr(module.importlib.metadata, "distribution", distribution)
    monkeypatch.setattr(module, "_python", lambda: _component(module, "python"))
    return module


def _component(module: Any, name: str) -> Any:
    component = module.Component(name, "1.0")
    component.add(REPOSITORY_ROOT / "LICENSE")
    return component


def _work_folder(tmp_path: Path, sources: list[Path]) -> Path:
    """A PyInstaller work folder that says these files were bundled."""
    work = tmp_path / "work"
    work.mkdir()
    entries = [(f"file{number}", str(source), "BINARY") for number, source in enumerate(sources)]
    (work / "COLLECT-00.toc").write_text(repr((entries,)), encoding="utf-8")
    (work / "PKG-00.toc").write_text(repr(("x.pkg", {"BINARY": True}, [])), encoding="utf-8")
    (work / "PYZ-00.toc").write_text(repr(("x.pyz", [("ns", "-", "PYMODULE")])), encoding="utf-8")
    return work


def _file_of(package: str) -> Path:
    files = importlib.metadata.distribution(package).files or []
    return Path(str(next(f for f in files if f.suffix == ".py").locate()))


def test_the_package_gets_the_projects_licences_and_those_of_its_packages(licences: Any, tmp_path: Path) -> None:
    package = tmp_path / "package"
    package.mkdir()
    work = _work_folder(tmp_path, [_file_of("pillow"), _file_of("pyside6-essentials"), _SCRIPT])
    licences.put_licences(package, work, tmp_path / "tesseract")
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "licenses/LGPL-3.0.txt", "licenses/Apache-2.0.txt"):
        assert (package / name).read_bytes() == (REPOSITORY_ROOT / name).read_bytes()
    bundled = package / "licenses" / "bundled"
    assert (bundled / "pillow" / "LICENSE").is_file()
    # Its wheel has no licence file: the project's copies of the LGPL and of the GPL it adds to
    assert {file.name for file in (bundled / "pyside6-essentials").iterdir()} == {"LGPL-3.0.txt", "LICENSE"}
    index = (bundled / "INDEX.txt").read_text(encoding="utf-8")
    assert f"pillow {importlib.metadata.version('pillow')}\n" in index


def test_a_file_that_belongs_to_nothing_known_is_named(licences: Any, tmp_path: Path) -> None:
    package = tmp_path / "package"
    package.mkdir()
    stray = tmp_path / "stray.bin"
    work = _work_folder(tmp_path, [stray])
    with pytest.raises(licences.MissingLicence, match=re.escape("stray.bin")):
        licences.put_licences(package, work, tmp_path / "elsewhere" / "tesseract")


def test_the_icu_inside_pyside6_has_its_text(licences: Any) -> None:
    folder = Path("/opt/venv/lib/python3.15/site-packages/PySide6/Qt/lib")
    component = licences.qt_icu(folder / "libicuuc.so.73")
    assert (component.name, component.version) == ("qt-icu", "73")
    assert component.texts
    assert licences.qt_icu(folder / "libQt6Core.so.6") is None
    assert licences.qt_icu(Path("/usr/lib/libicuuc.so.72")) is None  # Debian's, with Debian's copyright file


def test_a_new_icu_inside_pyside6_has_no_text(licences: Any) -> None:
    assert not licences.qt_icu(Path("/site-packages/PySide6/Qt/lib/libicuuc.so.999")).texts  # stops the build


def test_a_package_without_a_licence_is_named(licences: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(licences, "_PACKAGES_WITHOUT_FILE", {})
    package = tmp_path / "package"
    package.mkdir()
    work = _work_folder(tmp_path, [_file_of("pyside6-essentials")])
    with pytest.raises(licences.MissingLicence, match="pyside6-essentials"):
        licences.put_licences(package, work, tmp_path / "tesseract")


def test_every_package_the_program_uses_has_a_licence(licences: Any) -> None:
    requirements = (REPOSITORY_ROOT / "requirements.txt").read_text(encoding="utf-8")
    names = re.findall(r"^[A-Za-z][\w.-]*", requirements, flags=re.MULTILINE)
    # What those packages bring along
    names += ["certifi", "charset-normalizer", "idna", "pymsgbox", "pyscreeze", "pytweening", "shiboken6"]
    without = []
    for name in names:
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue  # for the other system
        if not licences._python_package(distribution).texts:
            without.append(name)
    assert without == []


def test_windows_tesseract_and_its_dlls(licences: Any, tmp_path: Path) -> None:
    dlls = [
        "tesseract.exe",
        "libtesseract-5.dll",
        "por.traineddata",
        "libLerc.dll",
        "libstdc++-6.dll",
        "libicudt75.dll",
    ]
    unknown: list[str] = []
    sources = [(tmp_path / name).resolve() for name in [*dlls, "new.dll"]]
    found = licences._windows_libraries(sources, tmp_path / "tesseract.exe", unknown)
    assert {component.name for component in found} == {"tesseract", "lerc", "gcc-libs", "icu"}
    assert all(component.texts for component in found)
    assert [Path(name).name for name in unknown] == ["new.dll"]


def test_every_windows_library_has_its_texts(licences: Any) -> None:
    for name in set(licences.WINDOWS_LIBRARIES.values()):
        assert licences.windows_library(name).texts, name
    folders = {folder.name for folder in (licences.TEXTS / "tesseract-windows").iterdir()}
    assert folders == set(licences.WINDOWS_LIBRARIES.values())


def test_debians_copyright_files_name_the_full_licences(licences: Any) -> None:
    text = "see `/usr/share/common-licenses/LGPL-2.1'.\nAnd /usr/share/common-licenses/GPL-3."
    assert licences.common_licences(text) == {"LGPL-2.1", "GPL-3"}


def test_the_build_is_a_folder_with_its_licences() -> None:
    # Qt's LGPL: a player must be able to replace its libraries, which a single file does not allow
    build = (REPOSITORY_ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
    assert '"--onedir"' in build
    assert "--onefile" not in build
    assert re.search(r"^ +put_licences\(", build, flags=re.MULTILINE)
