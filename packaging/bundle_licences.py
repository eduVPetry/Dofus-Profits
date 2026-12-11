"""Put the licences of everything a PyInstaller build bundles in the folder given to players.

Called by the build script once PyInstaller is done. PyInstaller writes down every file it bundled
and where it took it from (the .toc files of its work folder): each is traced to the Python package,
to Python itself, or to the library it belongs to, and that one's licence files are copied. A file
that cannot be traced, or that has no licence, stops the build, so no package goes out without one.

In the folder given to players, next to the program:

- LICENSE, THIRD_PARTY_NOTICES.md and licenses/: the project's own, as in the repository;
- licenses/bundled/: a folder for each thing bundled, and INDEX.txt, with their versions.

The texts the build computer does not have are in licence_texts/.
"""

from __future__ import annotations

import ast
import fnmatch
import importlib.metadata
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = Path(__file__).resolve().parent / "licence_texts"
PROJECT_FILES = ("LICENSE", "THIRD_PARTY_NOTICES.md", "licenses")
COMMON_LICENCES = Path("/usr/share/common-licenses")  # where Debian's copyright files send the reader

# The types PyInstaller gives to what it bundles. A SYMLINK is left out: what it points to is listed too
_BUNDLED_TYPES = {"BINARY", "DATA", "EXECUTABLE", "EXTENSION", "PYMODULE", "PYSOURCE"}

_LICENCE_NAME = re.compile(r"licen[cs]e|copying", re.IGNORECASE)
_EXTRA_NAME = re.compile(r"notice|authors", re.IGNORECASE)  # copied too, but not a licence on their own

# In the wheels of PySide6 and Shiboken6 for Windows, for those who buy Qt: the program uses it under the LGPL
_NOT_THE_LICENCE = {"LicenseRef-Qt-Commercial.txt"}

# Python packages whose wheel has no licence file, or only one of _NOT_THE_LICENCE
_PACKAGES_WITHOUT_FILE = {
    "pygetwindow": (TEXTS / "pygetwindow" / "LICENSE.txt",),
    "pyside6-essentials": (ROOT / "licenses" / "LGPL-3.0.txt", ROOT / "LICENSE"),
    "shiboken6": (ROOT / "licenses" / "LGPL-3.0.txt", ROOT / "LICENSE"),
}

# The ICU that PySide6's Linux wheel brings, which has no licence file. Its texts are in a folder for
# each version, so that a new one stops the build until its own is there
_QT_ICU = re.compile(r"libicu\w+\.so\.(\d+)")

# The DLLs of Tesseract's Windows installer: the library each belongs to, a folder of
# licence_texts/tesseract-windows/
WINDOWS_LIBRARIES = {
    "libarchive-*.dll": "libarchive",
    "libb2-*.dll": "libb2",
    "libbrotli*.dll": "brotli",
    "libbz2-*.dll": "bzip2",
    "libcairo-*.dll": "cairo",
    "libcrypto-*.dll": "openssl",
    "libdatrie-*.dll": "libdatrie",
    "libdeflate.dll": "libdeflate",
    "libexpat-*.dll": "expat",
    "libffi-*.dll": "libffi",
    "libfontconfig-*.dll": "fontconfig",
    "libfreetype-*.dll": "freetype",
    "libfribidi-*.dll": "fribidi",
    "libgcc_s_seh-*.dll": "gcc-libs",
    "libgif-*.dll": "giflib",
    "libgio-*.dll": "glib2",
    "libglib-*.dll": "glib2",
    "libgmodule-*.dll": "glib2",
    "libgobject-*.dll": "glib2",
    "libgraphite2.dll": "graphite2",
    "libharfbuzz-*.dll": "harfbuzz",
    "libiconv-*.dll": "libiconv",
    "libicu*.dll": "icu",
    "libintl-*.dll": "gettext-runtime",
    "libjbig-*.dll": "jbigkit",
    "libjpeg-*.dll": "libjpeg-turbo",
    "liblept*.dll": "leptonica",
    "liblerc.dll": "lerc",
    "liblz4.dll": "lz4",
    "liblzma-*.dll": "xz",
    "libopenjp2-*.dll": "openjpeg2",
    "libpango*.dll": "pango",
    "libpcre2-*.dll": "pcre2",
    "libpixman-*.dll": "pixman",
    "libpng16-*.dll": "libpng",
    "libsharpyuv-*.dll": "libwebp",
    "libssl-*.dll": "openssl",
    "libstdc++-*.dll": "gcc-libs",
    "libthai-*.dll": "libthai",
    "libtiff-*.dll": "libtiff",
    "libwebp*.dll": "libwebp",
    "libwinpthread-*.dll": "libwinpthread",
    "libzstd.dll": "zstd",
    "zlib1.dll": "zlib",
}


class MissingLicence(Exception):
    """Something in the build has no licence to go with it."""


@dataclass
class Component:
    """Something the build bundles, and the licence files to put in the package for it."""

    name: str
    version: str
    texts: list[tuple[Path, Path]] = field(default_factory=list)
    """Each file, and the path to copy it to inside the component's folder."""

    def add(self, *files: Path) -> None:
        """Licence files copied with the name they have."""
        self.texts += [(file, Path(file.name)) for file in files]


def bundled_sources(work: Path, copied: Iterable[Path] = ()) -> set[Path]:
    """The files bundled, where they were taken from: by PyInstaller, whose work folder is ``work``,
    and ``copied`` by the build script itself."""
    tocs = [work / f"{name}-00.toc" for name in ("COLLECT", "PKG", "PYZ")]
    entries = (entry for toc in tocs for entry in _entries(ast.literal_eval(toc.read_text(encoding="utf-8"))))
    # "-": a namespace package, which has no file
    sources = {source for source, kind in entries if kind in _BUNDLED_TYPES and source not in ("", "-")}
    return {Path(os.path.realpath(source)) for source in (*sources, *copied)}


def _entries(node: object) -> Iterator[tuple[str, str]]:
    """The (source, type) of each (name, source, type) in a .toc file, at any depth."""
    if isinstance(node, tuple) and len(node) == 3 and all(isinstance(part, str) for part in node):
        yield node[1], node[2]
    elif isinstance(node, (list, tuple)):
        for part in node:
            yield from _entries(part)


def put_licences(package: Path, work: Path, tesseract: Path, copied: Iterable[Path] = ()) -> None:
    """Copy the project's licences and those of all the build bundles into ``package``.

    ``package``: the folder given to players. ``work``: PyInstaller's work folder for it.
    ``tesseract``: the Tesseract executable the build copied. ``copied``: the files put in the package
    without PyInstaller. Raises ``MissingLicence``, after copying those there are, when something
    has none.
    """
    components, unknown = _trace(bundled_sources(work, copied), work, tesseract)
    for name in PROJECT_FILES:
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, package / name, dirs_exist_ok=True)
        else:
            shutil.copyfile(source, package / name)

    bundled = package / "licenses" / "bundled"
    for component in components:
        for file, inside in component.texts:
            target = bundled / component.name / inside
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    _copy_common_licences(components, bundled)
    index = "".join(f"{component.name} {component.version}\n" for component in components)
    (bundled / "INDEX.txt").write_text(index, encoding="utf-8", newline="\n")
    if unknown:
        raise MissingLicence("no licence found for:\n" + "\n".join(f"  {line}" for line in unknown))


def _trace(sources: Iterable[Path], work: Path, tesseract: Path) -> tuple[list[Component], list[str]]:
    """What the files belong to, sorted by name, and what has no licence."""
    packages = {
        Path(os.path.realpath(str(distribution.locate_file(file)))): distribution
        for distribution in importlib.metadata.distributions()
        for file in distribution.files or ()
    }
    own = (ROOT, Path(os.path.realpath(work)))
    found: dict[str, Component] = {}
    unknown: list[str] = []

    def add(component: Component) -> None:
        if component.texts:
            found[component.name] = component
        else:
            unknown.append(f"{component.name} {component.version}")

    # PyInstaller's own code starts the program
    add(_python_package(importlib.metadata.distribution("pyinstaller")))
    add(_python())
    distributions: dict[str, importlib.metadata.Distribution] = {}
    libraries: set[Path] = set()
    for source in sources:
        if (distribution := packages.get(source)) is not None:
            distributions[distribution.metadata["Name"]] = distribution
            if (icu := qt_icu(source)) is not None:
                add(icu)
        elif _is_python(source) or source.suffix == ".zip" and source.parent == own[1]:
            continue
        elif source.is_relative_to(Path(sys.prefix).resolve()):
            unknown.append(str(source))  # in the environment, but of none of its packages
        elif not any(source.is_relative_to(folder) for folder in own):
            libraries.add(source)
    for distribution in distributions.values():
        add(_python_package(distribution))
    for component in _libraries(libraries, tesseract, unknown):
        add(component)
    return sorted(found.values(), key=lambda component: component.name.lower()), sorted(set(unknown))


def _python_package(distribution: importlib.metadata.Distribution) -> Component:
    """A Python package, with the licence files in its .dist-info folder."""
    name = re.sub(r"[-_.]+", "-", distribution.metadata["Name"]).lower()
    component = Component(name, distribution.version)
    texts: list[tuple[Path, Path]] = []
    has_licence = False
    for file in distribution.files or ():
        parts = file.parts
        if not parts[0].endswith(".dist-info") or len(parts) < 2 or file.name in _NOT_THE_LICENCE:
            continue
        is_licence = _LICENCE_NAME.search(file.name) is not None
        if is_licence or _EXTRA_NAME.search(file.name):
            has_licence = has_licence or is_licence
            inside = Path(*parts[2:]) if parts[1] == "licenses" else Path(*parts[1:])
            texts.append((Path(str(distribution.locate_file(file))), inside))
    if has_licence:
        component.texts = texts
    else:
        component.add(*_PACKAGES_WITHOUT_FILE.get(name, ()))
    return component


def qt_icu(source: Path) -> Component | None:
    """The ICU a file of PySide6 is from, if it is one of its libraries."""
    match = _QT_ICU.match(source.name)
    if match is None or "PySide6" not in source.parts:
        return None
    component = Component("qt-icu", match[1])
    folder = TEXTS / "qt-icu" / match[1]
    if folder.is_dir():
        component.add(*sorted(folder.iterdir()))
    return component


def _python() -> Component:
    """Python itself."""
    component = Component("python", platform.python_version())
    # On Linux next to the standard library; on Windows in Python's folder, with the licences of the
    # libraries its installer brings
    places = (Path(sysconfig.get_path("stdlib")), Path(sys.base_prefix))
    component.add(*[file for place in places if (file := place / "LICENSE.txt").is_file()][:1])
    # uv's Python has those libraries inside too, but its LICENSE.txt is Python's only
    if component.texts and sysconfig.get_config_var("PYTHON_BUILD_STANDALONE"):
        component.add(*sorted((TEXTS / "python-standalone").iterdir()))
    return component


def _is_python(source: Path) -> bool:
    """Whether a file is Python's own: its standard library, or a file it was installed with."""
    folders = [Path(sysconfig.get_path(name)).resolve() for name in ("stdlib", "platstdlib")]
    base = Path(sys.base_prefix).resolve()
    if base != Path("/usr"):  # the system's Python shares that folder with every other program
        folders.append(base)
    environment = Path(sys.prefix).resolve()
    in_environment = environment != base and source.is_relative_to(environment)
    if in_environment or "site-packages" in source.parts:
        return False
    return source.name.startswith("libpython3") or any(source.is_relative_to(folder) for folder in folders)


def _libraries(sources: Iterable[Path], tesseract: Path, unknown: list[str]) -> list[Component]:
    """Tesseract and the libraries copied with it, or from the system. Adds to ``unknown``."""
    if sys.platform == "win32":
        return _windows_libraries(sources, tesseract, unknown)
    return _linux_libraries(sources, unknown)


def _windows_libraries(sources: Iterable[Path], tesseract: Path, unknown: list[str]) -> list[Component]:
    """Tesseract and its installer's DLLs."""
    folder = tesseract.resolve().parent
    components: dict[str, Component] = {}
    for source in sorted(sources):
        if not source.is_relative_to(folder):
            unknown.append(str(source))
            continue
        name = source.name.lower()
        if name == "tesseract.exe" or name.startswith("libtesseract") or name.endswith(".traineddata"):
            component = Component("tesseract", "")
            component.add(ROOT / "licenses" / "Apache-2.0.txt")
            component.add(*(file for file in (folder / "doc" / "AUTHORS",) if file.is_file()))
        else:
            library = library_of(name)
            if library is None:
                unknown.append(str(source))
                continue
            component = windows_library(library)
        components[component.name] = component
    return list(components.values())


def library_of(dll: str) -> str | None:
    """The library a DLL of Tesseract's Windows installer belongs to, as WINDOWS_LIBRARIES names it."""
    return next((of for name, of in WINDOWS_LIBRARIES.items() if fnmatch.fnmatchcase(dll.lower(), name)), None)


def windows_library(name: str) -> Component:
    """A library of Tesseract's Windows installer, with the texts in licence_texts/."""
    component = Component(name, "")
    component.add(*sorted((TEXTS / "tesseract-windows" / name).iterdir()))
    if name == "gcc-libs":  # the text kept is the exception to the GPL v3
        component.add(ROOT / "LICENSE")
    return component


def _linux_libraries(sources: Iterable[Path], unknown: list[str]) -> list[Component]:
    """The system's packages the files are from: Debian's, or Fedora's."""
    trace = _debian_package if shutil.which("dpkg-query") else _fedora_package
    components: dict[str, Component] = {}
    for source in sorted(sources):
        component = trace(source)
        if component is None:
            unknown.append(str(source))
        else:
            components[component.name] = component
    return list(components.values())


def _output(*command: str) -> str:
    """What a command prints, or nothing when it fails."""
    done = subprocess.run(command, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"})
    return done.stdout.strip() if done.returncode == 0 else ""


def _debian_package(source: Path) -> Component | None:
    """The Debian package a file is from, with its copyright file."""
    # Debian 12 still lists some libraries in /lib, now a link to /usr/lib
    places = [str(source), *([str(source).removeprefix("/usr")] if source.is_relative_to("/usr") else [])]
    listing = next((out for place in places if (out := _output("dpkg-query", "--search", place))), "")
    if not listing:
        return None
    package = listing.splitlines()[-1].split(": ")[0].split(",")[0]  # "libx:amd64, liby:amd64: /usr/lib/..."
    name = package.split(":")[0]
    component = Component(name, _output("dpkg-query", "--show", "--showformat=${Version}", package))
    copyright_file = Path("/usr/share/doc") / name / "copyright"
    if copyright_file.is_file():
        component.add(copyright_file)
    return component


def _fedora_package(source: Path) -> Component | None:
    """The Fedora package a file is from, with its licence files."""
    listing = _output("rpm", "-qf", "--qf", "%{NAME}|%{VERSION}-%{RELEASE}|%{SOURCERPM}\n", str(source))
    if not listing:
        return None
    name, version, source_package = listing.splitlines()[0].split("|")
    component = Component(name, version)
    # A package may leave its licence to another made from the same source
    installed = _output("rpm", "-qa", "--qf", "%{NAME}|%{SOURCERPM}\n").splitlines()
    siblings = [line.split("|")[0] for line in installed if line.split("|")[1] == source_package]
    for package in [name, *sorted(siblings)]:
        files = [Path(line) for line in _output("rpm", "-q", "--licensefiles", package).splitlines()]
        if not files:  # some count theirs as documentation
            docs = [Path(line) for line in _output("rpm", "-qd", package).splitlines()]
            files = [file for file in docs if _LICENCE_NAME.search(file.name)]
        component.add(*(file for file in files if file.is_file()))
        if component.texts:
            break
    return component


def _copy_common_licences(components: Iterable[Component], bundled: Path) -> None:
    """The full texts Debian's copyright files refer to instead of repeating them."""
    for component in components:
        for file, _inside in component.texts:
            if file.name != "copyright":
                continue
            for name in common_licences(file.read_text(encoding="utf-8", errors="replace")):
                text = COMMON_LICENCES / name
                if text.is_file():
                    (bundled / "common-licenses").mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(text, bundled / "common-licenses" / name)


def common_licences(copyright_text: str) -> set[str]:
    """The names of the licences in /usr/share/common-licenses that a copyright file refers to."""
    return set(re.findall(r"/usr/share/common-licenses/([A-Za-z0-9.+-]*[A-Za-z0-9])", copyright_text))
