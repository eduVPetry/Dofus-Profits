# Packaging

Builds the program as a folder that runs without Python or Tesseract installed. The player's data is kept out of the package's folder, so replacing the folder to update keeps their prices ([where it is](../README.md#where-the-data-is-kept)).

The folder holds Tesseract with the data of every game language and, next to the program, the licences of everything in it (`bundle_licences.py`), with those of the code by others inside Qt (`qt_licences.py`, from Qt's source code). If something has no licence, the build **stops and names it**: add its text to `licence_texts/`.

The build also makes `DofusProfits-linux-sources.tar` (or `-windows-`): the source code of Qt, PySide6, pynput, python-xlib (Linux) and the libraries under the GPL or LGPL that come with Tesseract (`bundle_sources.py`). **It goes in the same GitHub release as the package** ([the release workflow](#release) puts both there), and stays there for as long as the package does: their licences ask for it, and the package's `SOURCES.txt` sends the player there. If a library's source cannot be had, the build stops.

It is a folder, not a single file, so that a player can replace Qt's libraries with their own (in `_internal/PySide6/`), as Qt's licence asks. Give it out whole.

## Windows

You need Python 3.15, uv, Git, and Tesseract, from [this UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe): the source code gathered is that of its DLLs, so another version stops the build. No language needs to be ticked: on both systems, the build downloads the small models of the five game languages from [Tesseract's repository](https://github.com/tesseract-ocr/tessdata_fast), of a fixed commit and checked against their hashes (`tesseract_files.py`). In the project's folder, in PowerShell:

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

Releases are built by GitHub Actions ([`release.yml`](../.github/workflows/release.yml)), not by hand: push a tag, and it builds the packages of both systems, signs them, and puts them in a draft release of that tag.

```bash
git tag -a v1.0.1 -m v1.0.1
git push origin v1.0.1
```

When the run is green, the draft has five files: the package and the sources file of each system, and `provenance.sigstore.json`. Try both packages, then publish it on GitHub. Nothing can be added to a release after it is published (the repository's releases are immutable), and files built by hand must not replace the draft's: the provenance would not match them.

A tag that starts with `v` cannot be moved or deleted once pushed (a rule of the repository). If trying the draft finds a fault, fix it on `main`, push a tag with the next version, and delete the old draft.

`release.py` does the last steps of the run. It refuses a package without its sources, or not built from the tag's commit (the build writes the commit in `SOURCES.txt`) or without the tag as its version (the build writes it in `_internal/app/version.txt`, and the program compares it with the latest release to tell the player of a new one), and a release without one of its files.

A pull request that changes `packaging/`, the workflow or the pinned packages builds the packages too, without signing or releasing them. They can be downloaded from its run for 7 days.

### Provenance

`provenance.sigstore.json` is a statement signed through [Sigstore](https://www.sigstore.dev/): the hashes of the four other files, and the commit and workflow run that built them. Anyone can check a file against it with [`gh`](https://cli.github.com/):

```bash
gh attestation verify DofusProfits-windows.zip --repo eduVPetry/Dofus-Profits --bundle provenance.sigstore.json
```

GitHub keeps the statement too, so it also works without `--bundle`. It proves where a file came from, not that the code is free of faults. Windows does not look at it: the program still has no Windows code signature.
