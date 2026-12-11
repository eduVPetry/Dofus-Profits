"""Build the packaging proof with PyInstaller.

Run it with the proof's own environment (packaging/proof/requirements.txt), on the system the
build is for: PyInstaller does not cross-compile. Tesseract is copied from this machine into the
build, with only the languages the application uses:

- Windows: the folder given with --tesseract, else the one holding the ``tesseract.exe`` on the
  PATH (as the README sets it up), else C:\\Program Files\\Tesseract-OCR (UB Mannheim installer).
- Linux: the ``tesseract`` on the PATH; PyInstaller collects the libraries it links to.

The result is a folder, out/dist/DofusProfitsProof, to copy as a whole. The licences of all it holds
are put in it (packaging/bundle_licences.py).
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
sys.path.insert(0, str(HERE.parent))  # packaging/ is not a package

from bundle_licences import MissingLicence, put_licences  # noqa: E402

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
    """Build the proof for this system, with the Tesseract found here."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tesseract", type=Path, help="pasta do Tesseract (Windows) ou executável (Linux)")
    parser.add_argument("--out", type=Path, default=HERE / "out", help="pasta de saída (padrão: packaging/proof/out)")
    parser.add_argument(
        "--test-only",
        action="store_true",
        help="manter o resultado mesmo que falte alguma licença (só para testar: não pode ser distribuído)",
    )
    args = parser.parse_args()

    exe, tessdata = find_tesseract(args.tesseract)
    sep = os.pathsep
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        # A folder, not a single file: the LGPL asks that players can replace Qt's libraries
        "--onedir",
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
    try:
        put_licences(args.out / "dist" / NAME, args.out / "build" / NAME, exe)
    except MissingLicence as error:
        if not args.test_only:
            # Removed, so that it is not handed out without its licences
            shutil.rmtree(args.out / "dist" / NAME)
            sys.exit(str(error))
        print(f"\nNÃO DISTRIBUIR: {error}")
    print("\nPronto:", args.out / "dist" / NAME)


if __name__ == "__main__":
    main()
