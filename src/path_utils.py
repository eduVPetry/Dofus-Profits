import os
import sys


def get_resource_path(relative_path: str) -> str:
    """
    Get the absolute path to a resource.

    Args:
        relative_path: Relative path to the resource (e.g., "src/config/config.yaml").

    Returns:
        The absolute path to the resource on the current system.
    """
    base_path: str = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def get_profession_filename(server: str, profession: str) -> str:
    return get_resource_path(f"src/servers/{server}/{profession}.json")


def get_recipes_filename(profession: str) -> str:
    return get_resource_path(f"src/recipes/{profession}.json")


def get_resources_filename(server: str) -> str:
    return get_resource_path(f"src/servers/{server}/recursos.json")
