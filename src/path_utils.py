from pathlib import Path


def get_absolute_path(relative_path: str) -> Path:
    """
    Return the absolute Path to a resource on the current system.

    Example:
        >>> get_absolute_path("src/config/config.yaml")
        PosixPath('/home/user/project/src/config/config.yaml')
    """
    return Path(".").resolve() / relative_path


def get_profession_filename(server: str, profession: str) -> str:
    return get_absolute_path(f"src/servers/{server}/{profession}.json")


def get_recipes_filename(profession: str) -> str:
    return get_absolute_path(f"src/recipes/{profession}.json")


def get_resources_filename(server: str) -> str:
    return get_absolute_path(f"src/servers/{server}/recursos.json")
