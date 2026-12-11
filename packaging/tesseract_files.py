"""The Tesseract of the computer that builds a package, to bundle with the program.

Used by the build script (build.py):

- Windows: the folder given, else the one holding the ``tesseract.exe`` on the PATH, else
  C:\\Program Files\\Tesseract-OCR (UB Mannheim installer).
  Its files are copied into the package once PyInstaller is done: PyInstaller would also put its
  DLLs next to Python's, over those of the same name. That of OpenSSL breaks every download.
- Linux: the ``tesseract`` given, else the one on the PATH; PyInstaller collects the libraries it
  links to.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR")


def find_tesseract(given: Path | None, languages: Iterable[str]) -> tuple[Path, Path]:
    """(tesseract executable, tessdata folder). Ends the build when a language's data is missing."""
    if sys.platform == "win32":
        on_path = shutil.which("tesseract")
        folder = given or (Path(on_path).parent if on_path else WINDOWS_DEFAULT)
        exe = folder / "tesseract.exe"
        tessdata = folder / "tessdata"
    else:
        found = str(given) if given else shutil.which("tesseract")
        if not found:
            sys.exit("tesseract not found on the PATH")
        exe = Path(found)
        # The first line of --list-langs names the tessdata folder: List of ... in "/usr/share/.../tessdata/" (2):
        listing = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, check=True).stdout
        match = re.search(r'"(.+?)"', listing)
        if match is None:
            sys.exit(f"no tessdata folder in what {exe} --list-langs says")
        tessdata = Path(match.group(1))
    if not exe.is_file():
        sys.exit(f"tesseract not found: {exe}")
    missing = [language for language in languages if not (tessdata / f"{language}.traineddata").is_file()]
    if missing:
        sys.exit(f"language data missing from {tessdata}: {', '.join(missing)}")
    return exe, tessdata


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
