# Third-party notices

Dofus Profits is distributed under the [GNU GPL v3](LICENSE). It uses the software below, which belongs to its authors and keeps its own licence. None of it is modified.

The licence texts are in this folder ([`LICENSE`](LICENSE) is the GPL v3) and in [`licenses/`](licenses/). A packaged version also brings, in `licenses/bundled/`, the licence files of everything in it, with their versions in `INDEX.txt`.

## Qt and PySide6

The window uses **Qt 6.12.1** and its Python bindings, **PySide6 and Shiboken6 6.12.1**. Copyright © The Qt Company Ltd. and other contributors.

They are used under the **GNU Lesser General Public License v3** ([`LGPL-3.0.txt`](licenses/LGPL-3.0.txt)), which adds permissions to the [GPL v3](LICENSE). They come with no warranty.

- **Source code:** [Qt 6.12.1](https://download.qt.io/official_releases/qt/6.12/6.12.1/) and [PySide6 and Shiboken6 6.12.1](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/). For a packaged version, it is also in the file named in its `SOURCES.txt`, in the same [release](https://github.com/eduVPetry/Dofus-Profits/releases).
- **Using your own Qt:** you may change these libraries and run Dofus Profits with your version. From the source code, install your PySide6 in the program's Python environment. In a packaged version, replace the Qt and PySide6 files in the program's folder with compatible ones. You may reverse engineer the program to debug such changes.
- **Code inside Qt:** Qt includes code by others, under the licences listed in [Licenses Used in Qt](https://doc.qt.io/qt-6/licenses-used-in-qt.html). A packaged version brings their texts and copyright notices, in `licenses/bundled/qt/`.

## Tesseract

Prices are read off the screen with **[Tesseract OCR](https://github.com/tesseract-ocr/tesseract)** and its [language models](https://github.com/tesseract-ocr/tessdata_fast). Copyright © Google Inc. and the Tesseract authors. Both are under the **Apache License 2.0** ([`Apache-2.0.txt`](licenses/Apache-2.0.txt)).

Tesseract uses **[Leptonica](http://www.leptonica.org/)**, under this licence:

```text
Copyright (C) 2001-2020 Leptonica.  All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:
1. Redistributions of source code must retain the above copyright
   notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above
   copyright notice, this list of conditions and the following
   disclaimer in the documentation and/or other materials
   provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED.  IN NO EVENT SHALL ANY
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY
OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Fonts

The window is set in two fonts that come with the program, in `app/fonts/`. Both are under the **SIL Open Font License 1.1** ([`OFL-1.1.txt`](licenses/OFL-1.1.txt)) and are not modified.

- **[Grenze](https://github.com/Omnibus-Type/Grenze)**, for the titles: Copyright 2019, The Grenze Project Authors.
- **[Alegreya Sans](https://github.com/huertatipografica/Alegreya-Sans)**, for the rest: Copyright 2013, The Alegreya Sans Project Authors.

The files are those of [Google Fonts](https://github.com/google/fonts) (`ofl/grenze`, `ofl/alegreyasans`).

## Other libraries in a packaged version

A packaged version also brings libraries that Qt, Tesseract or Python need. Some of them are under the GPL or the LGPL. Their source code, and that of pynput and python-xlib (below), is in the same [release](https://github.com/eduVPetry/Dofus-Profits/releases) as the package, in the file named in its `SOURCES.txt`.

## Python and its packages

| Software | Licence |
|---|---|
| [Python](https://www.python.org/) | Python Software Foundation License 2.0 |
| [certifi](https://github.com/certifi/python-certifi) | MPL 2.0 |
| [charset-normalizer](https://github.com/jawah/charset_normalizer) | MIT |
| [evdev](https://github.com/gvalkov/python-evdev) (Linux) | BSD 3-Clause |
| [idna](https://github.com/kjd/idna) | BSD 3-Clause |
| [jeepney](https://gitlab.com/takluyver/jeepney) (Linux) | MIT |
| [NumPy](https://numpy.org/) | BSD 3-Clause, with parts under other permissive licences; on Windows, also GCC's `libgfortran`, under the GPL v3 or later with the GCC Runtime Library Exception |
| [packaging](https://github.com/pypa/packaging) | [Apache 2.0](licenses/Apache-2.0.txt) or BSD 2-Clause |
| [Pillow](https://python-pillow.github.io/) | MIT-CMU |
| [PyAutoGUI](https://github.com/asweigart/pyautogui) | BSD 3-Clause |
| [PyGetWindow](https://github.com/asweigart/pygetwindow) | BSD |
| [PyInstaller](https://pyinstaller.org/) (packaged versions: the program that starts Dofus Profits) | GPL v2 or later, with an exception that allows its use in any program |
| [PyMsgBox](https://github.com/asweigart/pymsgbox) | BSD 3-Clause |
| [pynput](https://github.com/moses-palmer/pynput) | [LGPL v3](licenses/LGPL-3.0.txt) |
| [Pyperclip](https://github.com/asweigart/pyperclip) | BSD |
| [PyRect](https://github.com/asweigart/pyrect) | BSD |
| [PyScreeze](https://github.com/asweigart/pyscreeze) | MIT |
| [pytesseract](https://github.com/madmaze/pytesseract) | [Apache 2.0](licenses/Apache-2.0.txt) |
| [python-xlib](https://github.com/python-xlib/python-xlib) (Linux) | [LGPL v2.1](licenses/LGPL-2.1.txt) or later |
| [PyTweening](https://github.com/asweigart/pytweening) | MIT |
| [requests](https://github.com/psf/requests) | [Apache 2.0](licenses/Apache-2.0.txt) |
| [ruamel.yaml](https://sourceforge.net/projects/ruamel-yaml/) | MIT |
| [six](https://github.com/benjaminp/six) | MIT |
| [Tcl/Tk](https://www.tcl-lang.org/) (packaged versions) | Tcl/Tk License |
| [urllib3](https://github.com/urllib3/urllib3) | MIT |
