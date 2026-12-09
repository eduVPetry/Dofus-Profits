"""Names compared as the user means them: case, accents and punctuation do not count. The
window's search, the alphabetical order (owner, 2026-12-08) and the market title check use it."""

from __future__ import annotations

import re
import unicodedata


def normalize_name(name: str) -> str:
    """Case, accents and punctuation do not count: 'Poção de Cura-Superior' -> 'pocao de cura superior'."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^0-9a-z]+", " ", plain.casefold()).split())


def name_order(name: str) -> tuple[str, str]:
    """Case, accents and punctuation do not count ("Água" before "bota", "Lã" with "La"), as in the
    window's search; the name itself breaks the ties, so the order never depends on the file's."""
    return normalize_name(name), name
