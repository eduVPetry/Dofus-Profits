"""Make the packaged program use the Tesseract in its folder: PyInstaller runs this before the program."""

import os
import sys

_folder = os.path.join(sys._MEIPASS, "tesseract")  # type: ignore[attr-defined]  # set by PyInstaller
os.environ["PATH"] = _folder + os.pathsep + os.environ.get("PATH", "")
os.environ["TESSDATA_PREFIX"] = os.path.join(_folder, "tessdata")
