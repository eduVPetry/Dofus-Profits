"""The items' pictures the window shows, each downloaded in the background the first time the player
points at its item (``services/item_icons``), then kept on disk.

One loader serves every table (``icon_loader``): a picture is asked for once per run, whether it
comes or not, so an API that is down is not asked again at each pointing. Offline, the tooltips
show without their pictures.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from pathlib import Path

import requests
from PySide6.QtCore import QObject, Signal

from ..models.path_utils import get_icons_dir
from ..services.game_api import make_session
from ..services.item_icons import IconError, download_icon

log = logging.getLogger(__name__)

type Download = Callable[[requests.Session, int], Path]


class IconLoader(QObject):
    """Downloads pictures one at a time in a thread of its own, saying in the window's thread
    (``ready``) when each has come."""

    ready = Signal(int)  # the picture's id, once it is on disk

    def __init__(
        self, download: Download = download_icon, session: Callable[[], requests.Session] = make_session
    ) -> None:
        super().__init__()
        self._download, self._session = download, session
        self._asked: set[int] = set()  # this run: waiting, come or failed
        self._waiting: queue.SimpleQueue[int] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._present: dict[int, Path] = {}  # the pictures on disk, read once: a lookup per row is then free
        folder = get_icons_dir()
        if folder.is_dir():
            for path in folder.glob("*.png"):
                if path.stem.isdigit():
                    self._present[int(path.stem)] = path

    def path(self, icon: int) -> Path | None:
        """The picture ``icon`` on disk; None until it has been downloaded."""
        return self._present.get(icon)

    def ask(self, icon: int) -> None:
        """Download the picture ``icon`` unless it is on disk or was asked for already this run;
        ``ready`` says when it has come."""
        if icon in self._present or icon in self._asked:
            return
        self._asked.add(icon)
        self._waiting.put(icon)
        if self._thread is None:
            # A daemon: a download under way never keeps the program from closing
            self._thread = threading.Thread(target=self._work, name="item-icons", daemon=True)
            self._thread.start()

    def _work(self) -> None:
        """Download the pictures asked for, one after another, for as long as the program runs."""
        session = self._session()
        while True:
            icon = self._waiting.get()
            try:
                path = self._download(session, icon)
            except IconError as error:
                log.info("item picture %s not downloaded: %s", icon, error)
                continue
            self._present[icon] = path
            self.ready.emit(icon)  # queued to the window's thread, where the loader lives


_loader: IconLoader | None = None


def icon_loader() -> IconLoader:
    """The loader every table shares, made the first time it is needed (in the window's thread)."""
    global _loader
    if _loader is None:
        _loader = IconLoader()
    return _loader


def reset_icon_loader(loader: IconLoader | None = None) -> None:
    """Replace the shared loader (tests give their own; None makes a new one when next needed)."""
    global _loader
    _loader = loader
