import json
from typing import Dict, Any
import os
import sys


def get_resource_path(relative_path: str) -> str:
    """
    Get the absolute path to a resource.
    Works for both development and PyInstaller executables.
    """
    if hasattr(sys, "_MEIPASS"):
        # PyInstaller's temporary folder
        base_path = sys._MEIPASS
    else:
        # Normal execution
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def load_data(filename: str) -> Dict[str, Any]:
    """
    Load JSON data from the given filename.
    If the file does not exist, create an empty JSON object.
    """
    path = get_resource_path(filename)
    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        # Create an empty JSON file if it doesn't exist
        with open(path, "w+", encoding="utf-8") as file:
            file.write("{}")
        data = {}
    return data


def dump_data(data: dict, filename: str) -> None:
    """
    Save the given data to a JSON file.
    """
    path = get_resource_path(filename)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)
