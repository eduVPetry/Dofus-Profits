import json
from pathlib import Path
from typing import Any, cast

from .dofus_types import EquipmentEntry, RecipeEntry, ResourceEntry
from .path_utils import get_absolute_path


def load_equipments(path: Path) -> dict[str, EquipmentEntry]:
    return cast(dict[str, EquipmentEntry], load_data(path))


def load_recipes(path: Path) -> dict[str, RecipeEntry]:
    return cast(dict[str, RecipeEntry], load_data(path))


def load_resources(path: Path) -> dict[str, ResourceEntry]:
    return cast(dict[str, ResourceEntry], load_data(path))


def load_data(filename: Path) -> dict[str, Any]:
    """
    Load JSON data from the given filename.
    If the file does not exist, create an empty JSON object.
    """
    path = get_absolute_path(filename)
    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        with open(path, "w+", encoding="utf-8") as file:
            file.write("{}")
        data = {}
    return data


def save_data(data: dict[str, Any], filename: Path) -> None:
    """
    Save the given data to a JSON file.
    """
    path = get_absolute_path(filename)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)
