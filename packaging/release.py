"""Put a package in a draft release on GitHub, together with the source code that goes with it.

Run it after the build, with the release's tag, on the system the build is for: each system adds its
own two files to the same draft. It needs GitHub's ``gh``, and the tag already pushed.

The licences of the libraries under the GPL or LGPL ask for their source code to be where the package
is (bundle_sources.py), so a package without its sources file is refused, and the sources go up first.
So is one that was not built from the tag's commit: its SOURCES.txt names the one it was (built_commit.py).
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


def put_in_release(tag: str, package: Path) -> None:
    """Put the package and its sources in the draft release of ``tag``, made if there is none."""
    sources = sources_file(package)
    check_commit(tag, package)
    view = ["gh", "release", "view", tag, "--json", "isDraft", "--jq", ".isDraft"]
    found = subprocess.run(view, capture_output=True, text=True)
    if found.returncode == 0 and found.stdout.strip() != "true":
        raise CannotRelease(f"the release {tag} is already published: make a new one")
    if found.returncode != 0 and "release not found" not in found.stderr:
        raise CannotRelease(f"GitHub could not be asked about the release {tag}: {found.stderr.strip()}")
    archive = archive_package(package, sources)
    if found.returncode != 0:
        subprocess.run(
            ["gh", "release", "create", tag, "--draft", "--verify-tag", "--title", tag, "--notes", ""], check=True
        )
    # The sources first: if the second upload fails, no package is there without them. Only in a draft,
    # so a file of an earlier try can be replaced
    for file in (sources, archive):
        subprocess.run(["gh", "release", "upload", tag, str(file), "--clobber"], check=True)


def main() -> None:
    """Put this system's package in the draft release."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tag", help="the release's tag, already pushed")
    dist = HERE / "out" / ("dist" if sys.platform == "win32" else "dist-linux")
    parser.add_argument(
        "--package", type=Path, default=dist / NAME, help=f"the package's folder (default: {dist / NAME})"
    )
    args = parser.parse_args()
    try:
        put_in_release(args.tag, args.package.resolve())
    except (CannotRelease, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
    print(f"\nDone: the draft of {args.tag} has the package and its sources. Publish it on GitHub, whole.")


if __name__ == "__main__":
    main()
