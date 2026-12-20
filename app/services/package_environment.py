"""The environment of the programs started by the packaged program, on Linux.

PyInstaller points ``LD_LIBRARY_PATH`` and Qt's folders at the package, and every program started from
here inherits them: KDE's Spectacle (the screen capture), xclip or the browser would load the package's
libraries and Qt plugins instead of the system's, and may stop. This program does not need them: the
system read ``LD_LIBRARY_PATH`` when it started, PySide6 knows its own folder, and the bundled Tesseract
its libraries' (``packaging/tesseract_files.py``).
"""

from __future__ import annotations

import os
import sys


def restore_environment() -> None:
    """Give the programs started from now on the system's libraries and Qt plugins. Call it before Qt
    starts. Changes nothing outside the Linux package."""
    if sys.platform.startswith("linux") and getattr(sys, "frozen", False):  # set by PyInstaller
        # PyInstaller's launcher keeps the player's own value, if there was one, under the name ending in _ORIG
        original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            os.environ.pop(name, None)
        if original is not None:
            os.environ["LD_LIBRARY_PATH"] = original
