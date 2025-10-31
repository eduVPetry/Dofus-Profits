import json
from typing import Any

from src.path_utils import get_absolute_path


def load_data(filename: str) -> dict[str, Any]:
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


def dump_data(data: dict[str, Any], filename: str) -> None:
    """
    Save the given data to a JSON file.
    """
    path = get_absolute_path(filename)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)
