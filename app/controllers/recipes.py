"""The recipe update from the game's API at start, and the game's language.

The recipes and the catalogue (``app/services/game_api.py``) are downloaded again when the last
download is older than ``thresholds.api_update_hours``, or when a file is missing: the catalogue by
item id in the game's language, or a profession's recipes (a profession added by a new version of the
program). Each download is in that language alone. Changing it reads the new
language's catalogue when it is already there (``change_game_language``), and downloads it first when
it is not (``download_game_language``); prices are kept, being by item id.
When the API cannot be reached, the local files are kept and used, and the time of the last download
is left as it was, so the next start tries again. The window words the outcome itself.

The player may also ask for a download (``update_recipes_on_request``), as after a game update. The
API is free and public, so a request is refused within ``API_COOLDOWN_HOURS`` of the last download,
and within ``API_RETRY_MINUTES`` of a failed one; the threshold itself is never shorter than the
cooldown (``app/models/config.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from ..models import clock
from ..models.config import API_COOLDOWN_HOURS, API_RETRY_MINUTES, Config, save_state
from ..models.i18n import _, ngettext
from ..models.path_utils import get_game_items_path, get_game_recipes_path
from ..models.pricing import is_fresh
from ..services.game_api import ApiError

type Download = Callable[[str], None]  # downloads and saves, in a game language (app/services/game_api.py)


def catalogue_downloaded(language: str) -> bool:
    """True when the catalogue by item id in ``language`` is on disk: the program cannot work without
    the one in the game's language."""
    return get_game_items_path(language).exists()


def _files_missing(config: Config) -> bool:
    """True when the catalogue in the game's language or a profession's recipes are not on disk. A
    download writes every profession's file, even an empty one, so one is missing only when the
    profession is newer than the last download."""
    return not catalogue_downloaded(config.game_language) or not all(
        get_game_recipes_path(profession).exists() for profession in config.professions
    )


def recipes_outdated(config: Config) -> bool:
    """True when the catalogue by item id (in the game's language) or a profession's recipes were
    never downloaded, or longer ago than the threshold."""
    if _files_missing(config):
        return True
    return not is_fresh(config.last_api_update, config.thresholds.api_update_hours, clock.now())


def update_recipes(config: Config, download: Download, language: str | None = None) -> ApiError | None:
    """Download the recipes, with the names in ``language`` (the game's unless given), and record
    when, in state.yaml. Returns the API's error when it could
    not be reached: the local files are kept and ``last_api_update`` is unchanged. The attempt is
    recorded either way (``last_api_attempt``), for the wait before the next request.

    A file that cannot be written raises ``DataFileError``.
    """
    config.last_api_attempt = clock.now()
    try:
        download(language or config.game_language)
    except ApiError as error:
        save_state(config)
        return error
    config.last_api_update = config.last_api_attempt
    save_state(config)
    return None


def _wait_after(last: datetime | None, wait: timedelta) -> timedelta:
    """What is left of ``wait`` after the time ``last``; never more than ``wait`` itself, even when
    the computer's clock was set back."""
    if last is None:
        return timedelta(0)
    left = wait - (clock.now() - last)  # never last + wait: past the year 9999 it would overflow
    return max(timedelta(0), min(wait, left))


def recipes_update_wait(config: Config) -> timedelta:
    """How long until the player may ask for a download; zero when they may now. Never while the
    catalogue in the game's language or a profession's recipes are missing: they cannot be shown."""
    if _files_missing(config):
        return timedelta(0)
    return max(
        _wait_after(config.last_api_update, timedelta(hours=API_COOLDOWN_HOURS)),
        _wait_after(config.last_api_attempt, timedelta(minutes=API_RETRY_MINUTES)),
    )


class RecipesUpdateTooSoon(Exception):
    """The player asked for a download before the wait was over; the message says how long is left."""

    def __init__(self, wait: timedelta) -> None:
        self.wait = wait
        super().__init__(
            _("The recipes can be updated from the API again in {wait}.").format(wait=duration_label(wait))
        )


def update_recipes_on_request(config: Config, download: Download) -> ApiError | None:
    """The download the player asked for: ``update_recipes``, unless the wait since the last one is
    not over (``recipes_update_wait``), which raises ``RecipesUpdateTooSoon`` and downloads nothing."""
    wait = recipes_update_wait(config)
    if wait > timedelta(0):
        raise RecipesUpdateTooSoon(wait)
    return update_recipes(config, download)


def duration_label(wait: timedelta) -> str:
    """A wait as the player reads it, rounded up to the minute: "3 h 05 min", "12 min"."""
    minutes = max(1, -(-int(wait.total_seconds()) // 60))
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return ngettext("{minutes} minute", "{minutes} minutes", minutes).format(minutes=minutes)
    return _("{hours} h {minutes:02d} min").format(hours=hours, minutes=minutes)


def change_game_language(config: Config, language: str) -> bool:
    """Switch the game's language, saved for the next runs (state.yaml). Nothing is downloaded:
    False, and nothing changed, when that language's catalogue is not on disk
    (``download_game_language`` brings it).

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


def download_game_language(
    config: Config, language: str, download: Download, download_catalogue: Download
) -> ApiError | None:
    """Download the catalogue in ``language``, then switch the game's language to it. Returns the
    API's error when it could not be reached, and the language stays.

    Only the catalogue is asked for (``download_catalogue``): the recipes are the same in every
    language, and the time of their last download stays. Before the first download there are no
    recipes either, so everything is (``download``). No wait applies: a catalogue already on disk is
    never asked for again, so changing back and forth costs the API nothing.

    A file that cannot be written raises ``DataFileError``, and the language stays.
    """
    if catalogue_downloaded(config.game_language):
        try:
            download_catalogue(language)
        except ApiError as error:
            return error
    else:
        failed = update_recipes(config, download, language)
        if failed is not None:
            return failed
    change_game_language(config, language)
    return None
