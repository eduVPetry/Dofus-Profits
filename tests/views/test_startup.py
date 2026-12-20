"""The program's start: one window at a time, with the program's icon."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from app.views.startup import program_icon
from app.views.window_lock import lock_single_window


def test_a_second_window_does_not_get_the_lock_until_the_first_lets_it_go(tmp_path: Path) -> None:
    path = tmp_path / "dofus-profits.lock"
    first = lock_single_window(path)
    assert first is not None
    assert lock_single_window(path) is None  # the first window still holds it
    first.unlock()  # what closing it does
    assert lock_single_window(path) is not None


def test_the_program_icon_is_found_and_read(qt: QApplication) -> None:
    icon = program_icon()
    assert not icon.isNull()
    assert icon.availableSizes()[0].width() == 256
