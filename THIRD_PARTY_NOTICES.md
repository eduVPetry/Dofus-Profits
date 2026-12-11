# Third-party notices

Dofus Profits is distributed under the [GNU GPL v3](LICENSE). It uses the software below, which belongs to its authors and keeps its own licence. None of it is modified.

The licence texts are in this folder ([`LICENSE`](LICENSE) is the GPL v3) and in [`licenses/`](licenses/). A packaged version also brings, in `licenses/bundled/`, the licence files of everything in it, with their versions in `INDEX.txt`.

## Qt and PySide6

The window uses **Qt 6.12.1** and its Python bindings, **PySide6 and Shiboken6 6.12.1**. Copyright © The Qt Company Ltd. and other contributors.

They are used under the **GNU Lesser General Public License v3** ([`LGPL-3.0.txt`](licenses/LGPL-3.0.txt)), which adds permissions to the [GPL v3](LICENSE). They come with no warranty.

- **Source code:** [Qt 6.12.1](https://download.qt.io/official_releases/qt/6.12/6.12.1/) and [PySide6 and Shiboken6 6.12.1](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/). For a packaged version, it is also in the file named in its `SOURCES.txt`, in the same [release](https://github.com/eduVPetry/Dofus-Profits/releases).
- **Using your own Qt:** you may change these libraries and run Dofus Profits with your version. From the source code, install your PySide6 in the program's Python environment. In a packaged version, replace the Qt and PySide6 files in the program's folder with compatible ones. You may reverse engineer the program to debug such changes.
- **Code inside Qt:** Qt includes code by others, under the licences listed in [Licenses Used in Qt](https://doc.qt.io/qt-6/licenses-used-in-qt.html).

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

Some of the libraries that come with Tesseract in a packaged version are under the GPL or the LGPL. Their source code, and that of pynput and python-xlib (below), is in the same [release](https://github.com/eduVPetry/Dofus-Profits/releases) as the package, in the file named in its `SOURCES.txt`.

## Python and its packages

| Software | Licence |
|---|---|
| [Python](https://www.python.org/) | Python Software Foundation License 2.0 |
| [certifi](https://github.com/certifi/python-certifi) | MPL 2.0 |
| [charset-normalizer](https://github.com/jawah/charset_normalizer) | MIT |
| [evdev](https://github.com/gvalkov/python-evdev) (Linux) | BSD 3-Clause |
| [idna](https://github.com/kjd/idna) | BSD 3-Clause |
| [jeepney](https://gitlab.com/takluyver/jeepney) (Linux) | MIT |
| [MouseInfo](https://github.com/asweigart/mouseinfo) | [GPL v3](LICENSE) or later |
| [NumPy](https://numpy.org/) | BSD 3-Clause, with parts under other permissive licences |
| [opencv-python](https://github.com/opencv/opencv-python) | MIT; OpenCV itself is under [Apache 2.0](licenses/Apache-2.0.txt). See below |
| [Pillow](https://python-pillow.github.io/) | MIT-CMU |
| [PyAutoGUI](https://github.com/asweigart/pyautogui) | BSD 3-Clause |
| [PyGetWindow](https://github.com/asweigart/pygetwindow) (Windows) | BSD |
| [PyMsgBox](https://github.com/asweigart/pymsgbox) | BSD 3-Clause |
| [pynput](https://github.com/moses-palmer/pynput) | [LGPL v3](licenses/LGPL-3.0.txt) |
| [Pyperclip](https://github.com/asweigart/pyperclip) | BSD |
| [PyRect](https://github.com/asweigart/pyrect) (Windows) | BSD |
| [PyScreeze](https://github.com/asweigart/pyscreeze) | MIT |
| [pytesseract](https://github.com/madmaze/pytesseract) | [Apache 2.0](licenses/Apache-2.0.txt) |
| [python-xlib](https://github.com/python-xlib/python-xlib) (Linux) | [LGPL v2.1](licenses/LGPL-2.1.txt) or later |
| [PyTweening](https://github.com/asweigart/pytweening) | MIT |
| [requests](https://github.com/psf/requests) | [Apache 2.0](licenses/Apache-2.0.txt) |
| [ruamel.yaml](https://sourceforge.net/projects/ruamel-yaml/) | MIT |
| [six](https://github.com/benjaminp/six) (Linux) | MIT |
| [urllib3](https://github.com/urllib3/urllib3) | MIT |

opencv-python brings **[FFmpeg](https://ffmpeg.org/)**, under the [LGPL v2.1](licenses/LGPL-2.1.txt), and, on Linux, its own copy of **[Qt 5](https://download.qt.io/archive/qt/5.15/)**, under the [LGPL v3](licenses/LGPL-3.0.txt). Its `LICENSE-3RD-PARTY.txt` lists them and the other libraries it brings.
