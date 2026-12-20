"""Fixtures of the window's tests: the application they open it on, the window itself, and the player's
clipboard and phone kept out of reach."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fakes import App, ts
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication
from window_harness import ITEMS, every_kind_of_row, open_window

from app.controllers import window_update
from app.services import clipboard
from app.views import theme
from app.views.window import RankingWindow


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with the smith's items: complete, incomplete and of unknown level."""
    app = App(monkeypatch)
    recipes = {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()}
    recipes["E"] = {"level": 15, "recipe": {"Ferro": 100}}  # no price: incomplete
    recipes["F"] = {"recipe": {"Ferro": 100}}  # typed by the user, no level
    app.write_recipes("smith", recipes)
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(1)}})
    items = {n: {"price": price, "time_updated": ts(1)} for n, (_, price, _) in ITEMS.items()}
    items["E"] = {}
    items["F"] = {"price": 500, "time_updated": ts(1)}
    app.write_items("smith", items)
    app.write_items("tailor", {"Chapéu": {"price": 700, "time_updated": ts(1)}})
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10}}})
    return app


@pytest.fixture(autouse=True)
def copied(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names the window puts on the clipboard. The real clipboard is never touched."""
    names: list[str] = []
    monkeypatch.setattr(clipboard, "copy", names.append)
    return names


@pytest.fixture(autouse=True)
def notifications(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The notifications the update would send, recorded instead."""
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(window_update, "send_notification_in_background", lambda **kw: sent.append(kw))
    return sent


@pytest.fixture
def shown_window(qt: QApplication, app: App) -> Iterator[RankingWindow]:
    """A window on screen, with every kind of row: its headers can be clicked."""
    every_kind_of_row(app)
    window = open_window(app)
    window.resize(1100, 500)
    window.show()  # the header needs a size to be clicked
    yield window
    window.close()


@pytest.fixture
def dressed(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[QApplication]:
    """The application undressed again once the test is over, as the other tests know it."""
    monkeypatch.setattr(theme, "_current", theme.IVORY)
    monkeypatch.setattr(theme, "_scale", 1.0)
    font = qt.font()
    yield qt
    qt.setFont(font)
    qt.setStyleSheet("")
    qt.setPalette(QPalette())
    qt.styleHints().setColorScheme(Qt.ColorScheme.Unknown)
