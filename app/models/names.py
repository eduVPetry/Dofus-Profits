"""Names compared as the user means them: case, accents and punctuation do not count. The
window's search, the alphabetical order and the market title check use it."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Every list the window shows is put in order by these names, each time it is shown: the same few
# thousand names, normalized again and again. Remembered, the window's list of every resource is
# shown in 29 ms instead of 34, and its search answers in half the time
NAMES_REMEMBERED = 65536

# Letters that are not an accented one, so taking the accents off would lose them ("ß" is already "ss" in casefold)
LIGATURES = str.maketrans({"œ": "oe", "æ": "ae"})


@lru_cache(maxsize=NAMES_REMEMBERED)
def normalize_name(name: str) -> str:
    """Case, accents and punctuation do not count: 'Poção de Cura-Superior' -> 'pocao de cura superior'.
    'Œuf' is 'oeuf' and 'Weiß' is 'weiss', as they are typed on a keyboard without those letters."""
    letters = name.casefold().translate(LIGATURES)
    plain = unicodedata.normalize("NFKD", letters).encode("ascii", "ignore").decode("ascii").casefold()
    return " ".join(re.sub(r"[^0-9a-z]+", " ", plain).split())


def name_order(name: str) -> tuple[str, str]:
    """Case, accents and punctuation do not count ("Água" before "bota", "Lã" with "La"), as in the
    window's search; the name itself breaks the ties, so the order never depends on the file's."""
    return normalize_name(name), name
