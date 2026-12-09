"""The alphabetical order of item and resource names (owner, 2026-12-08)."""

from __future__ import annotations

from ..services.market_reading import normalize_name


def name_order(name: str) -> tuple[str, str]:
    """Case, accents and punctuation do not count ("Água" before "bota", "Lã" with "La"), as in the
    window's search; the name itself breaks the ties, so the order never depends on the file's."""
    return normalize_name(name), name
