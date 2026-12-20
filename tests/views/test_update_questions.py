"""What a price update asks: the question that starts it, worded with what it covers and how the prices come,
and the dialogs it opens."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fakes import App, pseudo_language, untranslated
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from update_harness import (
    FakePrompts,
    answer_next_dialog,
    click_button,
    log_lines,
    noting_questions,
    open_update_window,
    unpriced_app,
)

from app.controllers.refresh import PriceRequest
from app.models.config import Config, NotificationOptions
from app.views import update_questions
from app.views.price_dialogs import PriceListDialog
from app.views.update_questions import levels_question, nothing_at_levels, selection_question
from app.views.window import RankingWindow

TYPED = "The program says which market to open in the game. Automatic reading is off: you type the prices."


@pytest.fixture
def config() -> Config:
    """The default settings, with the prices typed."""
    return Config(automation=False)


@pytest.mark.parametrize(
    "profession, items, bought, unknown, paragraphs",
    [
        ("Smith", 2, 0, 0, ["Update the prices of 2 Smith items of level 1-30 and of their ingredients?", TYPED]),
        (
            None,
            2,
            0,
            0,
            ["Update the prices of 2 items of every profession of level 1-30 and of their ingredients?", TYPED],
        ),
        (
            "Smith",
            2,
            3,
            4,
            [
                "Update the prices of 2 Smith items of level 1-30 and of their ingredients?",
                "The prices of 3 listed ingredient(s) nobody manufactures are updated too.",
                TYPED,
                "4 Smith recipe(s) without a known level are left out of the range.",
            ],
        ),
        (
            None,
            2,
            0,
            4,
            [
                "Update the prices of 2 items of every profession of level 1-30 and of their ingredients?",
                TYPED,
                "4 recipe(s) without a known level are left out of the range.",
            ],
        ),
        # Only ingredients: no item is chosen by its level, so nothing is left out for lack of one
        ("Smith", 0, 3, 4, ["Update the prices of 3 listed resource(s)?", TYPED]),
    ],
)
def test_the_question_on_a_level_range_says_all_it_covers(
    config: Config, profession: str | None, items: int, bought: int, unknown: int, paragraphs: list[str]
) -> None:
    question = levels_question(config, profession, (1, 30), items=items, bought=bought, unknown=unknown)
    assert question.split("\n\n") == paragraphs


@pytest.mark.parametrize(
    "items, bought, paragraphs",
    [
        (2, 0, ["Update the prices of 2 selected item(s) and of their ingredients?", TYPED]),
        (
            2,
            1,
            [
                "Update the prices of 2 selected item(s) and of their ingredients?",
                "The prices of 1 selected ingredient(s) are updated too.",
                TYPED,
            ],
        ),
        (0, 1, ["Update the prices of 1 selected resource(s)?", TYPED]),
    ],
)
def test_the_question_on_a_selection_says_all_it_covers(
    config: Config, items: int, bought: int, paragraphs: list[str]
) -> None:
    assert selection_question(config, items=items, bought=bought).split("\n\n") == paragraphs


def test_recent_prices_are_said_to_be_kept_only_when_read(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_questions, "gnome_wayland_session", lambda: False)
    assert "Recent prices are kept." not in selection_question(config, items=1, bought=0)
    config.automation = True
    assert selection_question(config, items=1, bought=0).split("\n\n")[1] == (
        "Recent prices are kept. The program says which market to open in the game. The prices are read from the "
        f"game when you click the Dofus window. To stop: the {config.reading_options.abort_key} key, the mouse in "
        "the top left corner of the screen, a click on another window, or the Stop button."
    )


def test_a_range_without_items_is_said_with_its_profession() -> None:
    assert nothing_at_levels("Smith", (5, 9)) == "There are no Smith items of level 5-9."
    assert nothing_at_levels(None, (5, 9)) == "There are no items of level 5-9 in any profession."


# ---------------------------------------------------------------- the dialogs an update opens
@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with the smith's recipes, and no price yet."""
    return unpriced_app(monkeypatch)


def _standard(which: QMessageBox.StandardButton) -> Callable[[QWidget], None]:
    """Click one of a message box's standard buttons."""

    def click(modal: QWidget) -> None:
        assert isinstance(modal, QMessageBox)
        button = modal.button(which)
        assert button is not None
        button.click()

    return click


def test_the_default_questions_are_dialogs(app: App, qt: QApplication) -> None:
    window = RankingWindow(app.config)

    texts: list[str] = []

    def read_then_click(modal: QWidget) -> None:
        assert isinstance(modal, QMessageBox)
        texts.append(modal.text())
        click_button("Ready")(modal)

    answer_next_dialog(read_then_click)
    assert window.updates.questions.ask_market_open("resources") is True
    assert texts == ["Open the resources market in the game and click Ready."]
    answer_next_dialog(click_button("Stop"))
    assert window.updates.questions.ask_market_open("resources") is False

    answer_next_dialog(_standard(QMessageBox.StandardButton.Yes))
    assert window.updates.questions.offer_typing("resources") is True
    answer_next_dialog(_standard(QMessageBox.StandardButton.No))
    assert window.updates.questions.confirm_update("Atualizar?") is False

    def fill(modal: QWidget) -> None:
        assert isinstance(modal, PriceListDialog)
        modal.edits[0].setText("42")
        modal.save.click()

    answer_next_dialog(fill)
    assert window.updates.questions.ask_price_list("Price", "resources", [PriceRequest("Ferro", "Ferro", None)]) == [42]


def test_every_text_of_an_update_is_translated(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch, notifications: list[dict[str, Any]]
) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    app.config.notification_options = NotificationOptions(after_reads=0)  # every notification, too
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100}  # Madeira not read: offered to type
    questions: list[str] = []
    prompts = FakePrompts(confirm=noting_questions(questions), typed={"Madeira": 50})
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()
    app.market.prices["Madeira"] = 40
    app.clock.advance(hours=13)  # every price old again, and every one read: the update's end is notified
    window.panel.update_prices.click()

    # The label of each price list (the window's questions get the market as the files name it)
    asked = [str(question[1]) for question in prompts.asked if question[0] == "list"]
    texts = [
        *questions,
        *log_lines(window),
        window.statusBar().currentMessage(),
        *asked,
        *(f"{n['title']}\n{n['message']}" for n in notifications),
    ]
    assert len(notifications) == 4  # after each market: the next one, prices to type, the end
    # Item names come from the game: not marked
    assert untranslated("\n".join(texts), "Espada", "Machado") == []
