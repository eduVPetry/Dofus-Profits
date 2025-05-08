import os
import sys


def get_resource_path(relative_path):
    """Get the absolute path to a resource, works for both development and PyInstaller executables."""
    if hasattr(sys, '_MEIPASS'):
        # PyInstaller temporary folder
        base_path = sys._MEIPASS
    else:
        # Running from source
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def get_base_dir():
    """Returns the base directory of the project."""
    if hasattr(sys, '_MEIPASS'):
        # PyInstaller's base directory
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_profession_filename(server: str, profession: str) -> str:
    return get_resource_path(f"src/servers/{server}/{profession}.json")


def get_recipes_filename(profession: str) -> str:
    return get_resource_path(f"src/recipes/{profession}.json")


def get_resources_filename(server: str) -> str:
    return get_resource_path(f"src/servers/{server}/recursos.json")
