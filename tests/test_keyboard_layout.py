"""Finding a letter's key on the active keyboard layout, from what each X keycode types."""

from __future__ import annotations

import pytest

from app.services.keyboard_layout import find_key

QWERTY = {24: "q", 38: "a", 55: "v"}
AZERTY = {24: "a", 38: "q", 55: "v"}
CYRILLIC = {24: "й", 38: "ф", 55: "м"}


@pytest.mark.parametrize(
    "layout, a, v",
    [(QWERTY, 30, 47), (AZERTY, 16, 47), (CYRILLIC, None, None)],
)
def test_find_key(layout: dict[int, str], a: int | None, v: int | None) -> None:
    def keysym_at(keycode: int) -> int:
        return ord(layout.get(keycode, "\0"))

    assert find_key("a", keysym_at) == a
    assert find_key("v", keysym_at) == v
