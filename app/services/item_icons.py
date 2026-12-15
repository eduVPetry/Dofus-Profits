"""The items' pictures, from the API, each downloaded the first time it is shown and kept on disk
(``data/icons/<picture id>.png``).

All of them would be about 8,300 downloads (some 45 MB): too many to fetch at once from a free API,
for pictures the player mostly never sees. A picture is known by its own id (``GameItems.icon``),
not the item's: several items may share one.
"""

from __future__ import annotations

from pathlib import Path

import requests

from ..models.io_utils import DataFileWriteError, atomic_write
from ..models.path_utils import get_icons_dir
from .game_api import API

SIZE = 64  # the API's small pictures, in pixels; it also has 128
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_BYTES = 1 << 20  # a picture is a few KB: anything near this is not one
TIMEOUT_SECONDS = 10


class IconError(Exception):
    """A picture could not be downloaded, or what came is not one; nothing was written."""


def icon_url(icon: int) -> str:
    """The address of the picture ``icon`` in the API."""
    return f"{API}/img/item/{icon}-{SIZE}.png"


def icon_path(icon: int) -> Path:
    """Where the picture ``icon`` is kept, downloaded or not."""
    return get_icons_dir() / f"{icon}.png"


def cached_icon(icon: int) -> Path | None:
    """The picture ``icon`` already downloaded; None when it is not."""
    path = icon_path(icon)
    return path if path.is_file() else None


def download_icon(session: requests.Session, icon: int) -> Path:
    """Download the picture ``icon`` and keep it; raises ``IconError`` when it cannot."""
    try:
        response = session.get(icon_url(icon), timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise IconError(str(exc)) from exc
    content = response.content
    if response.status_code != 200 or not content.startswith(PNG_SIGNATURE) or len(content) > MAX_BYTES:
        raise IconError(f"not a picture (HTTP {response.status_code}, {len(content)} bytes)")
    path = icon_path(icon)
    try:
        atomic_write(path, content)
    except DataFileWriteError as exc:
        raise IconError(str(exc)) from exc
    return path
