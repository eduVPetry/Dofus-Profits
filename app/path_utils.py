from pathlib import Path


def get_absolute_path(relative: Path) -> Path:
    """Return an absolute Path to a resource relative to the current working directory."""
    return Path.cwd() / relative


def get_profession_path(server: str, profession: str) -> Path:
    return get_absolute_path(Path(f"app/servers/{server}/{profession}.json"))


def get_recipes_path(profession: str) -> Path:
    return get_absolute_path(Path(f"app/recipes/{profession}.json"))


def get_resources_path(server: str) -> Path:
    return get_absolute_path(Path(f"app/servers/{server}/recursos.json"))


def get_game_data_equipment_path() -> Path:
    return get_absolute_path(Path("app/game_data/equipments.csv"))


def get_game_data_resources_path() -> Path:
    return get_absolute_path(Path("app/game_data/resources.csv"))


def get_game_data_consumables_path() -> Path:
    return get_absolute_path(Path("app/game_data/consumables.csv"))
