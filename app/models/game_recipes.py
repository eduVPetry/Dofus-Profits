"""Every profession's recipes by item id (``data/game/recipes/``), as downloaded: what is needed
beyond one profession to tell which item a name means, since a name may be shared by several."""

from __future__ import annotations

from collections.abc import Mapping

from .dofus_types import IdRecipeEntry, ItemId
from .io_utils import load_game_recipes
from .path_utils import get_game_recipes_dir


def read_recipes_by_id() -> dict[str, dict[ItemId, IdRecipeEntry]]:
    """Every profession's recipes by item id, as downloaded."""
    return {path.stem: load_game_recipes(path) for path in sorted(get_game_recipes_dir().glob("*.json"))}


def every_ingredient(recipes: Mapping[str, Mapping[ItemId, IdRecipeEntry]] | None = None) -> set[ItemId]:
    """The items some recipe uses as an ingredient: what a resource's name means first. Read from
    the downloaded recipes unless ``recipes`` is given."""
    if recipes is None:
        recipes = read_recipes_by_id()
    return {ingredient for by_id in recipes.values() for entry in by_id.values() for ingredient in entry["recipe"]}
