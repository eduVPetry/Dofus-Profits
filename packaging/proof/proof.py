"""Packaging proof: a Qt window that reads an image with the Tesseract bundled next to it.

Not part of the application. It answers one question: can a player run a PySide6 window that
uses Tesseract, from a PyInstaller build, on a machine without Python or Tesseract installed?

The window renders a sample market title and price, saves the image to a folder with an accented
name, reads it back and runs Tesseract on it with the application's settings (Portuguese for
the title, digits only for the price). Each check is shown as OK or FALHOU.

``--self-test`` runs the same checks without a window, prints them and exits with 0 when all pass.
"""

from __future__ import annotations

import importlib
import os
import platform
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytesseract
from PIL import Image

SAMPLE_TITLE = "Machado Vôr'Om"
SAMPLE_PRICE = "1.500"
TITLE_CONFIG = "--psm 7"  # as app/services/auto.py
PRICE_CONFIG = "--psm 7 -c tessedit_char_whitelist=0123456789.,"  # as app/services/auto.py
NEEDED_LANGUAGES = ("eng", "por")
IMAGE_FOLDER = "Dofus Profits ação"  # an accented path, as on some Windows user folders


@dataclass(frozen=True)
class Check:
    """One check's name, whether it passed, and what was found."""

    name: str
    ok: bool
    detail: str


def bundled_tesseract() -> Path | None:
    """The Tesseract inside the build, or None when running from source (the system's is used)."""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        return None
    return Path(base) / "tesseract" / ("tesseract.exe" if sys.platform == "win32" else "tesseract")


def configure_tesseract() -> str:
    """Use the Tesseract bundled next to the program when there is one; returns which is used."""
    path = bundled_tesseract()
    if path is None:
        return "Tesseract do sistema (execução a partir do código)"
    # The setting lives in the pytesseract.pytesseract submodule, which typings/pytesseract.pyi does not declare
    engine: Any = importlib.import_module("pytesseract.pytesseract")
    engine.tesseract_cmd = str(path)
    os.environ["TESSDATA_PREFIX"] = str(path.parent / "tessdata")
    return f"Tesseract empacotado: {path}"


def render(text: str, path: Path) -> None:
    """Draw ``text`` in black on white with Qt and save it as a PNG."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    image = QImage(1000, 140, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    font = QFont()
    font.setPixelSize(64)
    painter.setFont(font)
    painter.setPen(QColor("black"))
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    if not image.save(str(path)):
        raise OSError(f"could not save {path}")


def read(path: Path, *, lang: str, config: str) -> str:
    """The text Tesseract reads in the image at ``path``."""
    with Image.open(path) as image:  # Pillow opens accented paths on every system
        return str(pytesseract.image_to_string(image, lang=lang, config=config)).strip()


def run_checks(work_dir: Path) -> list[Check]:
    """Run every check in ``work_dir``: Python, Qt, Tesseract, and reading an accented path."""
    import PySide6

    how = "empacotado" if getattr(sys, "frozen", False) else "código"
    checks = [
        Check("Python", True, f"{platform.python_version()} ({how})"),
        Check("Sistema", True, f"{platform.system()} {platform.release()} {platform.machine()}"),
        Check("PySide6", True, PySide6.__version__),
        Check("Tesseract", True, configure_tesseract()),
    ]
    try:
        version = str(pytesseract.get_tesseract_version())
    except Exception as error:  # noqa: BLE001 - shown to the person testing
        return [*checks, Check("Versão do Tesseract", False, repr(error))]
    checks.append(Check("Versão do Tesseract", True, version))

    languages = pytesseract.get_languages(config="")
    missing = [lang for lang in NEEDED_LANGUAGES if lang not in languages]
    checks.append(Check("Idiomas", not missing, ", ".join(languages) + (f" (faltando: {missing})" if missing else "")))

    folder = work_dir / IMAGE_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for name, text, lang, config in (
        ("Título (por)", SAMPLE_TITLE, "por", TITLE_CONFIG),
        ("Preço", SAMPLE_PRICE, "eng", PRICE_CONFIG),
    ):
        path = folder / f"{name.split()[0].lower()}.png"
        try:
            render(text, path)
            result = read(path, lang=lang, config=config)
        except Exception as error:  # noqa: BLE001 - shown to the person testing
            checks.append(Check(name, False, repr(error)))
            continue
        checks.append(Check(name, result == text, f"lido {result!r}, esperado {text!r}"))
    return checks


def report(checks: list[Check]) -> str:
    """The checks as lines of text, with the verdict."""
    lines = [f"[{'OK' if c.ok else 'FALHOU'}] {c.name}: {c.detail}" for c in checks]
    verdict = "TUDO CERTO" if all(c.ok for c in checks) else "HÁ FALHAS"
    return "\n".join([*lines, "", verdict])


def self_test() -> int:
    """Run the checks without a window and print them; 0 when all pass."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    _app = QApplication(sys.argv)
    with tempfile.TemporaryDirectory() as work:
        checks = run_checks(Path(work))
    print(report(checks))
    return 0 if all(c.ok for c in checks) else 1


def show_window() -> int:
    """Show the checks in a window."""
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication, QMainWindow, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

    app = QApplication(sys.argv)
    work = tempfile.TemporaryDirectory()
    window = QMainWindow()
    window.setWindowTitle("Dofus Profits — teste de empacotamento")
    output = QPlainTextEdit()
    output.setReadOnly(True)
    output.setFont(QFont("monospace"))
    button = QPushButton("Repetir o teste")

    def run() -> None:
        output.setPlainText(report(run_checks(Path(work.name))))

    button.clicked.connect(run)
    layout = QVBoxLayout()
    layout.addWidget(output)
    layout.addWidget(button)
    central = QWidget()
    central.setLayout(layout)
    window.setCentralWidget(central)
    window.resize(800, 400)
    window.show()
    run()
    code = app.exec()
    work.cleanup()
    return code


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else show_window())
