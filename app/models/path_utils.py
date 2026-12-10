"""Where the application keeps its data.

Everything lives under one *data root* with the repository layout:

    <root>/data/game/items.<language>.json, recipes/<profession>.json   (the catalogue and recipes, by item id)
    <root>/data/prices/<server>/<profession>.json, resources.json   (the prices, by item id)
    <root>/config/config.yaml, local.yaml, state.yaml

The root is the repository that contains this code, found from the code's own
location, so the program behaves the same whichever directory it is started
from. Setting the environment variable ``DOFUS_PROFITS_DATA`` to a directory
with the same layout uses that directory instead. Nothing is moved or copied
automatically.
"""

import os
from pathlib import Path

from .languages import LANGUAGES

DATA_ROOT_ENV = "DOFUS_PROFITS_DATA"
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]  # app/models/path_utils.py -> the repository
# The program's icon: the window's, its dialogs' and the application menu's (part of the code, not the data)
PROGRAM_ICON = REPOSITORY_ROOT / "app" / "icons" / "icon.png"


def data_root() -> Path:
    """The folder holding data/ and config/: ``DOFUS_PROFITS_DATA`` when set, else the repository."""
    override = os.environ.get(DATA_ROOT_ENV)
    return Path(override).expanduser().resolve() if override else REPOSITORY_ROOT


DATA_DIR = Path("data")
RESOURCES_FILE = "resources.json"  # a server's resource prices, beside its professions' files


def get_absolute_path(relative: Path) -> Path:
    """Absolute path of a file given relative to the data root."""
    return data_root() / relative


def get_game_dir() -> Path:
    """The folder holding the game's catalogue and recipes keyed by item id."""
    return get_absolute_path(DATA_DIR / "game")


def get_game_items_path(language: str) -> Path:
    """The game's catalogue by item id in ``language`` (``items.<language>.json``): names, markets,
    levels and types."""
    if language not in LANGUAGES:
        raise ValueError(f"unknown game language: {language!r}")
    return get_game_dir() / f"items.{language}.json"


def get_game_recipes_dir() -> Path:
    """The folder holding every profession's recipes by item id."""
    return get_game_dir() / "recipes"


def get_game_recipes_path(profession: str) -> Path:
    """A profession's recipes by item id (shared by every server)."""
    return get_game_recipes_dir() / f"{profession}.json"


def get_prices_dir() -> Path:
    """The folder holding every server's prices keyed by item id."""
    return get_absolute_path(DATA_DIR / "prices")


def get_item_prices_path(server: str, profession: str) -> Path:
    """A profession's item prices on a server, by item id."""
    return get_prices_dir() / server / f"{profession}.json"


def get_resource_prices_path(server: str) -> Path:
    """A server's resource prices, by item id."""
    return get_prices_dir() / server / RESOURCES_FILE


def get_config_path() -> Path:
    """Shared settings (tracked in git)."""
    return get_absolute_path(Path("config/config.yaml"))


def get_local_config_path() -> Path:
    """Per-user settings written by the user (git-ignored): the ntfy topic for notifications."""
    return get_absolute_path(Path("config/local.yaml"))


def get_state_path() -> Path:
    """Per-user state written by the program (git-ignored): last API refresh."""
    return get_absolute_path(Path("config/state.yaml"))
