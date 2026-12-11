# Packaging

Builds the program as a folder that runs without Python or Tesseract installed. What is still missing before it is given to players is in [`docs/ROADMAP.md`](../docs/ROADMAP.md). The player's data is kept out of the package's folder, so replacing the folder to update keeps their prices ([where it is](../README.md#where-the-data-is-kept)).

The folder holds Tesseract with the data of every game language and, next to the program, the licences of everything in it (`bundle_licences.py`), with those of the code by others inside Qt (`qt_licences.py`, from Qt's source code). If something has no licence, the build **stops and names it**: add its text to `licence_texts/`.

The build also makes `DofusProfits-linux-sources.tar` (or `-windows-`): the source code of Qt, PySide6, pynput, python-xlib (Linux) and the libraries under the GPL or LGPL that come with Tesseract (`bundle_sources.py`). **It goes in the same GitHub release as the package** ([`release.py`](#release) puts both there), and stays there for as long as the package does: their licences ask for it, and the package's `SOURCES.txt` sends the player there. If a library's source cannot be had, the build stops.

It is a folder, not a single file, so that a player can replace Qt's libraries with their own (in `_internal/PySide6/`), as Qt's licence asks. Give it out whole.

## Windows

You need Python 3.15, uv, Git, and Tesseract with the five languages (Portuguese, English, French, Spanish, German), from [this UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe): the source code gathered is that of its DLLs, so another version stops the build. In the project's folder, in PowerShell:

```powershell
uv venv --python 3.15 packaging\.venv
uv pip install --python packaging\.venv -r requirements.txt -r packaging\requirements.txt -c constraints.txt --override overrides.txt
packaging\.venv\Scripts\python packaging\build.py
```

Tesseract is looked for on the `PATH`; if it is not there, pass `--tesseract "C:\path\to\Tesseract-OCR"`. The result is `packaging\out\dist\DofusProfits`.

## Linux

Built in a Debian 12 container, with Podman or Docker, so that it runs on systems with glibc 2.36 or newer (Debian 12, Ubuntu 23.04, Fedora 37; not Ubuntu 22.04):

```bash
packaging/linux/build.sh
packaging/out/dist-linux/DofusProfits/DofusProfits
```

## Release

With the tag pushed and the package built, on each system, with [`gh`](https://cli.github.com/) (on Windows, `packaging\.venv\Scripts\python packaging\release.py v1.0.0`):

```bash
python packaging/release.py v1.0.0
```

It puts the package and its sources file in a draft release of that tag. It refuses a package without its sources, or not built from the tag's commit. The build writes the commit in `SOURCES.txt`, unless a file the package is built from has changes not committed: so check out the tag, with nothing changed, before building. Publish the draft on GitHub when it has both files of every system.
