"""Where the application keeps its data (PER-05, D-4).

Everything lives under one *data root* with the repository layout:

    <root>/app/servers/<server>/<profession>.json, recursos.json
    <root>/app/recipes/<profession>.json
    <root>/app/game_data/*.csv
    <root>/config/config.yaml, local.yaml, state.yaml

The root is the repository that contains this code, found from the code's own
location, so the program behaves the same whichever directory it is started
from. Setting the environment variable ``DOFUS_PROFITS_DATA`` to a directory
with the same layout uses that directory instead. Nothing is moved or copied
automatically.
"""

import os
from pathlib import Path

DATA_ROOT_ENV = "DOFUS_PROFITS_DATA"
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]  # app/models/path_utils.py -> the repository


def data_root() -> Path:
    override = os.environ.get(DATA_ROOT_ENV)
    return Path(override).expanduser().resolve() if override else REPOSITORY_ROOT


def get_absolute_path(relative: Path) -> Path:
    """Absolute path of a file given relative to the data root."""
    return data_root() / relative


def get_profession_path(server: str, profession: str) -> Path:
    return get_absolute_path(Path(f"app/servers/{server}/{profession}.json"))


def get_recipes_path(profession: str) -> Path:
    return get_absolute_path(Path(f"app/recipes/{profession}.json"))


def get_resources_path(server: str) -> Path:
    return get_absolute_path(Path(f"app/servers/{server}/recursos.json"))


def get_recipes_dir() -> Path:
    return get_absolute_path(Path("app/recipes"))


def get_game_data_dir() -> Path:
    return get_absolute_path(Path("app/game_data"))


def get_game_data_equipment_path() -> Path:
    return get_game_data_dir() / "equipments.csv"


def get_game_data_resources_path() -> Path:
    return get_game_data_dir() / "resources.csv"


def get_game_data_consumables_path() -> Path:
    return get_game_data_dir() / "consumables.csv"


def get_config_path() -> Path:
    """Shared settings (tracked in git)."""
    return get_absolute_path(Path("config/config.yaml"))


def get_local_config_path() -> Path:
    """Per-user settings written by the user (git-ignored): e-mail addresses."""
    return get_absolute_path(Path("config/local.yaml"))


def get_state_path() -> Path:
    """Per-user state written by the program (git-ignored): last API refresh."""
    return get_absolute_path(Path("config/state.yaml"))
