"""Build the package given to players, with PyInstaller.

Run it with an environment of its own (packaging/README.md), on the system the build is for:
PyInstaller does not cross-compile. Tesseract is copied from this computer into the package
(tesseract_files.py), with the model of every game language, downloaded from its repository.

The result is a folder, out/dist/DofusProfits, to give out whole. The licences of all it holds are
put in it (bundle_licences.py, qt_licences.py), and next to it goes a file with the source code of the libraries
under the GPL or LGPL, to publish in the same release (bundle_sources.py). Without those, there is no
result.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from built_commit import built_commit, built_tag  # noqa: E402
from bundle_licences import MissingLicence, bundled_sources, put_licences  # noqa: E402
from bundle_sources import MissingSource, put_sources  # noqa: E402
from qt_licences import put_qt_licences  # noqa: E402
from tesseract_files import (  # noqa: E402
    copy_tesseract,
    download_models,
    find_own_libraries,
    find_tesseract,
    pyinstaller_arguments,
    taken_from_tesseract,
)

from app.models.path_utils import PROGRAM_ICON  # noqa: E402
from app.services.auto import OCR_LANGUAGES  # noqa: E402

NAME = "DofusProfits"
# Read by the program from where they are in the project: its modules are bundled by PyInstaller
DATA_FILES = (
    "app/icons/*.png",
    "app/icons/*.svg",
    "app/fonts/*.ttf",
    "app/locale/*/LC_MESSAGES/*.mo",
    "config/config.yaml",
)

# pynput picks these when it runs, so PyInstaller cannot see them; its hook finds them only where
# there is a screen, which a container has not. Without them, no mouse, keyboard or F8
_PYNPUT_SYSTEM = "win32" if sys.platform == "win32" else "xorg"
HIDDEN_IMPORTS = (f"pynput.keyboard._{_PYNPUT_SYSTEM}", f"pynput.mouse._{_PYNPUT_SYSTEM}")

# - mouseinfo: under the GPL, and not needed: pyautogui imports it only to offer ``mouseInfo()``, and
#   does without it
# - setuptools, with its _distutils_hack: not used by the program, and it brings other packages inside
# The packaging package, also for building, has to stay: pytesseract imports it
EXCLUDED_MODULES = ("mouseinfo", "setuptools", "_distutils_hack")


def main() -> None:
    """Build the package for this system, with the Tesseract found here."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tesseract", type=Path, help="Tesseract's folder (Windows) or executable (Linux)")
    parser.add_argument("--out", type=Path, default=HERE / "out", help="output folder (default: packaging/out)")
    parser.add_argument(
        "--test-only",
        action="store_true",
        help="keep the result even if a licence is missing, without the sources or Qt's notices (only to test: not to be given out)",
    )
    parser.add_argument("--commit", help="the commit built from (default: the one checked out, if nothing was changed)")
    parser.add_argument("--tag", help="the release's tag (default: the one on the commit checked out, if any)")
    args = parser.parse_args()
    commit = built_commit() if args.commit is None else args.commit
    tag = built_tag() if args.tag is None else args.tag
    out = args.out.resolve()

    languages = sorted(OCR_LANGUAGES.values())
    exe = find_tesseract(args.tesseract)
    # In the project's folder: their licence is Tesseract's, which bundle_licences.py puts with tesseract
    tessdata = download_models(languages, HERE / "out" / "tessdata")
    # The program's version, to look for a newer one (app/services/new_version.py); empty without a tag
    version = HERE / "out" / "version.txt"
    version.write_text(f"{tag}\n", encoding="utf-8")
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        # A folder, not a single file: the LGPL asks that players can replace Qt's libraries
        "--onedir",
        "--name", NAME,
        # The .exe's icon: PyInstaller makes an .ico of it, with Pillow (Linux has no such icon, and ignores it)
        "--icon", str(PROGRAM_ICON),
        "--distpath", str(out / "dist"),
        "--workpath", str(out / "build"),
        "--specpath", str(out / "build"),
        "--runtime-hook", str(HERE / "use_bundled_tesseract.py"),
        "--add-data", f"{version}{os.pathsep}app",
        *pyinstaller_arguments(exe, tessdata, languages),
    ]  # fmt: skip
    for pattern in DATA_FILES:
        for file in sorted(ROOT.glob(pattern)):
            command += ["--add-data", f"{file}{os.pathsep}{file.parent.relative_to(ROOT).as_posix()}"]
    for module in HIDDEN_IMPORTS:
        command += ["--hidden-import", module]
    for module in EXCLUDED_MODULES:
        command += ["--exclude-module", module]
    command.append(str(ROOT / "window.py"))

    print("Tesseract:", exe, "| languages from", tessdata)
    subprocess.run(command, check=True)
    package = out / "dist" / NAME
    work = out / "build" / NAME
    if misplaced := taken_from_tesseract(bundled_sources(work), exe):
        shutil.rmtree(package)  # it may not even start
        sys.exit("PyInstaller bundled files of Tesseract:\n" + "\n".join(f"  {file}" for file in misplaced))
    copied = copy_tesseract(package, exe, tessdata, languages)
    find_own_libraries(package)
    try:
        put_licences(package, work, exe, copied)
        if not args.test_only:
            print("Sources:", put_sources(package, work, copied, commit))
            put_qt_licences(package, out / "build" / "sources")  # from the sources of Qt just gathered
    except (MissingLicence, MissingSource) as error:
        if not args.test_only:
            shutil.rmtree(package)  # so that it is not given out without its licences or sources
            sys.exit(str(error))
        print(f"\nDO NOT GIVE OUT: {error}")
    if not commit:
        print("\nDO NOT GIVE OUT: not built from a commit (release.py refuses it). Commit the changes, and build again")
    print("\nDone:", package)


if __name__ == "__main__":
    main()
