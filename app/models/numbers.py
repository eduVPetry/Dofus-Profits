"""Numbers as each language writes them: prices grouped by thousands ("1.500", "1,500", "1 500") and
decimals with the language's mark ("12,34", "12.34").

Numbers are shown in the interface's language (``app/models/i18n.py``), like its texts. A typed
price may also be written as the game writes it, since the player copies it from the game, which
can be in another language. Prices are whole numbers, so a separator between groups of three digits
is never read as a decimal mark: "1.500" and "1,500" are both 1500 wherever either is accepted.
"""

from __future__ import annotations

import re

from . import i18n

# The thousands separator and the decimal mark of each language (interface and game languages
# share their codes). French groups with a space: a no-break one, so a price never wraps in two.
THOUSANDS_SEPARATORS: dict[str, str] = {"pt": ".", "en": ",", "fr": " ", "es": ".", "de": "."}
DECIMAL_MARKS: dict[str, str] = {"pt": ",", "en": ".", "fr": ",", "es": ",", "de": ","}
# A space typed between groups: an ordinary one, or the no-break ones the game or a copy may give
_SPACES = "   "


def _written(text: str, language: str) -> str:
    """``text``, formatted by Python with "," between thousands and "." before decimals, in
    ``language``'s marks."""
    marks = str.maketrans({",": THOUSANDS_SEPARATORS[language], ".": DECIMAL_MARKS[language]})
    return text.translate(marks)


def group_thousands(value: int) -> str:
    """A whole number grouped by thousands in the interface's language: 1234567 is "1.234.567" in
    Portuguese, "1,234,567" in English."""
    return _written(f"{value:,}", i18n.language())


def format_kamas(value: int) -> str:
    """An amount of kamas as it is shown: grouped by thousands, then the kamas sign, "1.234.567 ₭" in
    Portuguese. The space before the sign is a no-break one, so the sign never wraps to the next line."""
    return f"{group_thousands(value)}\u00a0₭"


def format_decimal(value: float, places: int) -> str:
    """``value`` rounded to ``places`` decimals in the interface's language: 1234.5 with 2 places is
    "1.234,50" in Portuguese, "1,234.50" in English."""
    return _written(f"{value:,.{places}f}", i18n.language())


def _grouped(separator: str) -> str:
    """A pattern for digits in groups of three with ``separator`` between them, the first group of
    one to three digits."""
    between = f"[{re.escape(_SPACES)}]" if separator in _SPACES else re.escape(separator)
    return rf"\d{{1,3}}(?:{between}\d{{3}})+"


def parse_price(raw: str, game_language: str) -> int:
    """A typed price in kamas: a positive whole number, either plain ("1500") or grouped by
    thousands as the interface's language or the game's writes it ("1.500" in Portuguese, "1,500"
    in English, "1 500" in French). One separator throughout. Zero, decimals ("1.5") and anything
    else raise ValueError: only a positive whole number is a price."""
    text = raw.strip()
    separators = {THOUSANDS_SEPARATORS[language] for language in (i18n.language(), game_language)}
    if any(re.fullmatch(_grouped(separator), text) for separator in separators) or re.fullmatch(r"\d+", text):
        value = int(re.sub(r"\D", "", text))
        if value > 0:
            return value
    raise ValueError(f"not a price: {raw!r}")
