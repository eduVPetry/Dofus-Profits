"""The recipe update from the game's API at start, shared by the terminal and the window.

The recipes and the catalogue (``app/services/game_api.py``) are downloaded again when the last
download is older than ``thresholds.api_update_hours``, or when the catalogue by item id was never
downloaded (older versions did not download it, and the program now works by item id). When the API
cannot be reached, the local files are kept and used, and the time of the last download is left as
it was, so the next start tries again. Each interface words the outcome itself.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import clock
from ..models.config import Config, save_state
from ..models.path_utils import get_game_items_path
from ..models.pricing import is_fresh
from ..services.game_api import ApiError


def catalogue_downloaded() -> bool:
    """True once the catalogue by item id was downloaded: the program cannot work without it."""
    return get_game_items_path().exists()


def recipes_outdated(config: Config) -> bool:
    """True when the recipes or the catalogue by item id were never downloaded, or longer ago than
    the threshold."""
    if not catalogue_downloaded():
        return True
    return not is_fresh(config.last_api_update, config.thresholds.api_update_hours, clock.now())


def update_recipes(config: Config, download: Callable[[], None]) -> ApiError | None:
    """Download the recipes and record when, in state.yaml. Returns the API's error when it could
    not be reached: the local files are kept and ``last_api_update`` is unchanged.

    A file that cannot be written raises ``DataFileError``.
    """
    try:
        download()
    except ApiError as error:
        return error
    config.last_api_update = clock.now()
    save_state(config)
    return None
