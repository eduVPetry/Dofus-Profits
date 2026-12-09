"""The recipe update from the game's API at start, and the game's language, shared by the terminal
and the window.

The recipes and the catalogue (``app/services/game_api.py``) are downloaded again when the last
download is older than ``thresholds.api_update_hours``, or when the catalogue by item id was never
downloaded in some game language (older versions did not download it, then only in Portuguese).
Each download brings every language's names, so changing the game's language downloads nothing: it
reads the catalogue already there (``change_game_language``), and prices are kept, being by item id.
When the API cannot be reached, the local files are kept and used, and the time of the last download
is left as it was, so the next start tries again. Each interface words the outcome itself.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import clock
from ..models.config import Config, save_state
from ..models.languages import GAME_LANGUAGES
from ..models.path_utils import get_game_items_path
from ..models.pricing import is_fresh
from ..services.game_api import ApiError


def catalogue_downloaded(language: str | None = None) -> bool:
    """True once the catalogue by item id was downloaded in ``language``, or in every game language
    when none is given: the program cannot work without it."""
    languages = GAME_LANGUAGES if language is None else [language]
    return all(get_game_items_path(each).exists() for each in languages)


def recipes_outdated(config: Config) -> bool:
    """True when the recipes or the catalogue by item id were never downloaded (in some language),
    or longer ago than the threshold."""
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


def change_game_language(config: Config, language: str) -> bool:
    """Switch the game's language, saved for the next runs (state.yaml). Nothing is downloaded: the
    names in every language came with the last download. False, and nothing changed, when that
    language's names were never downloaded (an older version's download, and no internet since):
    the next start with the internet downloads them.

    A file that cannot be written raises ``DataFileError``, and nothing is changed.
    """
    if not catalogue_downloaded(language):
        return False
    previous, config.game_language = config.game_language, language
    try:
        save_state(config)
    except Exception:
        config.game_language = previous  # not saved: nothing changed
        raise
    return True
