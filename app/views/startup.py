"""The program's start: one window at a time, dressed and in the player's language, its errors shown."""

from __future__ import annotations

import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..models.config import load_config, saved_interface_language
from ..models.i18n import _, set_language
from ..models.io_utils import DataFileError, data_file_error_text
from ..models.path_utils import PROGRAM_ICON
from ..services import desktop_entry
from ..services.display_server import gnome_wayland_session
from ..services.notifier import wait_for_pending_notifications
from . import theme
from .error_reports import ErrorReports, tell_startup_error
from .qt_texts import translate_qt
from .window import RankingWindow
from .window_lock import lock_single_window, window_lock_path

# Time background notifications get to finish when the window closes
NOTIFY_EXIT_TIMEOUT_SECONDS = 15


def program_icon() -> QIcon:
    """The program's icon (``app/icons/icon.png``), shown by the window, its dialogs and the taskbar."""
    return QIcon(str(PROGRAM_ICON))


def main() -> int:  # pragma: no cover - opens a window; RankingWindow itself is tested
    """Open the window. Returns the exit code; a bad config file, or any error
    before the window is open, stops it with a message."""
    # The application menu's entry (scripts/install_desktop_entry.py): on Wayland, how the taskbar
    # knows the window as that entry, to show its name and icon and to pin it
    QApplication.setDesktopFileName(desktop_entry.APP_ID)
    if gnome_wayland_session():
        # As a Wayland window, not an X one (Qt's choice on GNOME): the automation's focus check
        # relies on X reporting no window while this program has the focus (app/services/desktop.py)
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    app = QApplication(sys.argv)
    app.setWindowIcon(program_icon())  # every window and dialog, as the application's own
    theme.load_fonts(app)
    try:
        language = saved_interface_language()  # first, so that even a problem with the files is told in it
        set_language(language)
        translate_qt(language)
        lock = lock_single_window(window_lock_path())  # held until the window closes
        if lock is None:
            QMessageBox.information(None, "Dofus Profits", _("Dofus Profits is already open."))
            return 1
        config = load_config()
        theme.apply(app, config.theme, config.font_size)  # before the window shows, so it opens dressed
        window = RankingWindow(config)
        window.show()
    except DataFileError as error:
        QMessageBox.critical(None, "Dofus Profits", data_file_error_text(error, _("The window was not opened")))
        return 1
    except Exception as error:
        tell_startup_error(error)
        return 1
    try:
        with ErrorReports(window, window.panel.log.appendPlainText).installed():
            window.downloads.update_recipes_if_old()
            window.package.look_for_new_version()
            return app.exec()
    finally:
        wait_for_pending_notifications(NOTIFY_EXIT_TIMEOUT_SECONDS)
