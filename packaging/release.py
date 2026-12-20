"""Make a package's files for a release on GitHub, and put those of every system in its draft.

Run by .github/workflows/release.yml, in two steps:

- ``archive``, after the build on each system: makes one file of the package's folder;
- ``upload``, once the files of every system are signed: puts them in the draft, with their provenance
  (the signed statement of which commit and workflow run they were built by).

The licences of the libraries under the GPL or LGPL ask for their source code to be where the package
is (bundle_sources.py), so a package without its sources file is refused, and the sources go up first.
So is one that was not built from the tag's commit: its SOURCES.txt names the one it was (built_commit.py).
And so is one that does not know the tag as its version: it could not tell the player of a newer one.
The draft is published by hand, and a release already published is not changed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "DofusProfits"
PROVENANCE = "provenance.sigstore.json"
VERSION_FILE = "_internal/app/version.txt"  # where build.py puts it, in PyInstaller's folder
# All that a release holds, in the order it goes up: if an upload fails, no package is there without its
# sources, and a draft without the provenance is not complete
RELEASE_FILES = (
    f"{NAME}-linux-sources.tar",
    f"{NAME}-windows-sources.tar",
    f"{NAME}-linux.tar.xz",
    f"{NAME}-windows.zip",
    PROVENANCE,
)


class CannotRelease(Exception):
    """The package cannot be put in a release."""


def sources_file(package: Path) -> Path:
    """The file with the source code for ``package``: the one that its SOURCES.txt names."""
    try:
        notice = (package / "SOURCES.txt").read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise CannotRelease(f"{package} has no SOURCES.txt: build it first, without --test-only") from error
    named = re.search(r"^ +(\S+-sources\.tar)$", notice, re.MULTILINE)
    if named is None:
        raise CannotRelease(f"{package / 'SOURCES.txt'} does not name the sources file")
    sources = package.parent / named[1]
    if not sources.is_file():
        raise CannotRelease(f"{sources} is missing, and the package cannot be given out without it: build again")
    return sources


def check_commit(tag: str, package: Path) -> None:
    """Refuse a package that was not built from the commit of ``tag``, as it is on GitHub."""
    notice = (package / "SOURCES.txt").read_text(encoding="utf-8")
    built = re.search(r"^ +([0-9a-f]{40})$", notice, re.MULTILINE)
    if built is None:
        raise CannotRelease(f"{package / 'SOURCES.txt'} names no commit: build it again, from the tag {tag}")
    command = ["gh", "api", f"repos/{{owner}}/{{repo}}/commits/refs/tags/{tag}", "--jq", ".sha"]
    found = subprocess.run(command, capture_output=True, text=True)
    if found.returncode != 0:
        raise CannotRelease(f"GitHub does not give the commit of the tag {tag}: {found.stderr.strip()}")
    tagged = found.stdout.strip()
    if built[1] != tagged:
        raise CannotRelease(f"{package} was built from {built[1]}, and {tag} is {tagged}: build it again, from the tag")


def check_version(tag: str, package: Path) -> None:
    """Refuse a package whose own version (build.py) is not ``tag``."""
    try:
        version = (package / VERSION_FILE).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        version = ""
    if version != tag:
        raise CannotRelease(f"{package} has the version {version or '(none)'}, not {tag}: build it again, from the tag")


def archive_package(package: Path, sources: Path) -> Path:
    """Make one file of the package's folder, next to it. Returns the file."""
    stem = sources.name.removesuffix("-sources.tar")
    if stem.endswith("-windows"):
        target = package.parent / f"{stem}.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(package.rglob("*")):
                archive.write(file, file.relative_to(package.parent))
    else:  # a tar keeps the symbolic links, and which files can be run
        target = package.parent / f"{stem}.tar.xz"
        with tarfile.open(target, "w:xz") as tar:
            tar.add(package, arcname=package.name)
    return target


def make_archive(package: Path, tag: str | None) -> Path:
    """Make the package's file. With a ``tag``, refuse a package not built from its commit, or of another version."""
    sources = sources_file(package)
    if tag is not None:
        check_commit(tag, package)
        check_version(tag, package)
    return archive_package(package, sources)


def put_in_release(tag: str, folder: Path) -> None:
    """Put the files in ``folder``, all that a release holds, in the draft release of ``tag``, made if there is none."""
    files = [folder / name for name in RELEASE_FILES]
    if missing := [file.name for file in files if not file.is_file()]:
        raise CannotRelease(f"missing from {folder}: {', '.join(missing)}")
    view = ["gh", "release", "view", tag, "--json", "isDraft", "--jq", ".isDraft"]
    found = subprocess.run(view, capture_output=True, text=True)
    if found.returncode == 0 and found.stdout.strip() != "true":
        raise CannotRelease(f"the release {tag} is already published: make a new one")
    if found.returncode != 0 and "release not found" not in found.stderr:
        raise CannotRelease(f"GitHub could not be asked about the release {tag}: {found.stderr.strip()}")
    if found.returncode != 0:
        subprocess.run(
            ["gh", "release", "create", tag, "--draft", "--verify-tag", "--title", tag, "--notes", ""], check=True
        )
    for file in files:  # only in a draft, so a file of an earlier try can be replaced
        subprocess.run(["gh", "release", "upload", tag, str(file), "--clobber"], check=True)


def main() -> None:
    """Make this system's file, or put those of every system in the draft release."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    archive = steps.add_parser("archive", help="make one file of this system's package")
    archive.add_argument("--tag", help="refuse a package not built from the commit of this tag, already pushed")
    dist = HERE / "out" / ("dist" if sys.platform == "win32" else "dist-linux")
    archive.add_argument(
        "--package", type=Path, default=dist / NAME, help=f"the package's folder (default: {dist / NAME})"
    )
    upload = steps.add_parser("upload", help="put the files of every system in the draft release")
    upload.add_argument("tag", help="the release's tag, already pushed")
    upload.add_argument("folder", type=Path, help=f"the folder with the files: {', '.join(RELEASE_FILES)}")
    args = parser.parse_args()
    try:
        if args.step == "archive":
            print("Done:", make_archive(args.package.resolve(), args.tag))
        else:
            put_in_release(args.tag, args.folder)
            print(f"Done: the draft of {args.tag} is complete. Publish it on GitHub.")
    except (CannotRelease, subprocess.CalledProcessError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
