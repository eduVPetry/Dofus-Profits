# Packaging proof

A minimal program, separate from Dofus Profits, that answers one question before the program is offered to players (see the first release in `docs/ROADMAP.md`): **does a PySide6 window that uses Tesseract, packaged with PyInstaller, run on a computer with neither Python nor Tesseract installed?**

When it opens, the program draws an item title (`Machado Vôr'Om`) and a price (`1.500`), saves the images in a folder whose name has an accent, reads them back and runs them through Tesseract with the same settings as the application. Each check is shown as **OK** or **FALHOU** (failed), and the last line says **TUDO CERTO** (all good) or **HÁ FALHAS** (there are failures).

Tesseract and its English and Portuguese models go **inside** the folder that is built.

## Licences

The build also puts in the folder, next to the program, the project's `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/`, and in `licenses/bundled/` the licence files of everything it holds: Python, each Python package, and Tesseract's and the system's libraries. `../bundle_licences.py` finds them from PyInstaller's own list of the files it bundled. If something has no licence, the build **stops and names it**: add its text to `../licence_texts/`.

The build is a folder, not a single file, so that a player can replace Qt's libraries with their own (in `_internal/PySide6/`), as Qt's licence asks. Give it out whole.

## Windows

### 1. Build it (on the computer with Python)

You need Python 3.15 and Tesseract with the Portuguese model, as in the main README. In the project's folder, in PowerShell:

```powershell
py -3.15 -m venv packaging\proof\.venv
packaging\proof\.venv\Scripts\python -m pip install -r packaging\proof\requirements.txt
packaging\proof\.venv\Scripts\python packaging\proof\build.py
```

This environment is the proof's own, separate from the application's `.venv`. Tesseract is looked for on the `PATH`; if it is not there, pass `--tesseract "C:\path\to\Tesseract-OCR"`.

The result is the folder `packaging\proof\out\dist\DofusProfitsProof`. It is not tracked in Git.

### 2. Test it (on a Windows without Python or Tesseract)

The test only counts on a Windows with **neither** Python **nor** Tesseract installed; on the computer that built it, it would pass anyway. Either:
- another computer;
- **Windows Sandbox**, a clean Windows that is thrown away when closed. It comes with the Pro, Enterprise and Education editions, and must be turned on in *Windows Features*.

Steps:
1. Compress the whole `DofusProfitsProof` folder into a `.zip` and copy it to the other Windows.
2. Extract it and open `DofusProfitsProof.exe`.
3. If "Windows protected your PC" appears, click **More info** → **Run anyway**. Note whether it appeared: an unsigned program is one of the release's risks.

### 3. What to report

- The window's text (Ctrl+A, Ctrl+C copies it).
- Whether the Windows warning appeared.
- The size of the folder and of the `.zip`.

## Linux

### To distribute: inside a Debian 12 container

The program built only runs on systems whose `glibc` is the same as, or newer than, the one it was built on: built on Fedora 45, it needs 2.44. So the version to distribute is built in a **Debian 12** container (glibc 2.36, Tesseract 5.3), with Podman or Docker:

```bash
packaging/proof/linux/build.sh
packaging/proof/out/dist-linux/DofusProfitsProof/DofusProfitsProof --self-test
```

The script uses Podman if it is installed, else Docker (`CONTAINER_ENGINE=docker` forces Docker). The image is only created if the checks pass inside the container. Python 3.15 is installed by `uv` inside it, since Debian 12 does not have it.

**Runs on:** systems with glibc 2.36 or newer (Debian 12, Ubuntu 23.04, Fedora 37, or newer). **Does not run** on Ubuntu 22.04 (glibc 2.35). Qt itself goes no lower: PySide6 6.12 needs glibc 2.34.

**Needs from the system** only what every desktop has: the graphics libraries (`libGL` and `libEGL`, which depend on the video driver and so are not bundled) and fonts. Tesseract and Python go inside.

### To test on this machine only

```bash
uv venv --python 3.15 packaging/proof/.venv
uv pip install --python packaging/proof/.venv -r packaging/proof/requirements.txt
packaging/proof/.venv/bin/python packaging/proof/build.py --test-only    # some Fedora packages have no licence file
packaging/proof/out/dist/DofusProfitsProof/DofusProfitsProof              # the window
packaging/proof/out/dist/DofusProfitsProof/DofusProfitsProof --self-test  # the text only, no window
```

## Checking the code

The project's `mypy` and `deptry` leave out `packaging/`: PySide6 and PyInstaller are not dependencies of the application. To check the types with the proof's environment:

```bash
MYPYPATH=typings:packaging .venv/bin/mypy --strict --python-version 3.15 --config-file /dev/null \
  --python-executable packaging/proof/.venv/bin/python packaging/bundle_licences.py packaging/proof/
```
