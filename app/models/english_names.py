"""The data files under their English names.

Older versions named the professions and the markets in Portuguese, in the data files and in their
names: ``data/prices/<server>/ferreiro.json`` and ``recursos.json``, ``data/game/recipes/ferreiro.json``,
and ``"market": "recursos"`` in the catalogue. Both interfaces call ``rename_to_english`` at start,
before anything is read: each such file is renamed (``smith.json``, ``resources.json``), and each
catalogue has its markets rewritten. Nothing else in a file changes, so this needs no backup.

The files by item name (``data/servers/``) are left as they are: they are only read, to convert
them, and keep their old names (``path_utils.legacy_profession_file``).

When a file is found under both names (an older version ran after this one), neither is touched,
and the program does not start: ``NamesConflictError`` names both.
"""

import json
import os
from pathlib import Path

from .dofus_types import LEGACY_MARKET_NAMES
from .i18n import _
from .io_utils import load_data, save_data
from .languages import GAME_LANGUAGES
from .path_utils import (
    LEGACY_RESOURCES_FILE,
    RESOURCES_FILE,
    DataLayoutError,
    get_game_items_path,
    get_game_recipes_dir,
    get_prices_dir,
)
from .professions import LEGACY_PROFESSION_NAMES

# Each old file name -> its English one, in a server's price folder and in the recipes folder
_RENAMES = {f"{legacy}.json": f"{profession}.json" for legacy, profession in LEGACY_PROFESSION_NAMES.items()}
_PRICE_RENAMES = {**_RENAMES, LEGACY_RESOURCES_FILE: RESOURCES_FILE}


class NamesConflictError(DataLayoutError):
    """A data file is there under its old name and its new one: which to keep is the player's choice."""

    def __init__(self, pairs: list[tuple[Path, Path]]) -> None:
        self.pairs = pairs
        listed = "\n".join(f"  {old}\n  {new}" for old, new in pairs)
        super().__init__(
            _(
                "Some data files exist under both their old name and their new one:\n"
                "{files}\n"
                "An older version of the program was opened after this one. Keep one file of each pair (the "
                "most recent) and delete the other, then open the program again. No file was changed."
            ).format(files=listed)
        )


def _renames_in(folder: Path, renames: dict[str, str]) -> list[tuple[Path, Path]]:
    """The files of ``folder`` that have an old name, each with its new path."""
    if not folder.is_dir():
        return []
    return [(folder / old, folder / new) for old, new in sorted(renames.items()) if (folder / old).is_file()]


def _pending_renames() -> list[tuple[Path, Path]]:
    """Every data file with an old name, each with its new path."""
    pairs = _renames_in(get_game_recipes_dir(), _RENAMES)
    prices = get_prices_dir()
    if prices.is_dir():
        for server in sorted(prices.iterdir()):
            if server.is_dir() and not server.name.startswith("."):  # not a copy's work folder
                pairs += _renames_in(server, _PRICE_RENAMES)
    return pairs


def _has_old_markets(path: Path) -> bool:
    """True when the catalogue at ``path`` may name a market in Portuguese. Only its text is searched,
    so a catalogue already renamed is not parsed again at every start."""
    text = path.read_text(encoding="utf-8")
    return any(json.dumps(old, ensure_ascii=ascii) in text for old in LEGACY_MARKET_NAMES for ascii in (True, False))


def _rename_markets(path: Path) -> None:
    """Rewrite the catalogue at ``path`` with the markets' English names; nothing else changes."""
    catalogue = load_data(path)
    changed = False
    for entry in catalogue.values():
        if isinstance(entry, dict) and entry.get("market") in LEGACY_MARKET_NAMES:
            entry["market"] = LEGACY_MARKET_NAMES[entry["market"]]
            changed = True
    if changed:
        save_data(catalogue, path)


def rename_to_english() -> None:
    """Give the data files their English names, and the catalogues their English market names.

    Raises ``NamesConflictError``, having changed nothing, when a file is there under both names,
    and ``DataFileError`` when a catalogue to rewrite cannot be read.
    """
    pairs = _pending_renames()
    conflicts = [(old, new) for old, new in pairs if new.exists()]
    if conflicts:
        raise NamesConflictError(conflicts)
    for old, new in pairs:
        os.replace(old, new)
    for language in GAME_LANGUAGES:
        path = get_game_items_path(language)
        if path.is_file() and _has_old_markets(path):
            _rename_markets(path)
