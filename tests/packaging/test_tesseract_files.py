"""Tesseract in the package (packaging/tesseract_files.py): on Windows its DLLs stay in its own folder."""

from __future__ import annotations

import hashlib
import importlib
import sys
from pathlib import Path
from typing import Any

import pytest

from app.models.path_utils import REPOSITORY_ROOT
from app.services.auto import OCR_LANGUAGES


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "packaging"))
    for name in ("bundle_licences", "bundle_sources", "tesseract_files"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("tesseract_files")


@pytest.fixture
def exe(tmp_path: Path) -> Path:
    """Tesseract's installer's folder, with a DLL that has the name of one of Python's."""
    folder = tmp_path / "Tesseract-OCR"
    (folder / "tessdata").mkdir(parents=True)
    for name in ("tesseract.exe", "libcrypto-3-x64.dll", "tessdata/eng.traineddata", "tessdata/osd.traineddata"):
        (folder / name).write_bytes(name.encode())
    return folder / "tesseract.exe"


def test_on_windows_pyinstaller_is_not_told_of_tesseract(
    files: Any, exe: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert files.pyinstaller_arguments(exe, exe.parent / "tessdata", ["eng"]) == []


def test_on_windows_tesseract_is_copied_to_its_own_folder(
    files: Any, exe: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    dll = exe.parent / "libcrypto-3-x64.dll"
    monkeypatch.setattr(files, "needed_dlls", lambda _exe: [dll])
    package = tmp_path / "DofusProfits"
    pythons = package / "_internal" / dll.name
    pythons.parent.mkdir(parents=True)
    pythons.write_bytes(b"Python's")
    copied = files.copy_tesseract(package, exe, exe.parent / "tessdata", ["eng"])
    assert copied == [exe, dll, exe.parent / "tessdata" / "eng.traineddata"]
    assert pythons.read_bytes() == b"Python's"
    folder = pythons.parent / "tesseract"
    inside = {file.relative_to(folder).as_posix() for file in folder.rglob("*") if file.is_file()}
    assert inside == {"tesseract.exe", dll.name, "tessdata/eng.traineddata"}


def test_on_linux_pyinstaller_takes_tesseract(files: Any, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    arguments = files.pyinstaller_arguments(exe, exe.parent / "tessdata", ["eng"])
    assert arguments[::2] == ["--add-binary", "--add-data"]
    assert files.copy_tesseract(exe.parent, exe, exe.parent / "tessdata", ["eng"]) == []
    assert files.taken_from_tesseract([exe], exe) == []


def test_a_dll_of_tesseract_that_pyinstaller_bundled_is_found(
    files: Any, exe: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    dll = exe.resolve().parent / "libcrypto-3-x64.dll"
    assert files.taken_from_tesseract([tmp_path / "Python" / dll.name, dll], exe) == [dll]


def test_every_game_language_has_a_model(files: Any) -> None:
    assert set(OCR_LANGUAGES.values()) <= files.MODEL_HASHES.keys()


def test_a_model_is_downloaded_once_and_again_if_it_is_damaged(
    files: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "por.traineddata").write_bytes(b"model")
    monkeypatch.setattr(files, "MODELS", repository.as_uri())
    monkeypatch.setitem(files.MODEL_HASHES, "por", hashlib.sha256(b"model").hexdigest())
    model = files.download_models(["por"], tmp_path / "tessdata") / "por.traineddata"
    assert model.read_bytes() == b"model"
    model.write_bytes(b"damaged")
    files.download_models(["por"], tmp_path / "tessdata")
    assert model.read_bytes() == b"model"
    (repository / "por.traineddata").unlink()
    files.download_models(["por"], tmp_path / "tessdata")  # nothing to download


def test_on_linux_tesseract_is_told_where_its_libraries_are(
    files: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    commands: list[list[str]] = []
    monkeypatch.setattr(files.subprocess, "run", lambda command, check: commands.append(command))
    files.find_own_libraries(tmp_path)
    exe = tmp_path / "_internal" / "tesseract" / "tesseract"
    assert commands == [["patchelf", "--force-rpath", "--set-rpath", "$ORIGIN/..", str(exe)]]
