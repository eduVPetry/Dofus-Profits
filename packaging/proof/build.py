"""Build the packaging proof with PyInstaller (Phase 9).

Run it with the proof's own environment (packaging/proof/requirements.txt), on the system the
build is for: PyInstaller does not cross-compile. Tesseract is copied from this machine into the
build, with only the languages the application uses:

- Windows: the folder given with --tesseract, else the one holding the ``tesseract.exe`` on the
  PATH (as the README sets it up), else C:\\Program Files\\Tesseract-OCR (UB Mannheim installer).
- Linux: the ``tesseract`` on the PATH; PyInstaller collects the libraries it links to.

The result is a folder, out/dist/DofusProfitsProof, to copy as a whole.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "DofusProfitsProof"
LANGUAGES = ("eng", "por")
WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR")


def find_tesseract(given: Path | None) -> tuple[Path, Path]:
    """(tesseract executable, tessdata folder)."""
    if sys.platform == "win32":
        on_path = shutil.which("tesseract")
        folder = given or (Path(on_path).parent if on_path else WINDOWS_DEFAULT)
        exe = folder / "tesseract.exe"
        tessdata = folder / "tessdata"
    else:
        found = str(given) if given else shutil.which("tesseract")
        if not found:
            sys.exit("tesseract não encontrado no PATH")
        exe = Path(found)
        # The first line of --list-langs names the tessdata folder: List of ... in "/usr/share/.../tessdata/" (2):
        listing = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, check=True).stdout
        match = re.search(r'"(.+?)"', listing)
        if match is None:
            sys.exit(f"pasta tessdata não encontrada na saída de {exe} --list-langs")
        tessdata = Path(match.group(1))
    if not exe.is_file():
        sys.exit(f"tesseract não encontrado: {exe}")
    for lang in LANGUAGES:
        if not (tessdata / f"{lang}.traineddata").is_file():
            sys.exit(f"idioma {lang} não encontrado em {tessdata}")
    return exe, tessdata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tesseract", type=Path, help="pasta do Tesseract (Windows) ou executável (Linux)")
    parser.add_argument("--out", type=Path, default=HERE / "out", help="pasta de saída (padrão: packaging/proof/out)")
    args = parser.parse_args()

    exe, tessdata = find_tesseract(args.tesseract)
    sep = os.pathsep
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--name", NAME,
        "--distpath", str(args.out / "dist"),
        "--workpath", str(args.out / "build"),
        "--specpath", str(args.out / "build"),
        "--add-binary", f"{exe}{sep}tesseract",
    ]  # fmt: skip
    if sys.platform == "win32":
        # The installer's DLLs sit next to tesseract.exe, where Windows looks for them
        command += [arg for dll in sorted(exe.parent.glob("*.dll")) for arg in ("--add-binary", f"{dll}{sep}tesseract")]
    for lang in LANGUAGES:
        command += ["--add-data", f"{tessdata / f'{lang}.traineddata'}{sep}tesseract/tessdata"]
    command.append(str(HERE / "proof.py"))

    print("Tesseract:", exe, "| idiomas de", tessdata)
    subprocess.run(command, check=True)
    print("\nPronto:", args.out / "dist" / NAME)


if __name__ == "__main__":
    main()
