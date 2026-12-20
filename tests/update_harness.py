"""Test harness for the price updates started from the window: an application without prices yet, the
window whose update reads from the fake market, and the player's answers to its questions."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from fakes import App
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from app.controllers.refresh import PriceRequest
from app.controllers.window_update import Prompts
from app.models.config import ReadingOptions
from app.services.market_reading import Reading
from app.views.window import RankingWindow

RECIPES = {
    "Espada": {"level": 10, "recipe": {"Ferro": 3, "Madeira": 2}},
    "Machado": {"level": 20, "recipe": {"Ferro": 5}},
    "Arco": {"level": 50, "recipe": {"Madeira": 1}},
}
DONE = "Update finished."


def unpriced_app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with the smith's recipes and their catalogue, no price yet, and fake game and desktop."""
    app = App(monkeypatch)
    app.write_catalogue(["Espada", "Machado", "Arco"], ["Ferro", "Madeira"])
    app.write_recipes("smith", RECIPES)
    app.write_items("smith", {})
    app.write_resources({})
    return app


class FakePrompts:
    """Answers the update's questions, and notes each one with the thread it was asked in."""

    def __init__(
        self,
        *,
        open_markets: bool = True,
        type_unread: bool = True,
        typed: dict[str, int | None] | None = None,
        on_question: Callable[[], None] = lambda: None,
        confirm: Callable[[str], bool] = lambda text: True,
    ) -> None:
        self.confirm = confirm
        self.open_markets = open_markets
        self.type_unread = type_unread
        self.typed = typed or {}
        self.on_question = on_question
        self.asked: list[tuple[Any, ...]] = []
        self.threads: set[int] = set()

    def _note(self, *question: Any) -> None:
        """Record a question and the thread it was asked in."""
        self.asked.append(question)
        self.threads.add(threading.get_ident())
        self.on_question()

    def go_to_market(self, category: str) -> bool:
        """Answer the market question."""
        self._note("market", category)
        return self.open_markets

    def offer(self, category: str) -> bool:
        """Answer whether to type the prices not read."""
        self._note("offer", category)
        return self.type_unread

    def ask_prices(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Answer a price list from ``typed``."""
        self._note("list", label, category, [(r.shown, r.current) for r in requests])  # as the form shows them
        return [self.typed.get(r.name) for r in requests]

    def prompts(self) -> Prompts:
        """These answers as the window's ``Prompts``."""
        return Prompts(
            confirm_update=self.confirm,
            go_to_market=self.go_to_market,
            offer_manual_entry=self.offer,
            ask_prices=self.ask_prices,
        )


def open_update_window(
    app: App,
    prompts: FakePrompts,
    readers: dict[str, Callable[[str], Reading]] | None = None,
    *,
    background: bool = False,
    levels: tuple[int, int] = (1, 30),
) -> RankingWindow:
    """A window on the test server's smith, its update run inline unless ``background``."""
    kwargs: dict[str, Any] = {} if background else {"start": lambda work: work()}  # inline: one thread

    def game_readers(language: str, options: ReadingOptions) -> dict[str, Callable[[str], Reading]]:
        market = app.market.readers(language, options)
        return market if readers is None else readers

    window = RankingWindow(
        app.config, prompts=prompts.prompts(), backend=lambda: app.desktop, readers=game_readers, **kwargs
    )
    window.tab.profession.setCurrentIndex(0)
    window.tab.first_level.setValue(levels[0])
    window.tab.last_level.setValue(levels[1])
    return window


def noting_questions(questions: list[str]) -> Callable[[str], bool]:
    """Confirms the update, noting the question."""

    def confirm(text: str) -> bool:
        questions.append(text)
        return True

    return confirm


def log_lines(window: RankingWindow) -> list[str]:
    """The update log's lines."""
    return window.panel.log.toPlainText().splitlines()


def answer_next_dialog(act: Callable[[QWidget], None]) -> None:
    """Act on the next modal dialog as soon as it opens."""

    def answer() -> None:
        modal = QApplication.activeModalWidget()
        if modal is None:
            QTimer.singleShot(10, answer)
            return
        act(modal)

    QTimer.singleShot(0, answer)


def click_button(text: str) -> Callable[[QWidget], None]:
    """Click the dialog's button labelled ``text``."""

    def click(modal: QWidget) -> None:
        for button in modal.findChildren(QPushButton):
            if button.text().replace("&", "") == text:
                button.click()
                return
        pytest.fail(f"no button {text!r}")

    return click
