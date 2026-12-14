"""Numbers as each language writes them: prices shown in the interface's language, typed in it or
in the game's."""

from __future__ import annotations

import pytest
from fakes import TYPED_PRICES

from app.models import i18n
from app.models.languages import LANGUAGES
from app.models.numbers import DECIMAL_MARKS, THOUSANDS_SEPARATORS, format_decimal, format_kamas, parse_price

NBSP = " "


def test_every_language_has_its_marks() -> None:
    assert set(THOUSANDS_SEPARATORS) == set(DECIMAL_MARKS) == set(LANGUAGES)


@pytest.mark.parametrize(
    "language, big, negative",
    [
        ("pt", "1.234.567", "-1.500"),
        ("en", "1,234,567", "-1,500"),
        ("fr", f"1{NBSP}234{NBSP}567", f"-1{NBSP}500"),
        ("es", "1.234.567", "-1.500"),
        ("de", "1.234.567", "-1.500"),
    ],
)
def test_prices_are_shown_as_the_interfaces_language_writes_them(language: str, big: str, negative: str) -> None:
    i18n.set_language(language)
    shown = (format_kamas(1_234_567), format_kamas(-1500), format_kamas(999))
    assert shown == (f"{big}\u00a0₭", f"{negative}\u00a0₭", "999\u00a0₭")


@pytest.mark.parametrize(
    "language, two, none",
    [
        ("pt", "1.234,57", "292"),
        ("en", "1,234.57", "292"),
        ("fr", f"1{NBSP}234,57", "292"),
        ("es", "1.234,57", "292"),
        ("de", "1.234,57", "292"),
    ],
)
def test_decimals_are_shown_with_the_languages_mark(language: str, two: str, none: str) -> None:
    i18n.set_language(language)
    assert (format_decimal(1234.567, 2), format_decimal(292.4, 0)) == (two, none)
    assert format_decimal(8.5, 2) == ("8.50" if language == "en" else "8,50")


@pytest.mark.parametrize("interface, game, refused, typed", TYPED_PRICES)
def test_a_price_is_typed_as_either_language_writes_it(interface: str, game: str, refused: str, typed: str) -> None:
    i18n.set_language(interface)
    assert parse_price(typed, game) == 1500
    assert parse_price("1500", game) == 1500  # plain digits, in every language
    with pytest.raises(ValueError):
        parse_price(refused, game)


@pytest.mark.parametrize(
    "interface, game, typed, expected",
    [
        ("pt", "pt", "1.234.567", 1234567),
        ("en", "en", "1,234,567", 1234567),
        ("fr", "fr", "1 234 567", 1234567),
        ("fr", "fr", "1 234 567", 1234567),  # any space between the groups
        ("pt", "en", " 12,000 ", 12000),
        ("en", "pt", "12.000", 12000),
        ("en", "en", "1", 1),  # the lowest price there is
    ],
)
def test_long_and_short_prices_and_spaces_around(interface: str, game: str, typed: str, expected: int) -> None:
    i18n.set_language(interface)
    assert parse_price(typed, game) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "1.500,000",  # two separators in one price
        "1,500.000",
        "1,5",  # not a group of three: a decimal
        "1.5",
        "1 50",
        "1500,00",
        "12,34",
        "1.234,56",
        "0",
        "0.000",
        ",500",
        "1.500.",
        "-1.500",
        "",
    ],
)
def test_decimals_mixed_separators_and_zero_are_refused(typed: str) -> None:
    i18n.set_language("en")  # the languages with every separator between them
    for game in ("pt", "fr"):
        with pytest.raises(ValueError):
            parse_price(typed, game)
