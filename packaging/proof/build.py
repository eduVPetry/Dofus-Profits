"""Build the packaging proof with PyInstaller.

Run it with the proof's own environment (packaging/proof/requirements.txt), on the system the
build is for: PyInstaller does not cross-compile. Tesseract is copied from this machine into the
build (packaging/tesseract_files.py), with only two of its languages.

The result is a folder, out/dist/DofusProfitsProof, to copy as a whole. The licences of all it holds
are put in it (packaging/bundle_licences.py).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # packaging/ is not a package

from bundle_licences import MissingLicence, put_licences  # noqa: E402
from tesseract_files import find_tesseract, pyinstaller_arguments  # noqa: E402

NAME = "DofusProfitsProof"
LANGUAGES = ("eng", "por")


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

    exe, tessdata = find_tesseract(args.tesseract, LANGUAGES)
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        # A folder, not a single file: the LGPL asks that players can replace Qt's libraries
        "--onedir",
        "--name", NAME,
        "--distpath", str(args.out / "dist"),
        "--workpath", str(args.out / "build"),
        "--specpath", str(args.out / "build"),
        *pyinstaller_arguments(exe, tessdata, LANGUAGES),
    ]  # fmt: skip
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
