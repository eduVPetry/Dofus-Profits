"""What the menus offer in a package alone: its entry in the Linux application menu
(``desktop_entry.py``), and a newer version of the program to download (``new_version.py``). The source
code has a script for the first, and Git for the second."""

from __future__ import annotations

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from ..controllers.window_update import Bridge, Starter
from ..models.i18n import _
from ..services import desktop_entry
from ..services.new_version import DOWNLOAD_PAGE, newer_version, package_version
from .menus import Menus


class PackageEntries(QObject):
    """Does what the two entries of ``menus`` say. ``start`` runs the look for a newer version in the
    background, and ``bridge`` brings back what it found."""

    said = Signal(str)  # what was done, for the status bar
    failed = Signal(str)  # what went wrong, for the status bar

    def __init__(self, menus: Menus, *, bridge: Bridge, start: Starter, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._menus = menus
        self._bridge = bridge
        self._start = start
        menus.menu_entry_action.triggered.connect(self.show_in_application_menu)
        menus.new_version_action.triggered.connect(self.open_download_page)

    def show_in_application_menu(self, show: bool) -> None:
        """Add the packaged program, with its icon, to the Linux application menu, or take it out."""
        program = desktop_entry.packaged_program()
        if program is None:
            return
        try:
            if show:
                message = _("Added to the application menu: {entry}").format(entry=desktop_entry.install(program))
            else:
                desktop_entry.uninstall()
                message = _("Removed from the application menu.")
        except OSError as error:
            self.failed.emit(_("The application menu's entry was not changed: {error}").format(error=error))
            return
        self.said.emit(message)

    def look_for_new_version(self) -> None:
        """At start: look for a newer version of the program, in the background and without locking
        anything. Only in a package: the source code has no version."""
        current = package_version()
        if current is not None:
            self._start(lambda: self._bridge.post(self._menus.show_new_version, newer_version(current)))

    def open_download_page(self) -> None:
        """Open the newer version's page in the browser, or say its address when none opens."""
        if not QDesktopServices.openUrl(QUrl(DOWNLOAD_PAGE)):
            self.failed.emit(_("The browser did not open. The new version is at {url}").format(url=DOWNLOAD_PAGE))
