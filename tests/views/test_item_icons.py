"""The items' pictures in the window: each asked for once a run, by one loader that every table shares."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import requests
from PySide6.QtWidgets import QApplication

from app.models.path_utils import get_icons_dir
from app.services.item_icons import PNG_SIGNATURE, IconError, icon_path
from app.views.item_icons import IconLoader, icon_loader, reset_icon_loader

PICTURE = PNG_SIGNATURE + b"rest of the picture"


def _keeper(asked: list[int], fail: frozenset[int] = frozenset()) -> Callable[[requests.Session, int], Path]:
    """A download that writes the picture, or fails for the ids in ``fail``; it notes each id asked."""

    def download(session: requests.Session, icon: int) -> Path:
        asked.append(icon)
        if icon in fail:
            raise IconError("offline")
        path = icon_path(icon)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PICTURE)
        return path

    return download


def _wait_for(qt: QApplication, done: Callable[[], bool]) -> None:
    """Let the loader's thread and the window's events run until ``done``."""
    deadline = time.monotonic() + 5
    while not done() and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.005)
    assert done()


def test_each_picture_is_asked_for_once_a_run_whether_it_comes_or_not(qt: QApplication) -> None:
    asked: list[int] = []
    loader = IconLoader(_keeper(asked, fail=frozenset({2})), session=requests.Session)
    came: list[int] = []
    loader.ready.connect(came.append)

    for icon in (1, 2, 1, 2, 3):
        loader.ask(icon)
    _wait_for(qt, lambda: came == [1, 3] and len(asked) == 3)

    assert asked == [1, 2, 3]  # 2 failed: not asked again at each pointing
    assert loader.path(1) == icon_path(1) and loader.path(2) is None
    loader.ask(1)
    loader.ask(2)
    qt.processEvents()
    assert asked == [1, 2, 3]


def test_the_pictures_on_disk_are_known_without_a_download(qt: QApplication) -> None:
    get_icons_dir().mkdir(parents=True)
    icon_path(5).write_bytes(PICTURE)
    (get_icons_dir() / "not-a-picture-id.png").write_bytes(PICTURE)
    asked: list[int] = []

    loader = IconLoader(_keeper(asked), session=requests.Session)
    loader.ask(5)

    assert loader.path(5) == icon_path(5) and asked == []


def test_every_table_shares_one_loader(qt: QApplication) -> None:
    assert icon_loader() is icon_loader()
    first = icon_loader()
    reset_icon_loader()
    assert icon_loader() is not first
