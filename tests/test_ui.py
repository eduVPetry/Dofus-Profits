from typing import Any, Callable, Sequence

import pytest
from pytest_mock import MockerFixture

from app.ui import (
    display_equipments,
    get_bool_input,
    get_integer_input,
    get_level_interval_input,
    get_names_input,
    get_profession_input,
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
        (get_bool_input, ["s"], True),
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
    mock_input = mocker.patch("builtins.input", side_effect=["x", "s"])
    result = get_ready_input("Ready? ")  # type: ignore[func-returns-value]
    assert result is None
    assert mock_input.call_count == 2  # one invalid, one valid


# -------------------------
# get_level_interval_input
# -------------------------
def test_get_level_interval_input_valid(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", return_value="10-20")
    assert get_level_interval_input("Interval: ", 1, 50) == (10, 20)


def test_get_level_interval_input_invalid_then_valid(mocker: MockerFixture) -> None:
    mocker.patch("builtins.input", side_effect=["30-10", "5-15"])
    mock_rprint = mocker.patch("app.ui.rprint")
    result = get_level_interval_input("Interval: ", 1, 50)
    assert result == (5, 15)
    assert mock_rprint.called


def test_get_level_interval_input_non_numeric_then_valid(mocker: MockerFixture) -> None:
    # Simulate invalid then valid input
    mocker.patch("builtins.input", side_effect=["a-b", "5-10"])
    mock_rprint = mocker.patch("app.ui.rprint")

    result = get_level_interval_input("Interval: ", 1, 50)

    assert result == (5, 10)
    mock_rprint.assert_called()  # Ensures error message printed at least once


def test_get_level_interval_input_missing_dash(mocker: MockerFixture) -> None:
    # First input: missing dash → should call rprint and retry
    # Second input: valid input → should return tuple
    mocker.patch("builtins.input", side_effect=["100", "10-20"])
    mock_rprint = mocker.patch("app.ui.rprint")

    result = get_level_interval_input("Interval: ", 1, 200)

    assert result == (10, 20)
    mock_rprint.assert_called_once()  # ensure rprint called for invalid input


# -------------------------
# get_profession_input
# -------------------------
def test_get_profession_input_choice(mocker: MockerFixture) -> None:
    professions = ["warrior", "mage"]
    mocker.patch("app.ui.get_integer_input", return_value=1)
    assert get_profession_input(professions) == "warrior"


def test_get_profession_input_back(mocker: MockerFixture) -> None:
    professions = ["warrior", "mage"]
    mocker.patch("app.ui.get_integer_input", return_value=3)
    assert get_profession_input(professions) is None


def test_get_profession_input_prints_menu(mocker: MockerFixture) -> None:
    professions = ["warrior", "mage"]
    mock_print = mocker.patch("builtins.print")
    mocker.patch("app.ui.get_integer_input", return_value=1)

    get_profession_input(professions)

    # Check that the title and options were printed
    mock_print.assert_any_call("========== Escolha uma profissão ==========")
    mock_print.assert_any_call("1. Warrior")
    mock_print.assert_any_call("2. Mage")
    mock_print.assert_any_call("3. Voltar\n")


# -------------------------
# display_equipments
# -------------------------
def test_display_equipments(mocker: MockerFixture) -> None:
    mock_print = mocker.patch("app.ui.console.print")
    display_equipments("Sword")
    mock_print.assert_called_with("Sword")


# -------------------------
# rprint
# -------------------------
def test_rprint_calls_console_print(mocker: MockerFixture) -> None:
    mock_print = mocker.patch("app.ui.console.print")
    rprint("Hello World")
    mock_print.assert_called_with("Hello World")
