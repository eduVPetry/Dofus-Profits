"""The recipe update at start: when the recipes count as
old, and what is recorded after a download or a failed one."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fakes import NOW, App

from app.controllers import recipes
from app.controllers.recipes import (
    RecipesUpdateTooSoon,
    change_game_language,
    download_game_language,
    duration_label,
    recipes_outdated,
    recipes_update_wait,
    update_recipes,
    update_recipes_on_request,
)
from app.models.config import API_COOLDOWN_HOURS, API_RETRY_MINUTES, load_config
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_game_items_path, get_game_recipes_path
from app.services.game_api import ApiError


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server; its recipes downloaded at ``NOW`` unless a test says otherwise."""
    app = App(monkeypatch)
    app.config.last_api_update = NOW
    app.write_config()
    for profession in app.config.professions:
        app.write_recipes(profession, {})  # a download writes every profession's file
    return app


def test_recipes_never_downloaded_are_outdated(app: App) -> None:
    app.config.last_api_update = None

    assert recipes_outdated(app.config)


def test_recipes_are_outdated_while_the_catalogue_is_missing(app: App) -> None:
    get_game_items_path("pt").unlink()

    assert recipes_outdated(app.config)


def test_recipes_are_outdated_while_a_professions_file_is_missing(app: App) -> None:
    """As after a new version of the program adds a profession: its recipes are not left waiting
    for the threshold, nor the player's request for the cooldown."""
    assert not recipes_outdated(app.config) and recipes_update_wait(app.config) > timedelta(0)

    get_game_recipes_path("tailor").unlink()

    assert recipes_outdated(app.config)
    assert recipes_update_wait(app.config) == timedelta(0)


def test_recipes_are_outdated_from_the_threshold_on(app: App) -> None:
    # api_update_hours is 24 in the test configuration; the boundary itself is stale
    app.clock.advance(hours=23)
    assert not recipes_outdated(app.config)
    app.clock.current = NOW + timedelta(hours=24)
    assert recipes_outdated(app.config)


def test_a_download_records_its_time_in_the_state_file(app: App) -> None:
    app.clock.advance(hours=25)
    downloads: list[str] = []

    error = update_recipes(app.config, lambda language: downloads.append(language))

    assert error is None and downloads == ["pt"]
    assert app.config.last_api_update == app.clock.current
    assert load_config().last_api_update == app.clock.current


@pytest.mark.parametrize("language", ["en", "fr", "es", "de"])
def test_another_language_never_downloaded_does_not_make_the_recipes_outdated(app: App, language: str) -> None:
    get_game_items_path(language).unlink()

    assert not recipes_outdated(app.config)
    assert recipes_update_wait(app.config) == timedelta(hours=API_COOLDOWN_HOURS)


def test_recent_recipes_are_not_downloaded_again_in_any_language(app: App) -> None:
    app.config.game_language = "fr"

    assert not recipes_outdated(app.config)


def test_an_unreachable_api_keeps_the_time_of_the_last_download(app: App) -> None:
    app.clock.advance(hours=25)

    def offline(language: str) -> None:
        raise ApiError("falha ao baixar equipamentos (ConnectionError: sem rede)")

    error = update_recipes(app.config, offline)

    assert isinstance(error, ApiError) and "sem rede" in str(error)
    assert app.config.last_api_update == NOW
    assert load_config().last_api_update == NOW  # the next start tries again


# ---------------------------------------------------------------- changing the game's language
def test_changing_the_game_language_saves_it_and_downloads_nothing(app: App) -> None:
    assert change_game_language(app.config, "es")

    assert app.config.game_language == "es" and load_config().game_language == "es"
    assert not recipes_outdated(app.config)  # the names in Spanish were on disk


def test_a_language_never_downloaded_is_not_chosen(app: App) -> None:
    get_game_items_path("en").unlink()  # never downloaded

    assert not change_game_language(app.config, "en")

    assert app.config.game_language == "pt" and load_config().game_language == "pt"


def test_a_language_that_cannot_be_saved_is_not_changed(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)

    with pytest.raises(DataFileWriteError):
        change_game_language(app.config, "en")
    assert app.config.game_language == "pt"


def _never(language: str) -> None:
    """A download that must not run."""
    pytest.fail("nothing may be downloaded")


def test_a_language_is_downloaded_then_chosen_and_the_recipes_stay(app: App) -> None:
    app.clock.advance(hours=1)
    names: list[str] = []

    assert download_game_language(app.config, "es", _never, names.append) is None

    assert names == ["es"] and load_config().game_language == "es"
    assert load_config().last_api_update == NOW  # the recipes were not downloaded


def test_a_language_chosen_before_the_first_download_brings_the_recipes_too(app: App) -> None:
    get_game_items_path("pt").unlink()
    app.clock.advance(hours=1)
    whole: list[str] = []

    assert download_game_language(app.config, "es", whole.append, _never) is None

    assert whole == ["es"] and load_config().game_language == "es"
    assert load_config().last_api_update == app.clock.current


@pytest.mark.parametrize("first_download", [True, False])
def test_a_language_that_cannot_be_downloaded_is_not_chosen(app: App, first_download: bool) -> None:
    get_game_items_path("es").unlink()
    if first_download:
        get_game_items_path("pt").unlink()

    def offline(language: str) -> None:
        raise ApiError("sem rede")

    assert isinstance(download_game_language(app.config, "es", offline, offline), ApiError)

    assert app.config.game_language == "pt" and load_config().game_language == "pt"


# ---------------------------------------------------------------- a download the player asks for
def test_a_request_within_the_cooldown_downloads_nothing_and_says_how_long_is_left(app: App) -> None:
    app.clock.advance(hours=API_COOLDOWN_HOURS - 3, minutes=-5)

    with pytest.raises(RecipesUpdateTooSoon) as refused:
        update_recipes_on_request(app.config, lambda language: pytest.fail("nothing may be downloaded"))

    assert refused.value.wait == timedelta(hours=3, minutes=5)
    assert str(refused.value) == "The recipes can be updated from the API again in 3 h 05 min."
    assert app.config.last_api_attempt is None  # a refused request is no attempt


def test_a_threshold_set_to_the_cooldown_still_waits_it(app: App) -> None:
    app.config.thresholds = replace(app.config.thresholds, api_update_hours=API_COOLDOWN_HOURS)
    app.clock.advance(hours=API_COOLDOWN_HOURS - 1)

    assert not recipes_outdated(app.config) and recipes_update_wait(app.config) == timedelta(hours=1)


def test_a_request_after_the_cooldown_downloads_and_records_it(app: App) -> None:
    app.clock.advance(hours=API_COOLDOWN_HOURS)
    downloads: list[str] = []

    assert update_recipes_on_request(app.config, lambda language: downloads.append(language)) is None

    assert downloads == ["pt"]
    assert load_config().last_api_update == load_config().last_api_attempt == app.clock.current
    assert recipes_update_wait(app.config) == timedelta(hours=API_COOLDOWN_HOURS)


def test_a_failed_download_lets_a_request_try_again_only_after_a_while(app: App) -> None:
    app.clock.advance(hours=API_COOLDOWN_HOURS + 1)

    def offline(language: str) -> None:
        raise ApiError("429 Too Many Requests")

    assert isinstance(update_recipes_on_request(app.config, offline), ApiError)

    assert load_config().last_api_attempt == app.clock.current and app.config.last_api_update == NOW
    assert recipes_update_wait(app.config) == timedelta(minutes=API_RETRY_MINUTES)
    app.clock.advance(minutes=API_RETRY_MINUTES)
    assert recipes_update_wait(app.config) == timedelta(0)


def test_a_clock_set_back_never_makes_the_wait_longer_than_the_cooldown(app: App) -> None:
    app.clock.advance(hours=-100)

    assert recipes_update_wait(app.config) == timedelta(hours=API_COOLDOWN_HOURS)


def test_a_download_dated_in_the_last_year_there_is_waits_the_cooldown(app: App) -> None:
    app.config.last_api_update = datetime.max  # as edited by hand: adding to it would overflow

    assert recipes_update_wait(app.config) == timedelta(hours=API_COOLDOWN_HOURS)


def test_a_missing_catalogue_can_always_be_requested(app: App) -> None:
    get_game_items_path("pt").unlink()  # the game's language

    assert recipes_update_wait(app.config) == timedelta(0)


@pytest.mark.parametrize(
    "wait, shown",
    [
        (timedelta(seconds=1), "1 minute"),
        (timedelta(minutes=12), "12 minutes"),
        (timedelta(minutes=12, seconds=1), "13 minutes"),  # rounded up: never sooner than said
        (timedelta(hours=1), "1 h 00 min"),
        (timedelta(hours=11, minutes=59, seconds=30), "12 h 00 min"),
    ],
)
def test_a_wait_is_shown_rounded_up_to_the_minute(wait: timedelta, shown: str) -> None:
    assert duration_label(wait) == shown
