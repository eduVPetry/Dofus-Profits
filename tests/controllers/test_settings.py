"""The thresholds and other settings the player sets: what is refused, what is saved in state.yaml (never
in config.yaml), and what comes back next time. The window's side is tested in ``test_settings_dialog.py``."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import App

from app.controllers import settings
from app.controllers.settings import SettingRefused, change_settings
from app.models.config import (
    API_COOLDOWN_HOURS,
    THRESHOLD_MAX_HOURS,
    Config,
    NotificationOptions,
    ReadingOptions,
    Thresholds,
    load_config,
)
from app.models.io_utils import DataFileWriteError, InvalidDataError
from app.models.path_utils import get_config_path, get_state_path


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server."""
    app = App(monkeypatch)
    app.write_config()
    return app


def change_thresholds(config: Config, thresholds: Thresholds) -> None:
    """New thresholds, the rest as it is."""
    change_settings(config, thresholds, None)


# ---------------------------------------------------------------- thresholds
def test_thresholds_are_saved_for_next_time_and_config_yaml_is_never_written(app: App) -> None:
    shared = get_config_path().read_text(encoding="utf-8")

    change_thresholds(app.config, Thresholds(6, 1, 48))

    assert load_config().thresholds == Thresholds(6, 1, 48)
    assert get_config_path().read_text(encoding="utf-8") == shared


def test_thresholds_like_config_yamls_are_not_kept_in_the_state_file(app: App) -> None:
    change_thresholds(app.config, Thresholds(6, 1, 48))
    change_thresholds(app.config, app.config.default_thresholds)

    assert "thresholds" not in get_state_path().read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "thresholds",
    [
        Thresholds(0, 2, 24),
        Thresholds(12, 0, 24),
        Thresholds(12, 2, API_COOLDOWN_HOURS - 1),  # the free API asked more often than its cooldown
        Thresholds(THRESHOLD_MAX_HOURS + 1, 2, 24),
    ],
)
def test_a_threshold_out_of_its_range_is_refused_and_nothing_changes(app: App, thresholds: Thresholds) -> None:
    with pytest.raises(SettingRefused):
        change_thresholds(app.config, thresholds)

    assert app.config.thresholds == Thresholds(12, 2, 24) and load_config().thresholds == Thresholds(12, 2, 24)


def test_a_state_file_asking_the_api_more_often_than_its_cooldown_is_refused(app: App) -> None:
    state = get_state_path()
    state.write_text(
        state.read_text(encoding="utf-8")
        + "thresholds:\n  item_update_hours: 12\n  resource_update_hours: 2\n  api_update_hours: 1\n",
        encoding="utf-8",
    )

    with pytest.raises(InvalidDataError) as error:
        load_config()

    assert error.value.path == state
    assert f"'thresholds.api_update_hours' must be a whole number of hours from {API_COOLDOWN_HOURS}" in str(
        error.value
    )


def test_settings_that_cannot_be_saved_are_undone(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(settings, "save_state", full_disk)

    with pytest.raises(DataFileWriteError):
        change_settings(app.config, Thresholds(6, 1, 48), None)
    assert app.config.thresholds == Thresholds(12, 2, 24)


def test_restoring_the_defaults_brings_back_config_yamls_and_empties_the_state_file(app: App) -> None:
    change_settings(app.config, Thresholds(6, 1, 48), None)

    change_settings(app.config, app.config.default_thresholds, None)

    assert app.config.thresholds == Thresholds(12, 2, 24)
    assert "thresholds" not in get_state_path().read_text(encoding="utf-8")


# ---------------------------------------------------------------- sale tax
def test_the_sale_tax_is_saved_for_next_time_only_when_not_the_games(app: App) -> None:
    change_settings(app.config, app.config.thresholds, None, sale_tax_percent=3)
    assert load_config().sale_tax_percent == 3

    change_settings(app.config, app.config.thresholds, None, sale_tax_percent=2)
    assert "sale_tax_percent" not in get_state_path().read_text(encoding="utf-8")


@pytest.mark.parametrize("percent", [-1, 101])
def test_a_sale_tax_out_of_range_is_refused(app: App, percent: int) -> None:
    with pytest.raises(SettingRefused):
        change_settings(app.config, app.config.thresholds, None, sale_tax_percent=percent)
    assert app.config.sale_tax_percent == 2


@pytest.mark.parametrize("value", ["-1", "101", "2.5", "true"])
def test_a_wrong_sale_tax_in_the_state_file_is_reported(app: App, value: str) -> None:
    get_state_path().write_text(f"sale_tax_percent: {value}\n", encoding="utf-8")
    with pytest.raises(InvalidDataError, match="sale_tax_percent"):
        load_config()


# ---------------------------------------------------------------- XP level window
def test_the_level_window_is_saved_for_next_time_only_when_not_the_default(app: App) -> None:
    change_settings(app.config, app.config.thresholds, None, xp_level_window=40)
    assert load_config().xp_level_window == 40

    change_settings(app.config, app.config.thresholds, None, xp_level_window=24)
    assert "xp_level_window" not in get_state_path().read_text(encoding="utf-8")


@pytest.mark.parametrize("levels", [-1, 101])
def test_a_level_window_out_of_range_is_refused(app: App, levels: int) -> None:
    with pytest.raises(SettingRefused):
        change_settings(app.config, app.config.thresholds, None, xp_level_window=levels)
    assert app.config.xp_level_window == 24


@pytest.mark.parametrize("value", ["-1", "101", "2.5", "true"])
def test_a_wrong_level_window_in_the_state_file_is_reported(app: App, value: str) -> None:
    get_state_path().write_text(f"xp_level_window: {value}\n", encoding="utf-8")
    with pytest.raises(InvalidDataError, match="xp_level_window"):
        load_config()


def test_the_notifications_numbers_are_saved_for_next_time_only_when_not_the_defaults(app: App) -> None:
    config = app.config
    chosen = NotificationOptions(after_reads=0, best_items=5)
    change_settings(config, config.thresholds, None, notification_options=chosen)
    assert load_config().notification_options == chosen

    change_settings(config, config.thresholds, None, notification_options=NotificationOptions())
    assert "notify_" not in get_state_path().read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "options",
    [
        NotificationOptions(after_reads=-1),
        NotificationOptions(after_reads=1001),
        NotificationOptions(best_items=0),
        NotificationOptions(best_items=21),
    ],
)
def test_a_notifications_number_out_of_range_is_refused(app: App, options: NotificationOptions) -> None:
    with pytest.raises(settings.SettingRefused):
        change_settings(app.config, app.config.thresholds, None, notification_options=options)
    assert app.config.notification_options == NotificationOptions()


@pytest.mark.parametrize("key", ["notify_after_reads", "notify_best_items"])
@pytest.mark.parametrize("value", ["-1", "true", "muitos"])
def test_a_wrong_notifications_number_in_the_state_file_is_reported(app: App, key: str, value: str) -> None:
    get_state_path().write_text(f"{key}: {value}\n", encoding="utf-8")
    with pytest.raises(InvalidDataError, match=key):
        load_config()


# ---------------------------------------------------------------- the reading from the game
def test_the_reading_options_are_saved_for_next_time_only_when_not_the_default(app: App) -> None:
    chosen = ReadingOptions("F10", 9, 7)
    change_settings(app.config, app.config.thresholds, None, reading_options=chosen)
    assert load_config().reading_options == chosen

    change_settings(app.config, app.config.thresholds, None, reading_options=ReadingOptions())
    saved = get_state_path().read_text(encoding="utf-8")
    assert "abort_key" not in saved and "wait_seconds" not in saved


@pytest.mark.parametrize(
    "options",
    [ReadingOptions("Esc"), ReadingOptions(search_wait_seconds=0), ReadingOptions(panel_wait_seconds=31)],
)
def test_reading_options_out_of_range_are_refused(app: App, options: ReadingOptions) -> None:
    with pytest.raises(SettingRefused):
        change_settings(app.config, app.config.thresholds, None, reading_options=options)
    assert app.config.reading_options == ReadingOptions()


@pytest.mark.parametrize(
    "line", ["abort_key: F13", "abort_key: 8", "search_wait_seconds: 0", "panel_wait_seconds: 2.5"]
)
def test_a_wrong_reading_option_in_the_state_file_is_reported(app: App, line: str) -> None:
    get_state_path().write_text(line + "\n", encoding="utf-8")
    with pytest.raises(InvalidDataError, match=line.split(":")[0]):
        load_config()
