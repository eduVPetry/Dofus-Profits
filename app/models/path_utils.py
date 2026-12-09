"""Where the application keeps its data.

Everything lives under one *data root* with the repository layout:

    <root>/data/game/items.json, recipes/<profession>.json   (the catalogue and recipes, by item id)
    <root>/data/prices/<server>/<profession>.json, resources.json   (the prices, by item id)
    <root>/config/config.yaml, local.yaml, state.yaml

The old form, by item name, is never written: ``data/servers/`` is read only to convert a server's
prices at start, and ``data/recipes/`` and ``data/game_data/`` are no longer read at all.

The root is the repository that contains this code, found from the code's own
location, so the program behaves the same whichever directory it is started
from. Setting the environment variable ``DOFUS_PROFITS_DATA`` to a directory
with the same layout uses that directory instead. Nothing is moved or copied
automatically.

The data folders used to be inside the source package (``app/``), mixed with the code.
Data still there would not be seen, and the program would carry on as if it had none, so both interfaces
refuse to start until it is moved (``check_data_moved``).
"""

import os
from pathlib import Path

from .i18n import _
from .languages import GAME_LANGUAGES, ORIGINAL_GAME_LANGUAGE
from .professions import LEGACY_PROFESSION_NAMES

DATA_ROOT_ENV = "DOFUS_PROFITS_DATA"
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]  # app/models/path_utils.py -> the repository


def data_root() -> Path:
    """The folder holding data/ and config/: ``DOFUS_PROFITS_DATA`` when set, else the repository."""
    override = os.environ.get(DATA_ROOT_ENV)
    return Path(override).expanduser().resolve() if override else REPOSITORY_ROOT


DATA_DIR = Path("data")
OLD_DATA_DIR = Path("app")  # where the data folders were before they moved to data/
DATA_FOLDERS = ("servers", "recipes", "game_data")

RESOURCES_FILE = "resources.json"  # a server's resource prices, beside its professions' files
LEGACY_RESOURCES_FILE = "recursos.json"  # the same file, as older versions named it
_LEGACY_FILE_STEMS = {profession: legacy for legacy, profession in LEGACY_PROFESSION_NAMES.items()}


def legacy_profession_file(profession: str) -> str:
    """The name older versions gave a profession's file (``smith`` -> ``ferreiro.json``)."""
    return f"{_LEGACY_FILE_STEMS.get(profession, profession)}.json"


class DataLayoutError(Exception):
    """The data is not laid out as this version reads it, and the player must act before it starts."""


class DataNotMovedError(DataLayoutError):
    """Data is still in its old place (``app/``), where the program no longer looks."""

    def __init__(self, folders: list[Path]) -> None:
        self.folders = folders
        listed = "\n".join(f"  {folder}" for folder in folders)
        super().__init__(
            _(
                "The program's data now lives in the data/ folder (it was in app/ before), but there is "
                "still data in the old place:\n"
                "{folders}\n"
                "Move each of these folders to data/ (for example, app/servers to data/servers) and open "
                "the program again. No file was changed. If you like, make a backup first: python "
                "scripts/backup_data.py"
            ).format(folders=listed)
        )


def data_left_behind() -> list[Path]:
    """The old data folders (``app/servers``, …) that still hold a file."""
    old = data_root() / OLD_DATA_DIR
    return [old / name for name in DATA_FOLDERS if any(path.is_file() for path in (old / name).rglob("*"))]


def check_data_moved() -> None:
    """Refuse to start while data is left in the old folders. Run first by both interfaces."""
    left = data_left_behind()
    if left:
        raise DataNotMovedError(left)


def get_absolute_path(relative: Path) -> Path:
    """Absolute path of a file given relative to the data root."""
    return data_root() / relative


def get_profession_path(server: str, profession: str) -> Path:
    """A profession's item prices on a server, by item name (the old form, read only to convert them).
    Its file keeps the profession's old Portuguese name."""
    return get_absolute_path(DATA_DIR / "servers" / server / legacy_profession_file(profession))


def get_resources_path(server: str) -> Path:
    """A server's resource prices, by item name (the old form, read only to convert them)."""
    return get_absolute_path(DATA_DIR / "servers" / server / LEGACY_RESOURCES_FILE)


def get_game_dir() -> Path:
    """The folder holding the game's catalogue and recipes keyed by item id."""
    return get_absolute_path(DATA_DIR / "game")


def get_game_items_path(language: str = ORIGINAL_GAME_LANGUAGE) -> Path:
    """The game's catalogue by item id in ``language``: names, markets, levels and types. Portuguese,
    the original language, keeps the name it always had (``items.json``); the others are ``items.<language>.json``."""
    if language not in GAME_LANGUAGES:
        raise ValueError(f"unknown game language: {language!r}")
    return get_game_dir() / ("items.json" if language == ORIGINAL_GAME_LANGUAGE else f"items.{language}.json")


def get_game_recipes_dir() -> Path:
    """The folder holding every profession's recipes by item id."""
    return get_game_dir() / "recipes"


def get_game_recipes_path(profession: str) -> Path:
    """A profession's recipes by item id (shared by every server)."""
    return get_game_recipes_dir() / f"{profession}.json"


def get_servers_dir() -> Path:
    """The folder holding every server's prices keyed by item name (the old form)."""
    return get_absolute_path(DATA_DIR / "servers")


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
