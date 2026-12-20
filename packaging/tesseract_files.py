"""The Tesseract of the computer that builds a package, to bundle with the program, and its language models.

Used by the build script (build.py):

- Windows: the folder given, else the one holding the ``tesseract.exe`` on the PATH, else
  C:\\Program Files\\Tesseract-OCR (UB Mannheim installer).
  Its files are copied into the package once PyInstaller is done: PyInstaller would also put its
  DLLs next to Python's, over those of the same name. That of OpenSSL breaks every download.
- Linux: the ``tesseract`` given, else the one on the PATH; PyInstaller collects the libraries it
  links to.

The models are not that computer's: they are downloaded from Tesseract's repository.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
from collections.abc import Iterable
from pathlib import Path

from bundle_sources import download

WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR")


# The language models: the larger ones of Tesseract's own repository, not the small "fast" ones that the
# Windows installer and Debian bring. The same for every system, so that they read prices alike
MODELS = "https://raw.githubusercontent.com/tesseract-ocr/tessdata/ced78752cc61322fb554c280d13360b35b8684e4"
MODEL_HASHES = {
    "deu": "896b3b4956503ab9daa10285db330881b2d74b70d889b79262cc534b9ec699a4",
    "eng": "daa0c97d651c19fba3b25e81317cd697e9908c8208090c94c3905381c23fc047",
    "fra": "eac01c1d72540d6090facb7b2f42dd0a2ee8fc57c5be1b20548ae668e2761913",
    "por": "016c6a371bb1e4c48fe521908cf3ba3d751fade0ab846ad5d4086b563f5c528c",
    "spa": "0b0fcbb4665189e01ab8019e591f014dd7260460de072543edd4b2cb4ede7c96",
}


def find_tesseract(given: Path | None) -> Path:
    """The tesseract executable. Ends the build when there is none."""
    if sys.platform == "win32":
        on_path = shutil.which("tesseract")
        folder = given or (Path(on_path).parent if on_path else WINDOWS_DEFAULT)
        exe = folder / "tesseract.exe"
    else:
        found = str(given) if given else shutil.which("tesseract")
        if not found:
            sys.exit("tesseract not found on the PATH")
        exe = Path(found)
    if not exe.is_file():
        sys.exit(f"tesseract not found: {exe}")
    return exe


def download_models(languages: Iterable[str], folder: Path) -> Path:
    """Put the models of these languages in ``folder``, unless an earlier build did. Returns the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    for language in languages:
        file = folder / f"{language}.traineddata"
        expected = MODEL_HASHES[language]
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            download(f"{MODELS}/{file.name}", {expected}, folder)
    return folder


def pyinstaller_arguments(exe: Path, tessdata: Path, languages: Iterable[str]) -> list[str]:
    """What makes PyInstaller put Tesseract in the package's ``tesseract`` folder, with these languages
    only. Nothing on Windows: see ``copy_tesseract``."""
    if sys.platform == "win32":
        return []
    arguments = ["--add-binary", f"{exe}{os.pathsep}tesseract"]
    for language in languages:
        arguments += ["--add-data", f"{tessdata / f'{language}.traineddata'}{os.pathsep}tesseract/tessdata"]
    return arguments


def copy_tesseract(package: Path, exe: Path, tessdata: Path, languages: Iterable[str]) -> list[Path]:
    """Put Tesseract in the package's ``tesseract`` folder, with these languages only, where PyInstaller
    does not (Windows). Returns the files copied, where they were taken from."""
    if sys.platform != "win32":
        return []
    folder = package / "_internal" / "tesseract"
    # The installer's DLLs sit next to tesseract.exe, where Windows looks for them
    copies = {file: folder / file.name for file in (exe, *needed_dlls(exe))}
    for language in languages:
        file = tessdata / f"{language}.traineddata"
        copies[file] = folder / "tessdata" / file.name
    for file, target in copies.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)
    return list(copies)


def taken_from_tesseract(bundled: Iterable[Path], exe: Path) -> list[Path]:
    """The files PyInstaller bundled from Tesseract's folder, where on Windows it must take none: its
    DLLs would be used instead of Python's."""
    if sys.platform != "win32":
        return []
    folder = exe.resolve().parent
    return sorted(file for file in bundled if file.is_relative_to(folder))


def needed_dlls(exe: Path) -> list[Path]:
    """The DLLs next to ``exe`` that it loads, itself or through another. The installer's others are
    for Tesseract's training tools, which the program does not use."""
    import pefile  # on Windows only: PyInstaller brings it there

    beside = {dll.name.lower(): dll for dll in exe.parent.glob("*.dll")}
    needed: set[Path] = set()
    pending = [exe]
    while pending:
        image = pefile.PE(str(pending.pop()))
        for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            for entry in getattr(image, table, []):
                dll = beside.get(entry.dll.decode().lower())
                if dll is not None and dll not in needed:
                    needed.add(dll)
                    pending.append(dll)
        image.close()
    return sorted(needed)
