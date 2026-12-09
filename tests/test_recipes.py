"""The recipe update at start, shared by the terminal and the window: when the recipes count as
old, and what is recorded after a download or a failed one."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from flow_harness import NOW, App

from app.controllers import recipes
from app.controllers.recipes import recipes_outdated, update_recipes
from app.models.config import load_config
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_game_items_path
from app.services.game_api import ApiError


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server; its recipes downloaded at ``NOW`` unless a test says otherwise."""
    app = App(monkeypatch)
    app.config.last_api_update = NOW
    app.write_config()
    return app


def test_recipes_never_downloaded_are_outdated(app: App) -> None:
    app.config.last_api_update = None

    assert recipes_outdated(app.config)


def test_recipes_are_outdated_while_the_catalogue_by_id_was_never_downloaded(app: App) -> None:
    get_game_items_path().unlink()  # recipes downloaded by an older version, which kept only the names

    assert recipes_outdated(app.config)


def test_recipes_are_outdated_from_the_threshold_on(app: App) -> None:
    # api_update_hours is 24 in the test configuration; the boundary itself is stale, as in the terminal
    app.clock.advance(hours=23)
    assert not recipes_outdated(app.config)
    app.clock.current = NOW + timedelta(hours=24)
    assert recipes_outdated(app.config)


def test_a_download_records_its_time_in_the_state_file(app: App) -> None:
    app.clock.advance(hours=25)
    downloads: list[bool] = []

    error = update_recipes(app.config, lambda: downloads.append(True))

    assert error is None and downloads == [True]
    assert app.config.last_api_update == app.clock.current
    assert load_config().last_api_update == app.clock.current


def test_an_unreachable_api_keeps_the_time_of_the_last_download(app: App) -> None:
    app.clock.advance(hours=25)

    def offline() -> None:
        raise ApiError("falha ao baixar equipamentos (ConnectionError: sem rede)")

    error = update_recipes(app.config, offline)

    assert isinstance(error, ApiError) and "sem rede" in str(error)
    assert app.config.last_api_update == NOW
    assert load_config().last_api_update == NOW  # the next start tries again


def test_a_state_file_that_cannot_be_written_is_raised(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)

    with pytest.raises(DataFileWriteError):
        update_recipes(app.config, lambda: None)
