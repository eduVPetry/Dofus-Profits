"""The wording of the question that starts a price update: what it covers, and how the prices come."""

from __future__ import annotations

import pytest

from app.models.config import Config
from app.views import update_questions
from app.views.update_questions import levels_question, nothing_at_levels, selection_question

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
