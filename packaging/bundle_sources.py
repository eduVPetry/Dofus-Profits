"""Gather the source code to publish with a package: that of the libraries under the GPL or LGPL.

Those licences ask whoever gives out a library to give out its source code too, of the same version
and from the same place. Called by the build script after ``put_licences``, this makes:

- DofusProfits-<system>-sources.tar, next to the package's folder: to attach to the same release;
- SOURCES.txt, in the package: what that file holds, and where it is.

On Linux, the sources are Debian's own of each package bundled. On Windows, the DLLs come from MSYS2,
which soon deletes the sources of its old packages: each library's are its project's, with MSYS2's
recipe and patches. The DLLs these are the source of are known by their hashes.

On both, those of pynput and python-xlib are PyPI's, and those of Qt and PySide6 are Qt's, of the
versions installed. A library whose source cannot be had stops the build.
"""

from __future__ import annotations

import fnmatch
import hashlib
import http.client
import importlib.metadata
import json
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from bundle_licences import ROOT, bundled_sources, library_of

REPOSITORY = "https://github.com/eduVPetry/Dofus-Profits"
RELEASES = f"{REPOSITORY}/releases"
MSYS2_RECIPES = "https://github.com/msys2/MINGW-packages.git"

# A Debian copyright file that names one of these licences
_COPYLEFT = re.compile(r"GPL|General\s+Public\s+Licen[cs]e", re.IGNORECASE)

# The Debian 12 packages whose copyright file names them, but whose library can be given out without
# its source: each read by hand, and to be read again when packaging/linux/Dockerfile changes Debian.
# Any other package that names them has its source gathered, so a new one is never missed
DEBIAN_NOT_COPYLEFT = {
    # The GPL is only for what is not in the library: Debian's packaging, the build, tests or programs
    "libbz2-1.0",
    "libcom-err2",  # lib/et, under the MIT licence, of e2fsprogs
    "libcurl4",
    "libffi8",
    "libgbm1",  # Mesa
    "libharfbuzz0b",
    "libicu72",
    "libldap-2.5-0",
    "liblz4-1",
    "liblzma5",
    "libnghttp2-14",
    "libp11-kit0",
    "libpng16-16",
    "libsasl2-2",
    "libselinux1",
    "libssl3",
    "libxcb-icccm4",
    "libxcb-image0",
    "libxcb-keysyms1",
    "libxcb-render-util0",
    "libxcb-util1",
    # Kerberos: the GPL is only another choice for libev, which is also under the BSD licence
    "libgssapi-krb5-2",
    "libk5crypto3",
    "libkrb5-3",
    "libkrb5support0",
    # The GPL or another licence, at choice, which does not ask for the source
    "libcap2",  # BSD
    "libfreetype6",  # FreeType's
    "libzstd1",  # BSD
}

# The libraries of Tesseract's Windows installer under the GPL or LGPL, as WINDOWS_LIBRARIES names
# them. (xz and zstd are not here: their DLLs are under other licences.)
WINDOWS_COPYLEFT = {
    "cairo",
    "fribidi",
    "gcc-libs",
    "gettext-runtime",
    "glib2",
    "jbigkit",
    "libdatrie",
    "libiconv",
    "libthai",
    "pango",
}

# The Python packages under the LGPL: the folder each is installed in, and its name on PyPI
PYTHON_COPYLEFT = {"pynput": "pynput", "Xlib": "python-xlib"}

QT_DOWNLOADS = "https://download.qt.io"

# Qt's source code is in several archives, one for each of its repositories. Which one each file of the
# PySide6 wheel is from, by its path in it without "Qt/" (which only Linux has) and "lib": the first
# pattern that matches. Empty: not Qt's, and its licence does not ask for the source
QT_REPOSITORIES = {
    "icu*.so*": "",
    "opengl32sw.dll": "",  # Mesa
    "concrt140*.dll": "",  # Microsoft's, as the next ones
    "msvcp140*.dll": "",
    "vc*140*.dll": "",
    "qt6svg.*": "qtsvg",
    "qt6svgwidgets.*": "qtsvg",
    "plugins/iconengines/qsvgicon.*": "qtsvg",
    "plugins/imageformats/qsvg.*": "qtsvg",
    "plugins/imageformats/qicns.*": "qtimageformats",
    "plugins/imageformats/qtga.*": "qtimageformats",
    "plugins/imageformats/qtiff.*": "qtimageformats",
    "plugins/imageformats/qwbmp.*": "qtimageformats",
    "plugins/imageformats/qwebp.*": "qtimageformats",
    "plugins/wayland-decoration-client/adwaita.*": "qtwayland",
    "plugins/wayland-shell-integration/ivi-shell.*": "qtwayland",
    "plugins/wayland-shell-integration/qt-shell.*": "qtwayland",
    "translations/*.qm": "qttranslations",
    "qt6core.*": "qtbase",
    "qt6dbus.*": "qtbase",
    "qt6eglfs*": "qtbase",
    "qt6gui.*": "qtbase",
    "qt6network.*": "qtbase",
    "qt6opengl.*": "qtbase",
    "qt6openglwidgets.*": "qtbase",
    "qt6waylandclient.*": "qtbase",
    "qt6widgets.*": "qtbase",
    "qt6wlshellintegration.*": "qtbase",
    "qt6xcbqpa.*": "qtbase",
    "plugins/egldeviceintegrations/*": "qtbase",
    "plugins/generic/*": "qtbase",
    "plugins/imageformats/qgif.*": "qtbase",
    "plugins/imageformats/qico.*": "qtbase",
    "plugins/imageformats/qjpeg.*": "qtbase",
    "plugins/networkinformation/*": "qtbase",
    "plugins/platforminputcontexts/composeplatforminputcontextplugin.*": "qtbase",
    "plugins/platforminputcontexts/ibusplatforminputcontextplugin.*": "qtbase",
    "plugins/platforms/*": "qtbase",
    "plugins/platformthemes/*": "qtbase",
    "plugins/styles/*": "qtbase",
    "plugins/tls/*": "qtbase",
    "plugins/wayland-decoration-client/bradient.*": "qtbase",
    "plugins/wayland-graphics-integration-client/*": "qtbase",
    "plugins/wayland-shell-integration/fullscreen-shell-v1.*": "qtbase",
    "plugins/wayland-shell-integration/wl-shell-plugin.*": "qtbase",
    "plugins/wayland-shell-integration/xdg-shell.*": "qtbase",
    "plugins/xcbglintegrations/*": "qtbase",
    # The bindings themselves: PySide6's own source, always gathered
    "*.abi3.*": "",
    "*.pyd": "",
    "*.py": "",
    "*.pyi": "",
}


class MissingSource(Exception):
    """A library under the GPL or LGPL whose source code cannot be had."""


@dataclass(frozen=True)
class WindowsSource:
    """The source code of one library of Tesseract's Windows installer."""

    version: str  # MSYS2's
    dlls: dict[str, str]
    """Each DLL made from it, and its SHA-256."""
    url: str
    sha256: str
    recipe: str
    """The folder of MSYS2's recipe and patches, in MSYS2_RECIPES."""
    commit: str


# Of the installer packaging/README.md says to use, tesseract-ocr-w64-setup-5.4.0.20240606.exe
WINDOWS_SOURCES = {
    "gcc-libs": WindowsSource(
        version="14.1.0-3",
        dlls={
            "libgcc_s_seh-1.dll": "b22b954397a52703579d92db64b57812af70f2afcafe2e742a009c1640b9ec1a",
            "libstdc++-6.dll": "0d9c01ab1771df439c75f144b2d855b4ac400243f006d14d9a043493de628f0d",
        },
        url="https://ftp.gnu.org/gnu/gcc/gcc-14.1.0/gcc-14.1.0.tar.xz",
        sha256="e283c654987afe3de9d8080bc0bd79534b5ca0d681a73a11ff2b5d3767426840",
        recipe="mingw-w64-gcc",
        commit="3127522154b79ff94dedc07a5c5a613c98c17a41",
    ),
    "jbigkit": WindowsSource(
        version="2.1-5",
        dlls={"libjbig-0.dll": "275a827ba6839d47cfdbe059db1b1b403a92ff26e2b76a29362915487868bef2"},
        url="https://www.cl.cam.ac.uk/~mgk25/download/jbigkit-2.1.tar.gz",
        sha256="de7106b6bfaf495d6865c7dd7ac6ca1381bd12e0d81405ea81e7f2167263d932",
        recipe="mingw-w64-jbigkit",
        commit="828182ad91f260eba55f388ef5f9d310e888711c",
    ),
    "libiconv": WindowsSource(
        version="1.17-4",
        dlls={"libiconv-2.dll": "967189adfbc889fde89aafc867f7a1f02731f8592cf6fd5a4ace1929213e2e13"},
        url="https://ftp.gnu.org/pub/gnu/libiconv/libiconv-1.17.tar.gz",
        sha256="8f74213b56238c85a50a5329f77e06198771e70dd9a739779f4c02f65d971313",
        recipe="mingw-w64-libiconv",
        commit="093ab192533820af5b5d8a333db35e550ec89829",
    ),
}


def put_sources(package: Path, work: Path, copied: Iterable[Path] = (), commit: str = "") -> Path:
    """Make the sources file next to ``package``, and write SOURCES.txt in it. Returns the file.

    ``package``: the folder given to players, with its licences. ``work``: PyInstaller's work folder.
    ``copied``: the files put in the package without PyInstaller. ``commit``: the one it is built from,
    or "" if it is not of a commit.
    Raises ``MissingSource`` when a library's source cannot be had.
    """
    system = "windows" if sys.platform == "win32" else "linux"
    folder = work.parent / "sources"
    _empty(folder)  # only the previous result of this function
    files = bundled_sources(work, copied)
    if sys.platform == "win32":
        libraries = _windows_sources(files, folder)
    else:
        libraries = _debian_sources(package / "licenses" / "bundled", folder)
    libraries += _python_sources(files, folder) + _qt_sources(files, folder)
    target = package.parent / f"{package.name}-{system}-sources.tar"
    with tarfile.open(target, "w") as archive:  # what it holds is compressed already
        archive.add(folder, arcname=target.stem)
    notice = sources_notice(target.name, libraries, commit)
    (package / "SOURCES.txt").write_text(notice, encoding="utf-8", newline="\n")
    return target


def sources_notice(file: str, libraries: Iterable[str], commit: str) -> str:
    """SOURCES.txt: the commit of the program, and where the source code of the libraries under the GPL or LGPL is.

    release.py reads the file's name and the commit from it.
    """
    if commit:
        built_from = f"Dofus Profits was built from this commit:\n\n    {commit}\n\n    {REPOSITORY}/tree/{commit}\n\n"
    else:
        built_from = "This build of Dofus Profits is only to test: it is not of any commit.\n\n"
    return (
        "Source code\n"
        "===========\n\n"
        + built_from
        + "Some of the libraries in this folder are under the GNU GPL or LGPL, whose licences give\n"
        "you the right to their source code. It is in this file:\n\n"
        f"    {file}\n\n"
        "in the release of Dofus Profits that this folder is from, free of charge:\n\n"
        f"    {RELEASES}\n\n"
        "The libraries whose source code that file holds, with their versions:\n\n"
        + "".join(f"- {library}\n" for library in sorted(libraries, key=str.lower))
        + "\nTheir licences are in licenses/bundled/. For the other software, see THIRD_PARTY_NOTICES.md.\n"
    )


def copyleft_packages(bundled: Path) -> list[str]:
    """The Debian packages in ``licenses/bundled`` under the GPL or LGPL."""
    return [
        file.parent.name
        for file in sorted(bundled.glob("*/copyright"))
        if file.parent.name not in DEBIAN_NOT_COPYLEFT
        and _COPYLEFT.search(file.read_text(encoding="utf-8", errors="replace"))
    ]


def _debian_sources(bundled: Path, folder: Path) -> list[str]:
    """Download the sources of Debian's packages, of the versions installed."""
    if shutil.which("apt-get") is None:
        raise MissingSource("the sources are Debian's: build the package with packaging/linux/build.sh")
    libraries: set[str] = set()
    for package in copyleft_packages(bundled):
        shown = "--showformat=${source:Package} ${source:Version}\n"
        done = subprocess.run(["dpkg-query", "--show", shown, package], capture_output=True, text=True, check=True)
        libraries.add(done.stdout.splitlines()[0])
    for library in sorted(libraries):
        name, version = library.split()
        target = folder / name
        target.mkdir()
        command = ["apt-get", "source", "--quiet", "--download-only", "--only-source", f"{name}={version}"]
        if subprocess.run(command, cwd=target).returncode != 0 or not list(target.glob("*.dsc")):
            raise MissingSource(
                f"Debian does not have the source of {library}. If the container image has old packages, "
                "build it again without its cache (podman build --no-cache)"
            )
    return sorted(libraries)


def windows_libraries(dlls: Iterable[Path]) -> list[str]:
    """The libraries under the GPL or LGPL these DLLs are, each of a version whose source is known."""
    found: set[str] = set()
    for dll in dlls:
        library = library_of(dll.name)
        if library not in WINDOWS_COPYLEFT:
            continue
        source = WINDOWS_SOURCES.get(library)
        if source is None or source.dlls.get(dll.name.lower()) != hashlib.sha256(dll.read_bytes()).hexdigest():
            raise MissingSource(
                f"{dll.name} is not the {library} whose source is known: use the Tesseract installer that "
                "packaging/README.md names, or add its source to WINDOWS_SOURCES (packaging/bundle_sources.py)"
            )
        found.add(library)
    return sorted(found)


def _windows_sources(files: Iterable[Path], folder: Path) -> list[str]:
    """Download the sources of the DLLs bundled."""
    libraries = windows_libraries(file for file in files if file.suffix.lower() == ".dll")
    for library in libraries:
        target = folder / library
        target.mkdir()
        download_windows_source(WINDOWS_SOURCES[library], target)
    return [f"{library} {WINDOWS_SOURCES[library].version}" for library in libraries]


def download_windows_source(source: WindowsSource, target: Path) -> None:
    """Put a library's source code in ``target``, and MSYS2's recipe in a folder there."""
    _download(source.url, {source.sha256}, target)
    try:
        # Only that commit, and of it only the recipe's folder
        clone = target / "clone"
        clone.mkdir()
        for arguments in (
            ["init", "--quiet"],
            ["config", "core.autocrlf", "false"],
            # Git for Windows' cache of folders: the checkout would not see the files it has just downloaded
            ["config", "core.fscache", "false"],
            ["remote", "add", "origin", MSYS2_RECIPES],
            ["fetch", "--quiet", "--depth=1", "--filter=blob:none", "origin", source.commit],
            ["checkout", "--quiet", source.commit, "--", source.recipe],
        ):
            subprocess.run(["git", *arguments], cwd=clone, check=True)
        shutil.copytree(clone / source.recipe, target / "msys2-recipe")
        shutil.rmtree(clone, onexc=_remove_read_only)
    except (OSError, subprocess.CalledProcessError) as error:
        raise MissingSource(f"the source of {source.url} could not be downloaded: {error}") from error


def _empty(folder: Path) -> None:
    """Make a folder, without what it held: a build that stopped leaves a clone there."""
    if folder.exists():
        shutil.rmtree(folder, onexc=_remove_read_only)
    folder.mkdir(parents=True)


def _remove_read_only(remove: object, path: str, _error: BaseException) -> None:
    """Git makes its files read-only, which Windows then refuses to delete."""
    Path(path).chmod(0o700)
    Path(path).unlink()


def installed_path(file: Path) -> tuple[str, ...]:
    """The path of a Python package's file inside site-packages; empty for any other file."""
    parts = file.parts
    return parts[parts.index("site-packages") + 1 :] if "site-packages" in parts else ()


def copyleft_python_packages(files: Iterable[Path]) -> list[str]:
    """The Python packages under the LGPL these files are from, as PyPI names them."""
    folders = {path[0] for file in files if (path := installed_path(file))}
    return sorted(PYTHON_COPYLEFT[folder] for folder in folders & PYTHON_COPYLEFT.keys())


def pinned_hashes(constraints: str, package: str, version: str) -> set[str]:
    """The SHA-256 of the files of a package's version, in the text of constraints.txt."""
    entry = re.search(rf"^{re.escape(package)}=={re.escape(version)}[ \\].*\n(?:[ ]+.*\n?)*", constraints, re.MULTILINE)
    return set(re.findall(r"--hash=sha256:([0-9a-f]{64})", entry[0])) if entry else set()


def _python_sources(files: Iterable[Path], folder: Path) -> list[str]:
    """Download from PyPI the sources of the Python packages bundled, of the versions installed."""
    constraints = (ROOT / "constraints.txt").read_text(encoding="utf-8")
    libraries = []
    for package in copyleft_python_packages(files):
        version = importlib.metadata.version(package)
        release = json.loads(_fetch(f"https://pypi.org/pypi/{package}/{version}/json"))
        urls = [file["url"] for file in release["urls"] if file["packagetype"] == "sdist"]
        if not urls:
            raise MissingSource(f"PyPI does not have the source of {package} {version}")
        target = folder / package
        target.mkdir()
        _download(urls[0], pinned_hashes(constraints, package, version), target)
        libraries.append(f"{package} {version}")
    return libraries


def qt_repositories(files: Iterable[Path]) -> list[str]:
    """Qt's repositories that these files are from, of the PySide6 wheel's."""
    found: set[str] = set()
    for file in files:
        package, *inside = installed_path(file) or ("",)
        if package != "PySide6":
            continue
        if inside[:1] == ["Qt"]:
            inside = inside[2:] if inside[1:2] == ["lib"] else inside[1:]
        *folders, name = inside
        path = "/".join((*folders, name.removeprefix("lib"))).lower()
        repository = next((of for pattern, of in QT_REPOSITORIES.items() if fnmatch.fnmatchcase(path, pattern)), None)
        if repository is None:
            raise MissingSource(
                f"{file}: not known which of Qt's repositories it is from. "
                "Add it to QT_REPOSITORIES (packaging/bundle_sources.py)"
            )
        found.add(repository)
    return sorted(found - {""})


def qt_downloads(repositories: Iterable[str], version: str) -> list[tuple[str, str]]:
    """The folder and address of each archive with the source of PySide6 ``version`` and its Qt."""
    qt = ".".join(version.split(".")[:3])  # a fourth number is of a PySide6 made again for the same Qt
    return [
        (
            "pyside6",
            f"{QT_DOWNLOADS}/official_releases/QtForPython/pyside6/PySide6-{version}-src/"
            f"pyside-setup-everywhere-src-{version}.tar.xz",
        ),
        *(
            (
                "qt6",
                # Where Qt keeps every version, the current one too
                f"{QT_DOWNLOADS}/archive/qt/{qt.rpartition('.')[0]}/{qt}/submodules/"
                f"{repository}-everywhere-src-{qt}.tar.xz",
            )
            for repository in repositories
        ),
    ]


def _qt_sources(files: Iterable[Path], folder: Path) -> list[str]:
    """Download from Qt the sources of Qt, PySide6 and Shiboken6, of the versions installed."""
    version = importlib.metadata.version("pyside6-essentials")
    repositories = qt_repositories(files)
    if not repositories:
        raise MissingSource("no Qt found in what was bundled")
    for name, url in qt_downloads(repositories, version):
        target = folder / name
        target.mkdir(exist_ok=True)
        # The archives are on mirrors, but their hashes on Qt's own server
        _download(url, {_fetch(f"{url}.sha256").split()[0].decode()}, target)
    qt = ".".join(version.split(".")[:3])
    return [f"PySide6 and Shiboken6 {version}", f"Qt {qt} ({', '.join(repositories)})"]


def _fetch(url: str) -> bytes:
    """What is at an address."""
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            return bytes(response.read())
    except (OSError, http.client.HTTPException) as error:
        raise MissingSource(f"{url} could not be downloaded: {error}") from error


def _download(url: str, hashes: set[str], folder: Path) -> None:
    """Put the file at an address in ``folder``. Its SHA-256 must be one of ``hashes``."""
    file = folder / url.rpartition("/")[2]
    try:
        with urllib.request.urlopen(url, timeout=120) as response, file.open("wb") as out:
            shutil.copyfileobj(response, out)
    except (OSError, http.client.HTTPException) as error:
        raise MissingSource(f"{url} could not be downloaded: {error}") from error
    with file.open("rb") as downloaded:
        if hashlib.file_digest(downloaded, "sha256").hexdigest() not in hashes:
            raise MissingSource(f"{url} is not the file expected")
