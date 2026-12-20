"""The downloads from the game's API that the window waits for: the recipes, and the item names in
another game language. When each is needed is decided here too: the recipes at start when the last
download is old, or when the player asks and it is not recent; the names when the language chosen is
not on disk.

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
from .recipes import (
    RecipesUpdateTooSoon,
    change_game_language,
    download_game_language,
    recipes_outdated,
    recipes_update_wait,
    update_recipes,
    update_recipes_on_request,
)
from .window_update import Bridge, Starter

logger = logging.getLogger(__name__)


class Downloads:
    """Runs one download at a time: ``running`` is the text that says what is downloaded, None when
    nothing is. ``began`` and ``ended`` are called in the window's thread, with that text and with how
    it went; ``ended`` alone when a game language is already on disk, with nothing to download.
    ``refused`` is called instead of both when the player asks for the recipes too soon, with the text
    that says how long is left."""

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
        refused: Callable[[str], None],
    ) -> None:
        """``download`` gets the recipes and names in a game language, ``download_names`` the names alone."""
        self.running: str | None = None
        self._config = config
        self._bridge = bridge
        self._start = start
        self._download, self._download_names = download, download_names
        self._began, self._ended, self._refused = began, ended, refused

    # ---- the recipes
    def update_recipes_if_old(self) -> None:
        """At start: download the recipes again when the last download is older than the threshold."""
        if recipes_outdated(self._config):
            self._update_recipes(requested=False)

    def request_recipes_update(self) -> None:
        """Settings' "Update the recipes from the API now", as after a game update: refused while the
        last download is recent; else as the download at start."""
        wait = recipes_update_wait(self._config)
        if wait:
            self._refused(str(RecipesUpdateTooSoon(wait)))
            return
        self._update_recipes(requested=True)

    def _update_recipes(self, *, requested: bool) -> None:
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
    def choose_game_language(self, language: str) -> None:
        """Preferences' Game language: another language is saved for the next runs (state.yaml) and its
        names shown, downloaded first unless they are on disk. Prices are kept, by item id."""
        if language == self._config.game_language:
            return
        try:
            on_disk = change_game_language(self._config, language)
        except DataFileError as error:
            self._language_changed(language, error)
            return
        if on_disk:
            self._language_changed(language, None)
            return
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
        self._bridge.post(self._language_changed, language, outcome)

    def _language_changed(self, language: str, outcome: Exception | None) -> None:
        """Say how the change to ``language`` went, its names downloaded or already on disk."""
        chosen, kept = LANGUAGES[language], LANGUAGES[self._config.game_language]
        if outcome is None:
            text = _("Game language: {0}. The item names are in that language; the prices were kept.").format(chosen)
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
        self.running = text
        self._began(text)
        self._start(work)

    def _end(self, text: str) -> None:
        """The download ended, as ``text`` says."""
        self.running = None
        self._ended(text)
