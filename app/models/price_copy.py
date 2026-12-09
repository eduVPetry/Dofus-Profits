"""The copy of a server's prices from the old files, keyed by item name (``data/servers/<server>/``),
to new ones keyed by the game's item id (``data/prices/<server>/``).

The old files are only read: never changed, moved or deleted. Each saved name is copied to the one
item it means:
- an item's price, to the item of that name the profession crafts;
- a resource's price, to the item of that name some recipe uses as an ingredient.

When no item of the name fits that way, any item of the name will do, if there is only one. A name
still matching several items, or none, is not copied but listed, so the player knows which prices
to read or type again; the old file keeps them.

A server is copied into a temporary folder that takes its place only once complete, so a copy
stopped halfway never leaves a server half copied.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import NamedTuple, cast

from .dofus_types import IdRecipeEntry, ItemEntry, ItemId, ResourceEntry
from .game_items import GameItems
from .game_recipes import every_ingredient, read_recipes_by_id
from .i18n import _
from .io_utils import load_items, load_resources, save_by_id
from .path_utils import (
    LEGACY_RESOURCES_FILE,
    RESOURCES_FILE,
    get_prices_dir,
    get_servers_dir,
    legacy_profession_file,
)
from .professions import LEGACY_PROFESSION_NAMES

# Stored by older versions and never read (always computed from the current prices): not copied
UNUSED_ITEM_FIELDS = ("craft_cost", "profit", "roi")


class CopyError(Exception):
    """The copy cannot be made: nothing was written."""


class LeftOut(NamedTuple):
    """A saved price not copied: the old file it is in, its name, and how many items have that name
    (0: none in the catalogue; 2 or more: it cannot be told which one)."""

    file: str
    name: str
    matches: int


@dataclass
class ServerCopy:
    """A server's prices by item id, and the names left out."""

    items: dict[str, dict[ItemId, ItemEntry]] = field(default_factory=dict)  # profession -> its prices
    resources: dict[ItemId, ResourceEntry] = field(default_factory=dict)
    left_out: list[LeftOut] = field(default_factory=list)


def _the_one(name: str, preferred: Iterable[ItemId], catalogue: GameItems) -> tuple[ItemId | None, int]:
    """The item ``name`` means: the only one among ``preferred`` with that name, else the only one
    in the catalogue. Returns it (or None) and how many items matched where it was looked for."""
    candidates = sorted({item_id for item_id in preferred if item_id in catalogue and catalogue.name(item_id) == name})
    if not candidates:
        candidates = catalogue.ids_named(name)
    return (candidates[0] if len(candidates) == 1 else None), len(candidates)


def match_prices(
    old_items: Mapping[str, Mapping[str, ItemEntry]],
    old_resources: Mapping[str, ResourceEntry],
    catalogue: GameItems,
    recipes: Mapping[str, Mapping[ItemId, IdRecipeEntry]],
) -> ServerCopy:
    """The old prices (profession -> name -> record, and name -> record) by item id. Each record is
    copied as it is (price, time, suspicious mark), but for the fields no version reads any more."""
    copy = ServerCopy()
    for profession, prices in sorted(old_items.items()):
        crafted = recipes.get(profession, {}).keys()
        copied: dict[ItemId, ItemEntry] = {}
        for name, entry in prices.items():
            item_id, matches = _the_one(name, crafted, catalogue)
            if item_id is None:
                copy.left_out.append(LeftOut(legacy_profession_file(profession), name, matches))
                continue
            copied[item_id] = cast(ItemEntry, {k: v for k, v in entry.items() if k not in UNUSED_ITEM_FIELDS})
        copy.items[profession] = copied

    ingredients = every_ingredient(recipes)
    for name, resource in old_resources.items():
        item_id, matches = _the_one(name, ingredients, catalogue)
        if item_id is None:
            copy.left_out.append(LeftOut(LEGACY_RESOURCES_FILE, name, matches))
        else:
            copy.resources[item_id] = resource
    return copy


def servers_to_copy() -> list[str]:
    """The servers with prices in the old form and none in the new one yet, by name."""
    old = get_servers_dir()
    if not old.is_dir():
        return []
    return sorted(
        server.name
        for server in old.iterdir()
        if server.is_dir() and any(server.glob("*.json")) and not (get_prices_dir() / server.name).exists()
    )


def read_old_prices(server: str) -> tuple[dict[str, dict[str, ItemEntry]], dict[str, ResourceEntry]]:
    """A server's prices in the old form: profession -> name -> record, and the resources'. The old
    files have the professions' Portuguese names; the professions are given by their current ones."""
    folder = get_servers_dir() / server
    items = {
        LEGACY_PROFESSION_NAMES.get(path.stem, path.stem): load_items(path)
        for path in sorted(folder.glob("*.json"))
        if path.name != LEGACY_RESOURCES_FILE
    }
    return items, load_resources(folder / LEGACY_RESOURCES_FILE)


def copy_server(server: str, catalogue: GameItems) -> list[LeftOut]:
    """Copy a server's old prices to the new form, and return the names left out.

    Raises ``CopyError`` when the catalogue by id is empty (not downloaded yet) or the server was
    already copied, and ``DataFileError`` when an old file cannot be read: nothing is written then.
    """
    if not len(catalogue):
        raise CopyError(_("the catalogue by id has not been downloaded yet"))
    final = get_prices_dir() / server
    if final.exists():
        raise CopyError(_("the prices of {server} were already copied: {path}").format(server=server, path=final))
    old_items, old_resources = read_old_prices(server)
    copy = match_prices(old_items, old_resources, catalogue, read_recipes_by_id())

    partial = get_prices_dir() / f".{server}.partial"  # this copy's own work folder, never the player's data
    for stopped in (partial, get_prices_dir() / f".{server}.parcial"):  # the latter: as older versions named it
        if stopped.exists():
            shutil.rmtree(stopped)  # a copy stopped halfway before: started again from the old files
    partial.mkdir(parents=True)
    for profession, prices in copy.items.items():
        save_by_id(prices, partial / f"{profession}.json")
    save_by_id(copy.resources, partial / RESOURCES_FILE)
    os.replace(partial, final)
    return copy.left_out
