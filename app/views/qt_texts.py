"""Qt's own texts, as the Yes and No of its message boxes, in the interface's language."""

from __future__ import annotations

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtWidgets import QApplication

# Qt's file names, for each interface language
QT_LOCALES = {"pt": "pt_BR", "en": "en", "fr": "fr", "es": "es", "de": "de"}
_qt_translator: QTranslator | None = None


def translate_qt(language: str) -> None:
    """Qt's own texts in ``language`` too, from the translations Qt comes with; in English, as Qt
    writes them, when they cannot be found."""
    global _qt_translator
    app = QApplication.instance()
    if app is None:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(QLocale(QT_LOCALES[language]), "qtbase", "_", folder):
        app.installTranslator(translator)
        _qt_translator = translator
