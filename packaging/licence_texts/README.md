# Licence texts kept here

`packaging/bundle_licences.py` copies the licences of what a package bundles from the computer that builds it. These are the ones that computer does not have:

| Folder | Covers | Taken from |
|---|---|---|
| `tesseract-windows/` | The DLLs of the [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki) installer, one folder per library. Which DLL is of which library is in `bundle_licences.py` | [MSYS2](https://repo.msys2.org/mingw/mingw64/)'s packages, where that installer's DLLs come from; `gcc-libs`, `giflib`, `icu`, `leptonica` and `lz4`, from each project's source code |
| `python-standalone/` | The libraries inside the Python that `uv` installs | [python-build-standalone](https://github.com/astral-sh/python-build-standalone) |
| `qt-icu/` | The ICU inside PySide6's Linux wheel, one folder per version | [ICU](https://github.com/unicode-org/icu)'s source code (`icu4c/LICENSE`) |
| `pygetwindow/` | PyGetWindow, whose wheel has no licence file | [Its repository](https://github.com/asweigart/PyGetWindow) |

If a build stops because a file has no licence, add its text here (or in `bundle_licences.py`, when the text is already in the project).
