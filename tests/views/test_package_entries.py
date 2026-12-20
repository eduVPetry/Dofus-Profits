"""What the menus offer in a package alone: a newer version to download, and the program in the Linux
application menu."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import App
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication
from window_harness import choose_interface_language, open_window

from app.services import desktop_entry
from app.services.new_version import DOWNLOAD_PAGE
from app.views import package_entries as package_entries_module
from app.views.window import RankingWindow


# ---------------------------------------------------------------- a newer version
def _look_for_version(app: App, monkeypatch: pytest.MonkeyPatch, current: str | None, newer: str | None) -> Any:
    """The window once it has looked, and the versions it asked about."""
    asked: list[str] = []

    def newer_version(version: str) -> str | None:
        asked.append(version)
        return newer

    monkeypatch.setattr(package_entries_module, "package_version", lambda: current)
    monkeypatch.setattr(package_entries_module, "newer_version", newer_version)
    window = RankingWindow(app.config, start=lambda work: work())
    assert not window.menus.new_version_action.isVisible()
    window.package.look_for_new_version()
    return window, asked


def test_a_newer_version_is_shown_in_the_menu_bar_and_opens_its_page(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, asked = _look_for_version(app, monkeypatch, "1.0.1", "1.1.0")
    action = window.menus.new_version_action
    assert asked == ["1.0.1"]
    assert action.isVisible() and action in window.menuBar().actions()
    assert action.text() == "Download version 1.1.0"

    opened: list[str] = []
    opens = True

    def open_url(url: QUrl) -> bool:
        opened.append(url.toString())
        return opens

    monkeypatch.setattr(QDesktopServices, "openUrl", open_url)
    action.trigger()
    assert opened == [DOWNLOAD_PAGE]
    assert not window.status.shows_error

    opens = False
    action.trigger()
    assert window.status.shows_error
    assert DOWNLOAD_PAGE in window.statusBar().currentMessage()


def test_a_newer_version_is_said_in_the_language_chosen_after_it_was_found(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _asked = _look_for_version(app, monkeypatch, "1.0.1", "1.1.0")
    choose_interface_language(window, "Português")
    assert window.menus.new_version_action.text() == "Baixar a versão 1.1.0"
    assert window.menus.new_version_action.isVisible()


def test_nothing_is_shown_without_a_newer_version(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window, asked = _look_for_version(app, monkeypatch, "1.0.1", None)
    assert asked == ["1.0.1"] and not window.menus.new_version_action.isVisible()


def test_the_source_code_does_not_look_for_a_version(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, asked = _look_for_version(app, monkeypatch, None, "9.0.0")
    assert asked == [] and not window.menus.new_version_action.isVisible()


# ---------------------------------------------------------------- the application menu
def test_the_packaged_program_goes_in_the_application_menu_and_out(
    qt: QApplication, app: App, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not open_window(app).menus.menu_entry_action.isVisible()  # from the source code, a script does it

    program = tmp_path / "DofusProfits"
    monkeypatch.setattr(desktop_entry, "packaged_program", lambda: program)
    monkeypatch.setattr(desktop_entry, "applications_dir", lambda: tmp_path / "applications")
    window = open_window(app)
    action = window.menus.menu_entry_action
    window.menus.view_menu.aboutToShow.emit()
    assert action.isVisible() and not action.isChecked()

    action.trigger()
    assert desktop_entry.installed(program)
    assert window.statusBar().currentMessage().startswith("Added to the application menu")
    window.menus.view_menu.aboutToShow.emit()
    assert action.isChecked()

    action.trigger()
    assert not desktop_entry.entry_path().exists()
    assert window.statusBar().currentMessage() == "Removed from the application menu."

    (tmp_path / "applications").rmdir()
    (tmp_path / "applications").write_text("a file where the folder goes", encoding="utf-8")
    action.trigger()
    assert window.status.shows_error
    window.menus.view_menu.aboutToShow.emit()
    assert not action.isChecked()
