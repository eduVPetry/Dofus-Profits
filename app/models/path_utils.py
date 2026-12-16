"""Where the application keeps its data.

Everything lives under one *data root* with the repository layout:

    <root>/data/game/items.<language>.json, recipes/<profession>.json   (the catalogue and recipes, by item id)
    <root>/data/icons/<picture id>.png   (the items' pictures, each downloaded the first time it is shown)
    <root>/data/prices/<server>/<profession>.json, resources.json   (the prices, by item id)
    <root>/config/local.yaml, state.yaml

Run from the source code, the root is the repository that contains this code, found from the code's
own location, so the program behaves the same whichever directory it is started from. The package
given to players keeps it in a folder of the player's own instead (``user_data_dir``): an update
replaces the package's folder, which may not be writable either. The shared settings,
``config/config.yaml``, always come with the program, so that an update brings its own.

Setting the environment variable ``DOFUS_PROFITS_DATA`` to a directory with the same layout,
``config/config.yaml`` included, uses that directory instead. Nothing is moved or copied
automatically.
"""

import os
import sys
from pathlib import Path

from .languages import LANGUAGES

DATA_ROOT_ENV = "DOFUS_PROFITS_DATA"
# app/models/path_utils.py -> the repository; in the package, the folder its files are bundled in
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
# The window's icons (app/views/icons.py), and those its stylesheet draws (app/views/theme.py)
ICONS_DIR = REPOSITORY_ROOT / "app" / "icons"
# The program's icon: the window's, its dialogs' and the application menu's (part of the code, not the data)
PROGRAM_ICON = ICONS_DIR / "icon.png"
# The arrows of the window's boxes and level fields (app/views/theme.py)
CHEVRONS = {way: ICONS_DIR / f"chevron-{way}.svg" for way in ("down", "up")}
# The fonts the window is set in (app/views/theme.py), part of the code too
FONTS_DIR = REPOSITORY_ROOT / "app" / "fonts"


# The player's folder for the package's data. Not the package's own name, DofusProfits: a player who
# unpacks it beside this folder would lose the data when replacing the package
USER_DATA_FOLDER = "dofus-profits"


def user_data_dir() -> Path:
    """The player's own folder for the package's data: in ``%LOCALAPPDATA%`` on Windows, elsewhere in
    ``$XDG_DATA_HOME`` (by default ``~/.local/share``)."""
    if sys.platform == "win32":
        base, default = os.environ.get("LOCALAPPDATA") or "", Path("AppData", "Local")
    else:
        base, default = os.environ.get("XDG_DATA_HOME") or "", Path(".local", "share")
    return (Path(base) if os.path.isabs(base) else Path.home() / default) / USER_DATA_FOLDER


def _chosen_root() -> Path | None:
    """The folder ``DOFUS_PROFITS_DATA`` names, or None when it is not set."""
    override = os.environ.get(DATA_ROOT_ENV)
    return Path(override).expanduser().resolve() if override else None


def data_root() -> Path:
    """The folder holding the player's data/ and config/: ``DOFUS_PROFITS_DATA`` when set, else the
    player's own folder in the package, or the repository when run from the source code."""
    packaged = getattr(sys, "frozen", False)  # set by PyInstaller
    return _chosen_root() or (user_data_dir() if packaged else REPOSITORY_ROOT)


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


def get_icons_dir() -> Path:
    """The folder holding the items' pictures downloaded so far, each by its picture's id."""
    return get_absolute_path(DATA_DIR / "icons")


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
    """Shared settings (tracked in git): the program's own, or those in ``DOFUS_PROFITS_DATA`` when set."""
    return (_chosen_root() or REPOSITORY_ROOT) / "config" / "config.yaml"


def get_local_config_path() -> Path:
    """Per-user settings written by the user (git-ignored): the ntfy topic for notifications."""
    return get_absolute_path(Path("config/local.yaml"))


def get_state_path() -> Path:
    """Per-user state written by the program (git-ignored): last API refresh."""
    return get_absolute_path(Path("config/state.yaml"))
