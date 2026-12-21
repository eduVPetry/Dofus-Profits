"""OCR text -> price: parsing, the cheapest-unit rule and the cross-check of single-digit prices between lots."""

from __future__ import annotations

import pytest

from app.models.names import normalize_name
from app.services.market_reading import (
    NOT_FOUND,
    SUSPICIOUS,
    Lot,
    Outcome,
    Reading,
    checked_against_saved,
    equipment_reading,
    lots_reading,
    parse_amount,
    parse_lot,
    price,
    says_not_for_sale,
    title_matches,
    wrong_item,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("6", 6),
        ("1.784", 1784),
        ("17.500", 17500),
        ("1.000", 1000),
        ("299.998", 299998),
        ("1.234.567", 1234567),
        ("17500", 17500),  # OCR dropped the dot: still unambiguous
        ("17,500", 17500),  # a dot seen as a comma
        (" 17.500\n", 17500),  # spaces and line breaks around
        ("17. 500", 17500),  # a space inside
        ("", None),
        ("   ", None),
        ("0", None),  # never a price: the market does not accept a 0-kama listing
        ("17.50", None),  # malformed group: not guessed
        ("1.7500", None),
        (".500", None),
        ("500.", None),
        ("1..500", None),
        ("12a", None),
        ("-5", None),
    ],
)
def test_parse_amount(text: str, expected: int | None) -> None:
    assert parse_amount(text) == expected


@pytest.mark.parametrize(
    ("size", "total", "expected"),
    [
        ("1", "6", Lot(1, 6)),
        ("10", "90", Lot(10, 90)),
        ("1.000", "17.500", Lot(1000, 17500)),
        ("5", "50", None),  # not a lot size the market uses
        ("", "50", None),
        ("10", "", None),
        ("10", "1.2", None),
    ],
)
def test_parse_lot(size: str, total: str, expected: Lot | None) -> None:
    assert parse_lot(size, total) == expected


def _lots(*pairs: tuple[int, int]) -> list[Lot]:
    """Lots from ``(size, total)`` pairs."""
    return [Lot(size, total) for size, total in pairs]


# The rows below come from real screenshots of the market (screenshots/LEIAME.txt), then edge cases.
@pytest.mark.parametrize(
    ("lots", "expected"),
    [
        # Pepita: cheapest unit in the x100 lot (16.999 -> 169.99 per unit; x1000 gives 170.652)
        (_lots((1, 235), (10, 2221), (100, 16999), (1000, 170652)), price(170)),
        (_lots((1, 222), (10, 2221), (100, 16998), (1000, 170652)), price(170)),
        # Osso de Chafer: a real 6, backed by x10 = 90 (9 per unit) -- rejected by the old code
        (_lots((1, 6), (10, 90), (100, 1784), (1000, 17500)), price(6)),
        (_lots((1, 6), (10, 89), (100, 1783), (1000, 17500)), price(6)),
        # Fragmento de Anomalia: no x1000 lot; 799.993 / 100 = 7999.93
        (_lots((1, 8600), (10, 80997), (100, 799993)), price(8000)),
        # Carapaça Amarela: 53.899 / 100 = 538.99
        (_lots((1, 663), (10, 6500), (100, 53899)), price(539)),
        # Poção de Cura Superior
        (_lots((1, 247), (10, 3000), (100, 40000), (1000, 299998)), price(247)),
        # A resource that really costs 5, with x10 = 50 (also single-digit per unit): accepted
        (_lots((1, 5), (10, 50)), price(5)),
        # Single-digit with no other single-digit lot -> suspicious ("7.000" read as "7")
        (_lots((1, 7), (10, 70000)), SUSPICIOUS),
        (_lots((1, 7)), SUSPICIOUS),  # nothing to back it up
        (_lots((1, 300), (1000, 9000)), SUSPICIOUS),  # 9 per unit in the big lot, alone
        # 10 per unit is not single-digit: no other lot needed (the cross-check is for prices under 10)
        (_lots((1, 10)), price(10)),
        (_lots((10, 100), (100, 1500)), price(10)),
        # Under 1 kama per unit, backed up: at least 1
        (_lots((100, 40), (1000, 300)), price(1)),
        # The lot of 1 lost its thousands (17.000 read as 17): the lot of 10 contradicts it
        (_lots((1, 17), (10, 160000)), SUSPICIOUS),
        # The lot of 10 read as 100: far below the lot of 1, or a size the market cannot show twice
        (_lots((1, 500), (100, 4800)), SUSPICIOUS),
        (_lots((100, 4800), (100, 47000)), SUSPICIOUS),
        (_lots((10, 4800), (10, 4900)), SUSPICIOUS),  # twice, even at close prices
        # The gap between the two cheapest lots: 5 times is refused, just under is a real market
        (_lots((1, 500), (10, 1000)), SUSPICIOUS),
        (_lots((1, 499), (10, 1000)), price(100)),
        (_lots((1, 9000), (10, 1100), (100, 10000)), price(100)),  # only a dear lot of 1: two lots agree
        # Under 10 kamas the two lots back each other up, whatever the gap
        (_lots((1, 9), (10, 10)), price(1)),
        # Order of the rows does not matter
        (_lots((1000, 170652), (1, 222)), price(171)),
        ([], NOT_FOUND),
    ],
)
def test_lots_reading(lots: list[Lot], expected: Reading) -> None:
    assert lots_reading(lots) == expected


@pytest.mark.parametrize(
    ("lots", "nearest", "rounded_up"),
    [
        (_lots((10, 14), (100, 140)), 1, 2),  # 1.4 per unit
        (_lots((10, 16), (100, 160)), 2, 2),  # 1.6
        (_lots((10, 1004), (100, 10050)), 100, 101),
        (_lots((10, 1000), (100, 10050)), 100, 100),  # exact
        (_lots((100, 40), (1000, 300)), 1, 1),  # under 1 kama
    ],
)
def test_a_price_to_pay_is_rounded_up(lots: list[Lot], nearest: int, rounded_up: int) -> None:
    reading = lots_reading(lots)
    assert (reading.price, reading.for_buying().price) == (nearest, rounded_up)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("11.250", price(11250)),  # A Garra
        ("10", price(10)),
        ("9", NOT_FOUND),  # single digit is treated as an OCR failure for equipment
        ("", NOT_FOUND),
        ("11.25", NOT_FOUND),
        (None, NOT_FOUND),  # no price panel
    ],
)
def test_equipment_reading(text: str | None, expected: Reading) -> None:
    assert equipment_reading(text) == expected


@pytest.mark.parametrize(
    ("outcome", "value"),
    [(Outcome.PRICE, None), (Outcome.PRICE, 0), (Outcome.NOT_FOUND, 5), (Outcome.SUSPICIOUS, 5)],
)
def test_inconsistent_readings_are_refused(outcome: Outcome, value: int | None) -> None:
    with pytest.raises(ValueError, match="inconsistent"):
        Reading(outcome, value)


@pytest.mark.parametrize(
    ("value", "saved", "expected"),
    [
        (17, 17500, SUSPICIOUS),  # equipment at 17.500 read as 17
        (1750, 17500, SUSPICIOUS),  # 10 times below
        (1751, 17500, price(1751)),  # a big fall, but a possible one
        (17500, 17, price(17500)),  # a rise corrects a wrong saved price
        (17, None, price(17)),  # nothing saved to compare with
    ],
)
def test_a_price_far_below_the_saved_one_is_suspicious(value: int, saved: int | None, expected: Reading) -> None:
    assert checked_against_saved(price(value), saved) == expected


@pytest.mark.parametrize("reading", [NOT_FOUND, SUSPICIOUS])
def test_a_reading_without_a_price_is_not_compared(reading: Reading) -> None:
    assert checked_against_saved(reading, 17500) is reading


# ---------------------------------------------------------------- the opened item is the one searched for
@pytest.mark.parametrize(
    ("searched", "title", "expected"),
    [
        ("Poção de Cura Superior", "Poção de cura superior", True),  # case
        ("Poção de Cura Superior", "Pocao de cura superior", True),  # accents lost by OCR
        ("Amuleto do Quebra-Cabeça da Garra", "Amuleto do Quebra Cabeça da Garra", True),  # punctuation
        ("Osso de Chafer", "  Osso  de Chafer\n", True),  # spacing
        ("Astuto", "Astuto maior", False),  # the reason for the check: a longer name found first
        ("Astuto maior", "Astuto", False),
        ("Pepita", "Penita", False),  # no fuzzy match: one letter can be another item
        ("Sombreiro de El Piko", "Sombreiro de EI Piko", True),  # a small l read as a capital I
        ("Ilha", "lIha", True),  # and the other way round
        ("Pilar", "Pillar", False),  # only the capital I
        ("Pepita", "", False),  # unreadable
        ("Pepita", ". |", False),
        ("", "", False),
        # a name too long for the window, cut by the game
        ("Bateria recarregável do Hiperescampo", "Bateria recarregável do Hiperesc...", True),
        ("Bateria recarregável do Hiperescampo", "Bateria recarregavel do Hiperesc…", True),
        ("Bateria recarregável do Hiperescampo", "Bateria recarregável do Hiperesc,..", True),  # OCR's dots
        ("Bateria recarregável do Hiperescampo", "Bateria recarregável do Hiperesc..", True),
        ("Bateria recarregável do Hiperescampo", "Bateria recarregável do Hipereso...", False),  # another name
        ("Bateria recarregável do Hiperescampo", "Bateria recarregável do Hiperesc", False),  # no ellipsis
        ("Bateria recarregável do Hiperescampo", "Bateria recarregável do Hiperescampo...", False),  # nothing cut
        ("Bateria recarregável", "Bateria recarregável do Hiperesc...", False),  # a longer name, cut
        ("Astuto maior", "Astuto...", False),  # too little shown to tell
        ("Pepita", "...", False),
    ],
)
def test_title_matches(searched: str, title: str, expected: bool) -> None:
    assert title_matches(searched, title) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Carapaça  Amarela!", "carapaca amarela"),
        ("Œuf de Tofu", "oeuf de tofu"),
        ("Dé du Chalœil", "de du chaloeil"),
        ("Legendäres Weißbier", "legendares weissbier"),
        ("GROẞ", "gross"),
        ("Anilluræus", "anilluraeus"),
    ],
)
def test_normalize_name(name: str, expected: str) -> None:
    assert normalize_name(name) == expected


def test_wrong_item_is_not_found_and_says_what_opened() -> None:
    assert wrong_item("Astuto  maior") == Reading(Outcome.NOT_FOUND, note='item opened: "Astuto maior"')
    assert wrong_item(" ") == Reading(Outcome.NOT_FOUND, note="item title unreadable")


@pytest.mark.parametrize(
    ("language", "notice"),
    [  # as the game shows them, and as OCR may read them: broken over lines, the apostrophe lost
        ("pt", "Este item não está à venda no momento"),
        ("pt", "Este item não está\nà venda no momento"),
        ("en", "This item is not currently for sale"),
        ("en", "This item is not\ncurrently for sale"),
        ("fr", "Cet objet n'est pas en vente actuellement"),
        ("fr", "Cet objet nest pas en vente actuellement"),
        ("fr", "Cet objet n’est pas en vente actuellement"),
        ("es", "Este objeto no está actualmente en venta"),
        ("es", "Este objeto no esta\nactualmente en venta"),
        ("de", "Dieser Gegenstand steht derzeit nicht zum Verkauf"),
        ("de", "Dieser Gegenstand steht derzeit\nnicht zum Verkauf"),
    ],
)
def test_the_not_for_sale_notice_in_each_game_language(language: str, notice: str) -> None:
    assert says_not_for_sale(f"Aclou Mallet\n\n{notice}\n", language)
    others = [other for other in ("pt", "en", "fr", "es", "de") if other != language]
    assert not any(says_not_for_sale(notice, other) for other in others)  # each language its own text
    assert not says_not_for_sale("Aclou Mallet\n1 2.660 COMPRAR", language)
