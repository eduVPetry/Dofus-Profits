"""The downloads from the game's API that the window waits for: the recipes, and the item names in
another game language.

Each runs in the background (``app/controllers/recipes.py`` does it), and its outcome comes back to the
window's thread, worded for the player. The window is told when one begins and when it has ended: it
stays locked and empty in between, so nothing is ranked or saved with the files being replaced.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from ..models.config import Config
from ..models.i18n import _
from ..models.io_utils import DataFileError, data_file_error_text
from ..models.languages import LANGUAGES
from ..services.game_api import ApiError
from .recipes import RecipesUpdateTooSoon, download_game_language, update_recipes, update_recipes_on_request
from .window_update import Bridge, Starter

logger = logging.getLogger(__name__)


class Downloads:
    """Runs one download at a time (``running``). ``began`` and ``ended`` are called in the window's
    thread, each with the text that says what is downloaded, or how it went."""

    def __init__(
        self,
        config: Config,
        *,
        bridge: Bridge,
        start: Starter,
        download: Callable[[str], None],
        download_names: Callable[[str], None],
        began: Callable[[str], None],
        ended: Callable[[str], None],
    ) -> None:
        """``download`` gets the recipes and names in a game language, ``download_names`` the names alone."""
        self.running = False
        self._config = config
        self._bridge = bridge
        self._start = start
        self._download, self._download_names = download, download_names
        self._began, self._ended = began, ended

    # ---- the recipes
    def update_recipes(self, *, requested: bool) -> None:
        """Download the recipes; ``requested`` when the player asked for it, and is told more if it fails."""
        self._begin(_("Updating the recipes from the API…"), lambda: self._fetch_recipes(requested))

    def _fetch_recipes(self, requested: bool) -> None:
        """The recipes' download, in the background; its outcome goes back to the window's thread."""
        outcome: Exception | None
        update = update_recipes_on_request if requested else update_recipes
        try:
            outcome = update(self._config, self._download)
        except DataFileError as error:
            outcome = error
        except Exception as error:
            logger.exception("the recipe update failed")
            outcome = error
        self._bridge.post(self._recipes_fetched, outcome, requested)

    def _recipes_fetched(self, outcome: Exception | None, requested: bool) -> None:
        """Say how the recipes' download went."""
        if outcome is None:
            text = _("Recipes updated from the API.")
        elif isinstance(outcome, RecipesUpdateTooSoon) and requested:
            text = str(outcome)
        elif isinstance(outcome, ApiError) and requested:
            text = _("The recipes could not be updated from the API: {error}. The local data was kept.").format(
                error=outcome
            )
        elif isinstance(outcome, ApiError):
            text = _(
                "Warning: the recipes could not be updated from the API: {0}.\n"
                "The local data was kept and will be used. It will be tried again next time the program "
                "starts."
            ).format(outcome)
        elif isinstance(outcome, DataFileError):
            text = data_file_error_text(outcome, _("The recipe update was interrupted"))
        else:
            text = _("The recipes could not be updated: an unexpected error. The local data was kept and will be used.")
        self._end(text)

    # ---- the names in another game language
    def change_language(self, language: str) -> None:
        """Download the item names in ``language``, which then becomes the game's."""
        self._begin(
            _("Downloading the item names in {0}…").format(LANGUAGES[language]), lambda: self._fetch_names(language)
        )

    def _fetch_names(self, language: str) -> None:
        """The names' download, in the background; its outcome goes back to the window's thread."""
        outcome: Exception | None
        try:
            outcome = download_game_language(self._config, language, self._download, self._download_names)
        except DataFileError as error:
            outcome = error
        except Exception as error:
            logger.exception("the download of the item names failed")
            outcome = error
        self._bridge.post(self._names_fetched, language, outcome)

    def _names_fetched(self, language: str, outcome: Exception | None) -> None:
        """Say how the names' download went."""
        chosen, kept = LANGUAGES[language], LANGUAGES[self._config.game_language]
        if outcome is None:
            text = language_changed_text(language)
        elif isinstance(outcome, ApiError):
            text = _("The item names in {0} could not be downloaded: {1}. The language stays {2}.").format(
                chosen, outcome, kept
            )
        elif isinstance(outcome, DataFileError):
            text = data_file_error_text(outcome, _("The language change was interrupted"))
        else:
            text = _(
                "The item names in {0} could not be downloaded: an unexpected error. The language stays {1}."
            ).format(chosen, kept)
        self._end(text)

    # ---- any download
    def _begin(self, text: str, work: Callable[[], None]) -> None:
        """Run ``work``, the download ``text`` describes, in the background."""
        self.running = True
        self._began(text)
        self._start(work)

    def _end(self, text: str) -> None:
        """The download ended, as ``text`` says."""
        self.running = False
        self._ended(text)


def language_changed_text(language: str) -> str:
    """What is said once the game's language is ``language``."""
    return _("Game language: {0}. The item names are in that language; the prices were kept.").format(
        LANGUAGES[language]
    )
