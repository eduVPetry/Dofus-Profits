import csv
import json
from pathlib import Path
from typing import Any, cast

from .dofus_types import ItemEntry, RecipeEntry, ResourceEntry


# ------------ JSON ------------
def load_items(path: Path) -> dict[str, ItemEntry]:
    return cast(dict[str, ItemEntry], load_data(path))


def load_recipes(path: Path) -> dict[str, RecipeEntry]:
    return cast(dict[str, RecipeEntry], load_data(path))


def load_resources(path: Path) -> dict[str, ResourceEntry]:
    return cast(dict[str, ResourceEntry], load_data(path))


def load_data(filename: Path) -> dict[str, Any]:
    """
    Load JSON data from the given filename.
    If the file does not exist, create an empty JSON object.
    """
    filename = Path(filename)
    if not filename.exists():
        filename.parent.mkdir(parents=True, exist_ok=True)
        with filename.open("w", encoding="utf-8") as f:
            json.dump({}, f, ensure_ascii=False, indent=4)
        return {}

    try:
        with filename.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        # If file is unreadable or contains invalid JSON, return empty dict.
        return {}


def save_data(data: dict[str, Any], filename: Path) -> None:
    """
    Save the given data to a JSON file.
    """
    filename = Path(filename)
    filename.parent.mkdir(parents=True, exist_ok=True)
    with open(filename, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)


# ------------ CSV ------------
def load_csv_data(filename: Path) -> list[str]:
    """
    Load CSV data from the given filename as a list of strings.
    If the file does not exist, create an empty CSV and return [].
    """
    if not filename.exists():
        filename.parent.mkdir(parents=True, exist_ok=True)
        filename.write_text("", encoding="utf-8")
        return []

    with open(filename, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        # Assuming a single column CSV with header (e.g., "name")
        fieldnames = reader.fieldnames
        if not fieldnames:
            return []

        column = fieldnames[0]
        return [row[column] for row in reader if row.get(column)]


def save_csv_data(items: list[dict[str, Any]], filename: Path, *, fields: list[str] | None = None) -> None:
    if not items:
        print(f"No data to write for {filename}")
        return

    filename = Path(filename)
    filename.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = fields or list(items[0].keys())

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for item in items:
            writer.writerow({k: item.get(k, "") for k in fieldnames})
