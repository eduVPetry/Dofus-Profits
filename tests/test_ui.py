"""The terminal's prompts: invalid answers are explained and asked again."""

from typing import Any, Callable, Sequence

import pytest
from pytest_mock import MockerFixture

from app.models.numbers import parse_price
from app.models.professions import ALL_PROFESSIONS
from app.views.ui import (
    display_items,
    get_bool_input,
    get_integer_input,
    get_level_interval_input,
    get_names_input,
    get_price_input,
    get_profession_input,
    get_quantities_input,
    get_ready_input,
    rprint,
)


# -------------------------
# Simple input functions (parameterized)
# -------------------------
@pytest.mark.parametrize(
    "func, mock_inputs, expected",
    [
        (get_integer_input, ["42"], 42),
        (get_integer_input, ["abc", "50"], 50),
        (get_bool_input, ["y"], True),
        (get_bool_input, ["n"], False),
        (get_names_input, ["[Alice][Bob]"], ["Alice", "Bob"]),
    ],
)
def test_simple_inputs(
    mocker: MockerFixture,
    func: Callable[..., Any],
    mock_inputs: Sequence[str],
    expected: Any,
) -> None:
    mocker.patch("builtins.input", side_effect=mock_inputs)
    if func == get_integer_input:
        # Use default low/high values
        result = func("", 0, 1000)
    else:
        result = func("")
    assert result == expected


# -------------------------
# get_ready_input
# -------------------------
def test_get_ready_input(mocker: MockerFixture) -> None:
    mock_input = mocker.patch("builtins.input", side_effect=["x", "y"])
    result = get_ready_input("Ready? ")  # type: ignore[func-returns-value]
    assert result is None
    assert mock_input.call_count == 2  # one invalid, one valid


# -------------------------
# get_level_interval_input
# -------------------------
def test_get_level_interval_input_valid(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", return_value="10-20")
    assert get_level_interval_input("Interval: ", 1, 50) == (10, 20)


@pytest.mark.parametrize("answer, expected", [("1-1", (1, 1)), ("200-200", (200, 200)), ("1-200", (1, 200))])
def test_level_range_reaches_levels_1_and_200(mocker: MockerFixture, answer: str, expected: tuple[int, int]) -> None:
    mocker.patch("builtins.input", side_effect=[answer])  # one answer: a refusal fails instead of asking forever
    assert get_level_interval_input() == expected


@pytest.mark.parametrize("outside", ["0-10", "10-201"])
def test_level_range_outside_1_to_200_is_refused(mocker: MockerFixture, outside: str) -> None:
    mocker.patch("builtins.input", side_effect=[outside, "10-20"])
    shown = mocker.patch("app.views.ui.rprint")

    assert get_level_interval_input() == (10, 20)
    assert "within 1-200" in shown.call_args.args[0]


def test_get_level_interval_input_invalid_then_valid(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", side_effect=["30-10", "5-15"])
    mock_rprint = mocker.patch("app.views.ui.rprint")
    result = get_level_interval_input("Interval: ", 1, 50)
    assert result == (5, 15)
    assert mock_rprint.called


def test_get_level_interval_input_non_numeric_then_valid(mocker: MockerFixture) -> None:
    # Simulate invalid then valid input
    mocker.patch("builtins.input", side_effect=["a-b", "5-10"])
    mock_rprint = mocker.patch("app.views.ui.rprint")

    result = get_level_interval_input("Interval: ", 1, 50)

    assert result == (5, 10)
    mock_rprint.assert_called()  # Ensures error message printed at least once


def test_get_level_interval_input_missing_dash(mocker: MockerFixture) -> None:
    # First input: missing dash → should call rprint and retry
    # Second input: valid input → should return tuple
    mocker.patch("builtins.input", side_effect=["100", "10-20"])
    mock_rprint = mocker.patch("app.views.ui.rprint")

    result = get_level_interval_input("Interval: ", 1, 200)

    assert result == (10, 20)
    mock_rprint.assert_called_once()  # ensure rprint called for invalid input


# -------------------------
# get_profession_input
# -------------------------
def test_get_profession_input_choice(mocker: MockerFixture) -> None:
    professions = ["warrior", "mage"]
    mocker.patch("app.views.ui.get_integer_input", return_value=1)
    assert get_profession_input(professions) == "warrior"


def test_get_profession_input_back(mocker: MockerFixture) -> None:
    professions = ["warrior", "mage"]
    mocker.patch("app.views.ui.get_integer_input", return_value=4)
    assert get_profession_input(professions) is None


def test_get_profession_input_offers_every_profession_at_once(mocker: MockerFixture) -> None:
    mocker.patch("app.views.ui.get_integer_input", return_value=3)
    assert get_profession_input(["warrior", "mage"]) == ALL_PROFESSIONS


def test_get_profession_input_offers_every_profession_only_with_more_than_one(mocker: MockerFixture) -> None:
    mock_print = mocker.patch("builtins.print")
    mocker.patch("app.views.ui.get_integer_input", return_value=2)

    assert get_profession_input(["warrior"]) is None
    mock_print.assert_any_call("2. Back\n")


def test_get_profession_input_prints_menu(mocker: MockerFixture) -> None:
    professions = ["warrior", "mage"]
    mock_print = mocker.patch("builtins.print")
    mocker.patch("app.views.ui.get_integer_input", return_value=1)

    get_profession_input(professions)

    # Check that the title and options were printed
    mock_print.assert_any_call("========== Choose a profession ==========")
    mock_print.assert_any_call("1. Warrior")
    mock_print.assert_any_call("2. Mage")
    mock_print.assert_any_call("3. All professions")
    mock_print.assert_any_call("4. Back\n")


# -------------------------
# display_items
# -------------------------
def test_display_items(mocker: MockerFixture) -> None:
    mock_print = mocker.patch("app.views.ui.console.print")
    display_items("Sword")
    mock_print.assert_called_with("Sword")


# -------------------------
# rprint
# -------------------------
def test_rprint_calls_console_print(mocker: MockerFixture) -> None:
    mock_print = mocker.patch("app.views.ui.console.print")
    rprint("Hello World")
    mock_print.assert_called_with("Hello World")


# -------------------------
# get_price_input: only a positive whole number is a price
# -------------------------
@pytest.mark.parametrize(
    "answers, expected",
    [
        (["1500"], 1500),
        (["1.500"], 1500),
        (["1.234.567"], 1234567),
        ([" 7 "], 7),
        ([""], None),  # skip
        (["0", "5"], 5),  # zero is not a price
        (["1.5", "15"], 15),  # used to become 15 silently; now rejected
        (["-3", "abc", "12.34", ""], None),
    ],
)
def test_get_price_input(mocker: MockerFixture, answers: list[str], expected: int | None) -> None:
    mocker.patch("builtins.input", side_effect=answers)
    mock_rprint = mocker.patch("app.views.ui.rprint")

    assert get_price_input("pt", "Price: ") == expected
    assert mock_rprint.call_count == len(answers) - 1  # one message per rejected answer


@pytest.mark.parametrize(
    "raw, expected", [("1500", 1500), ("1.500", 1500), (" 7 ", 7), ("1.234.567", 1234567), ("1", 1)]
)
def test_parse_price_accepts_whole_kamas(raw: str, expected: int) -> None:
    assert parse_price(raw, "pt") == expected


@pytest.mark.parametrize(
    "raw", ["", "0", "1.5", "12.34", "-3", "abc", "1 500"]
)  # French grouping: neither English nor Portuguese
def test_parse_price_rejects_anything_else(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_price(raw, "pt")


# -------------------------
# Rejected answers are explained, never silently changed
# -------------------------
@pytest.mark.parametrize(
    "answers, expected, message",
    [
        (["1.5", "2"], 2, "between 1 and 8"),  # used to become 15
        (["9", "0", "abc", "", "8"], 8, "between 1 and 8"),
    ],
)
def test_integer_input_explains_and_never_strips_dots(
    mocker: MockerFixture, answers: list[str], expected: int, message: str
) -> None:
    mocker.patch("builtins.input", side_effect=answers)
    shown = mocker.patch("app.views.ui.rprint")

    assert get_integer_input("", 1, 8) == expected
    assert shown.call_count == len(answers) - 1
    assert message in shown.call_args.args[0]


def test_integer_input_without_upper_bound(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", side_effect=["-1", "3"])
    shown = mocker.patch("app.views.ui.rprint")
    assert get_integer_input("", 1) == 3
    assert "from 1 up" in shown.call_args.args[0]


def test_bool_input_explains(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", side_effect=["talvez", "N"])
    shown = mocker.patch("app.views.ui.rprint")
    assert get_bool_input() is False
    assert "Y (yes) or N (no)" in shown.call_args.args[0]


def test_names_input_explains_the_brackets(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", side_effect=["Espada", "[Espada] [Machado]"])
    shown = mocker.patch("app.views.ui.rprint")
    assert get_names_input() == ["Espada", "Machado"]
    assert "square brackets" in shown.call_args.args[0]


@pytest.mark.parametrize(
    "answers, expected, errors",
    [
        (["2 1"], [2, 1], 0),
        (["  2   1 "], [2, 1], 0),  # extra spaces used to create empty quantities
        (["2"], None, 1),
        (["2 x"], None, 1),  # used to crash with ValueError
        (["2 0"], None, 1),
        (["2 -1"], None, 1),
    ],
)
def test_quantities_input(mocker: MockerFixture, answers: list[str], expected: list[int] | None, errors: int) -> None:
    mocker.patch("builtins.input", side_effect=[*answers, "3 4"])
    shown = mocker.patch("app.views.ui.rprint")

    assert get_quantities_input("", 2) == (expected or [3, 4])
    assert shown.call_count == errors
