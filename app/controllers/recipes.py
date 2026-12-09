"""The recipe update from the game's API at start, shared by the terminal and the window.

The recipes and the catalogue (``app/services/game_api.py``) are downloaded again when the last
download is older than ``thresholds.api_update_hours``. When the API cannot be reached, the local
files are kept and used, and the time of the last download is left as it was, so the next start
tries again. Each interface words the outcome itself.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import clock
from ..models.config import Config, save_state
from ..models.pricing import is_fresh
from ..services.game_api import ApiError


def recipes_outdated(config: Config) -> bool:
    """True when the recipes were never downloaded, or longer ago than the threshold."""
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
