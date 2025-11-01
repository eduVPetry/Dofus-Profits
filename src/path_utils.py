from pathlib import Path


def get_absolute_path(relative: Path) -> Path:
    """Return an absolute Path to a resource relative to the current working directory."""
    return Path.cwd() / relative


def get_profession_path(server: str, profession: str) -> Path:
    return get_absolute_path(Path(f"src/servers/{server}/{profession}.json"))


def get_recipes_path(profession: str) -> Path:
    return get_absolute_path(Path(f"src/recipes/{profession}.json"))


def get_resources_path(server: str) -> Path:
    return get_absolute_path(Path(f"src/servers/{server}/recursos.json"))
