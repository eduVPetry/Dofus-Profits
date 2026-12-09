"""The switch of the saved prices to the game's item ids, at start, shared by the terminal and the window.

Prices used to be saved by item name (``data/servers/``). A name may be shared by several items,
and it changes with the game's language, so prices are now saved by the game's item id
(``data/prices/``). A server whose prices are still saved by name is converted at start, once the
player agrees:

1. every old file is read first: a damaged one stops the conversion before anything is done, so no
   server is copied without the others (the list of what was left out would be lost);
2. the data is backed up (as ``scripts/backup_data.py`` does), before anything changes;
3. when the Portuguese catalogue by item id (the language the old files' names are in) was never
   downloaded, it is downloaded now with the recipes: only the game's API gives the ids. Without
   the internet nothing is copied, and the next start asks again;
4. each server's prices are copied (``app/models/price_copy.py``). The old files are never changed
   or deleted; a price whose name matches several items, or none, is not copied but listed.

Answering no changes nothing; the program cannot go on without the prices, so it closes and asks
again at the next start. Each interface words the question and the outcome itself.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..models import backup
from ..models.config import Config
from ..models.game_items import GameItems
from ..models.languages import ORIGINAL_GAME_LANGUAGE
from ..models.price_copy import LeftOut, copy_server, read_old_prices, servers_to_copy
from ..services.game_api import ApiError
from .recipes import catalogue_downloaded, update_recipes


@dataclass(frozen=True)
class Conversion:
    """What converting the prices involves."""

    servers: list[str]  # the servers whose prices are still saved by name
    download: bool  # the catalogue by item id was never downloaded: the internet is needed once


@dataclass(frozen=True)
class Converted:
    """How the conversion went: where the backup is, and each server's prices left out of the copy."""

    backup: Path
    left_out: dict[str, list[LeftOut]]  # by server, in the order the servers were copied


class NeedsInternet(Exception):
    """The catalogue by item id could not be downloaded, so nothing was copied."""

    def __init__(self, error: ApiError) -> None:
        super().__init__(str(error))
        self.error = error


def conversion_needed() -> Conversion | None:
    """What has to be converted before the program can start; None when nothing does."""
    servers = servers_to_copy()
    if not servers:
        return None
    return Conversion(servers=servers, download=not catalogue_downloaded(ORIGINAL_GAME_LANGUAGE))


def convert(config: Config, conversion: Conversion, download: Callable[[], None]) -> Converted:
    """Check that every old file can be read, back up the data, download the catalogue by item id if
    it never was, then copy each server's prices. ``download`` is the recipe download
    (``download_from_api``, or a test's).

    Raises ``DataFileError`` when an old file is damaged (nothing done); ``BackupError`` when the
    backup cannot be made (nothing changed); ``NeedsInternet`` when the download fails (the backup
    was made, nothing copied); ``CopyError`` when a server cannot be copied (the servers before it
    stay copied, the rest are asked again next time).
    """
    for server in conversion.servers:
        read_old_prices(server)  # a damaged file is found before any server is copied
    folder, _ = backup.backup_now()
    if conversion.download:
        error = update_recipes(config, download)
        if error is not None:
            raise NeedsInternet(error)
    catalogue = GameItems.load(ORIGINAL_GAME_LANGUAGE)  # the old files name the items in Portuguese
    return Converted(folder, {server: copy_server(server, catalogue) for server in conversion.servers})
