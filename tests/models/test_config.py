"""Configuration: shared config.yaml (never written), per-user local.yaml, program state.yaml."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.models.config import (
    Config,
    NotificationSettings,
    Thresholds,
    load_config,
    save_state,
    saved_interface_language,
)
from app.models.io_utils import CorruptDataFileError, DataFileReadError, DataFileWriteError, InvalidDataError

SHARED = """\
servers:
  - talkasha
  - rafal
professions:
  - tailor
  - smith
thresholds:
  item_update_hours: 12
  resource_update_hours: 24
  api_update_hours: 12
"""


def _write(tmp_path: Path, name: str, text: str) -> Path:
    """Write a file in the test's config folder."""
    path = tmp_path / "config" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- shared settings
def test_loads_every_setting(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)

    cfg = load_config()

    assert cfg.servers == ["talkasha", "rafal"]
    assert cfg.professions == ["tailor", "smith"]
    assert cfg.thresholds == Thresholds(12, 24, 12)
    assert cfg.game_language == "en" and cfg.interface_language == "en"  # a new player: English until they choose
    assert saved_interface_language() == "en"
    assert cfg.last_api_update is None and cfg.notifications is None


def test_the_blacklists_of_an_older_version_are_ignored(tmp_path: Path) -> None:
    """config.yaml and state.yaml written before the blacklists were removed still load, and the
    state saved next leaves them out."""
    old = "blacklists:\n  pt:\n    resources:\n      - Ferro\n"
    _write(tmp_path, "config.yaml", SHARED + old)
    state = _write(tmp_path, "state.yaml", "last_api_update: '2026-01-01T00:00:00'\n" + old)

    save_state(load_config())

    assert "blacklists" not in state.read_text(encoding="utf-8")


def test_the_real_repository_config_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    # Read-only: the tracked config.yaml must pass the validation.
    real_root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(real_root))
    cfg = load_config()
    assert cfg.servers and cfg.professions


def test_missing_config_raises_without_creating_directories(tmp_path: Path) -> None:
    with pytest.raises(DataFileReadError):
        load_config()
    assert not (tmp_path / "config").exists()


@pytest.mark.parametrize("content", ["servers: [talkasha\n", "- just\n- a list\n"], ids=["invalid", "not-a-mapping"])
def test_corrupt_config_raises(tmp_path: Path, content: str) -> None:
    _write(tmp_path, "config.yaml", content)
    with pytest.raises(CorruptDataFileError):
        load_config()


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("servers:\n  - talkasha\n  - rafal\n", "servers: []\n", "'servers' must be a non-empty list"),
        ("  - rafal\n", "  - ../../outside\n", "'servers' must be a non-empty list of different server names"),
        ("  - rafal\n", "  - /tmp/outside\n", "'servers' must be a non-empty list of different server names"),
        ("  - rafal\n", "  - Talkasha\n", "'servers' must be a non-empty list of different server names"),
        ("  - smith\n", "  - smith\n  - goldsmith\n", "professions without known recipes: goldsmith"),
        ("  api_update_hours: 12\n", "", "'thresholds.api_update_hours' must be"),
        ("  item_update_hours: 12", "  item_update_hours: doze", "'thresholds.item_update_hours' must be"),
        ("  item_update_hours: 12", "  item_update_hours: 0", "'thresholds.item_update_hours' must be"),
        ("  api_update_hours: 12\n", "  api_update_hours: 12\n  extra_hours: 1\n", "unknown keys: extra_hours"),
        ("  api_update_hours: 12\n", "  api_update_hours: 12\n  extra: 1\n  5: 1\n", "unknown keys: 5, extra"),
        ("thresholds:", "thresholds_old:", "'thresholds' must be a mapping"),
        ("professions:\n  - tailor\n  - smith\n", "professions: []\n", "'professions' must be a non-empty list of texts"),
    ],
    ids=[
        "no-servers", "server-relative-path", "server-absolute-path", "server-twice", "unknown-profession", "threshold-missing",
        "threshold-text", "threshold-zero", "threshold-unknown-key", "threshold-mixed-keys",
        "thresholds-missing", "no-professions",
    ],
)  # fmt: skip
def test_invalid_config_is_reported(tmp_path: Path, old: str, new: str, message: str) -> None:
    assert old in SHARED
    _write(tmp_path, "config.yaml", SHARED.replace(old, new))

    with pytest.raises(InvalidDataError) as excinfo:
        load_config()

    assert message in excinfo.value.detail
    assert excinfo.value.path.name == "config.yaml"


def test_a_threshold_of_one_hour_is_accepted(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED.replace("  item_update_hours: 12", "  item_update_hours: 1"))
    assert load_config().thresholds.item_update_hours == 1


def test_every_problem_is_reported_at_once(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "config.yaml",
        SHARED.replace("servers:\n  - talkasha\n  - rafal\n", "").replace("  - smith", "  - goldsmith"),
    )
    with pytest.raises(InvalidDataError) as excinfo:
        load_config()
    assert "'servers'" in excinfo.value.detail and "goldsmith" in excinfo.value.detail


# ---------------------------------------------------------------- state
def test_unquoted_timestamp_is_accepted(tmp_path: Path) -> None:
    # YAML turns an unquoted ISO timestamp into a datetime itself
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: 2026-03-29 13:06:46\n")
    assert load_config().last_api_update == datetime(2026, 3, 29, 13, 6, 46)


def test_invalid_timestamp_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: ontem\n")
    with pytest.raises(InvalidDataError, match="ISO 8601 date"):
        load_config()


@pytest.mark.parametrize("value", ["2026-03-29T13:06:46Z", "'2026-03-29T13:06:46+00:00'"], ids=["yaml", "text"])
def test_a_timestamp_with_a_time_zone_is_kept_in_the_computers_time(tmp_path: Path, value: str) -> None:
    # The program's clock has no time zone: comparing it with a time that has one raises TypeError
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"last_api_update: {value}\n")

    loaded = load_config().last_api_update

    assert loaded is not None and loaded.tzinfo is None
    assert loaded.astimezone(UTC) == datetime(2026, 3, 29, 13, 6, 46, tzinfo=UTC)


def test_a_timestamp_too_old_to_convert_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: '0001-01-01T00:00:00+14:00'\n")
    with pytest.raises(InvalidDataError, match="ISO 8601 date"):
        load_config()


def test_a_date_that_does_not_exist_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: 2026-13-45\n")
    with pytest.raises(CorruptDataFileError, match="Invalid YAML"):
        load_config()


@pytest.mark.parametrize("value", ["it", "[pt]", "{pt: 1}", "null"])
def test_a_wrong_interface_language_is_refused(tmp_path: Path, value: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"interface_language: {value}\n")
    with pytest.raises(InvalidDataError, match="'interface_language' must be one of these languages"):
        load_config()


def test_the_theme_chosen_is_kept_for_next_time(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    cfg = load_config()
    assert cfg.theme == "system"  # a new player: as their desktop is

    cfg.theme = "dark"
    save_state(cfg)

    assert load_config().theme == "dark"


@pytest.mark.parametrize("value", ["sepia", "[dark]", "null", "1"])
def test_a_wrong_theme_is_refused(tmp_path: Path, value: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"theme: {value}\n")
    with pytest.raises(InvalidDataError, match="'theme' must be one of: system, light, dark"):
        load_config()


def test_save_state_never_touches_the_shared_config(tmp_path: Path) -> None:
    shared = _write(tmp_path, "config.yaml", SHARED)
    before = shared.read_bytes()
    cfg = load_config()

    cfg.last_api_update = datetime(2026, 12, 7, 12, 0)
    save_state(cfg)

    assert shared.read_bytes() == before  # tracked file unchanged: no dirty working tree
    assert load_config().last_api_update == datetime(2026, 12, 7, 12, 0)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_only_the_player_can_read_the_state(tmp_path: Path) -> None:
    # It may hold the ntfy topic. One that others could read, from an earlier version, is closed to them
    _write(tmp_path, "config.yaml", SHARED)
    save_state(load_config())
    state = tmp_path / "config" / "state.yaml"
    assert state.stat().st_mode & 0o777 == 0o600

    state.chmod(0o644)
    save_state(load_config())
    assert state.stat().st_mode & 0o777 == 0o600


def test_save_state_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    _write(tmp_path, "config.yaml", SHARED)
    state = _write(tmp_path, "state.yaml", "last_api_update: '2026-01-01T00:00:00'\n")

    def boom(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(DataFileWriteError):
        save_state(Config(last_api_update=datetime(2026, 12, 7)))

    assert state.read_text(encoding="utf-8") == "last_api_update: '2026-01-01T00:00:00'\n"
    assert sorted(p.name for p in state.parent.iterdir()) == ["config.yaml", "state.yaml"]


# ---------------------------------------------------------------- reading prices from the game (the player's choice)
def test_prices_are_typed_until_the_player_turns_reading_on(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    assert load_config().automation is False  # no state.yaml: the default

    _write(tmp_path, "state.yaml", "last_api_update: '2026-01-01T00:00:00'\n")
    assert load_config().automation is False  # a state.yaml without the setting

    cfg = load_config()
    cfg.automation = True
    save_state(cfg)

    reloaded = load_config()
    assert reloaded.automation is True
    assert reloaded.last_api_update == datetime(2026, 1, 1)  # the rest of the state is kept


@pytest.mark.parametrize("value", ["sim", "1", "'true'", "null"])
def test_a_wrong_automation_value_is_refused(tmp_path: Path, value: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"automation: {value}\n")
    with pytest.raises(InvalidDataError, match="'automation' must be true"):
        load_config()


# ---------------------------------------------------------------- the game's language (the player's choice)
def test_a_new_player_plays_in_english(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    assert load_config().game_language == "en"  # no state.yaml


def test_the_game_language_is_kept_until_the_player_changes_it(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: '2026-01-01T00:00:00'\nautomation: true\n")
    cfg = load_config()
    assert cfg.game_language == "en"  # unset: English

    cfg.game_language = "es"
    save_state(cfg)

    reloaded = load_config()
    assert reloaded.game_language == "es"
    assert reloaded.automation is True and reloaded.last_api_update == datetime(2026, 1, 1)  # the rest kept


@pytest.mark.parametrize("value", ["it", "PT", "português", "null", "[pt]"])
def test_a_wrong_game_language_is_refused(tmp_path: Path, value: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"game_language: {value}\n")
    with pytest.raises(InvalidDataError, match="'game_language' must be one of these game languages: pt, en, fr, es"):
        load_config()


def test_corrupt_state_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: [\n")
    with pytest.raises(CorruptDataFileError):
        load_config()


# ---------------------------------------------------------------- per-user settings (local.yaml, never committed)
def test_without_local_file_there_is_no_topic(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    assert load_config().notifications is None


def test_local_file_without_notifications_section(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", "# vazio\n")
    assert load_config().notifications is None


def test_the_notification_topic_comes_from_the_local_file(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", "notifications:\n  topic: dofus-profits-3f9a1c\n")

    assert load_config().notifications == NotificationSettings(topic="dofus-profits-3f9a1c", server="https://ntfy.sh")


def test_the_player_may_name_their_own_ntfy_server(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", "notifications:\n  topic: t\n  server: https://ntfy.example.com/\n")
    assert load_config().notifications == NotificationSettings(topic="t", server="https://ntfy.example.com")


@pytest.mark.parametrize(
    "local, message",
    [
        ("notifications: [t]\n", "'notifications' must be a mapping"),
        ("notifications:\n  server: https://ntfy.sh\n", "'notifications.topic'"),
        ("notifications:\n  topic: ''\n", "'notifications.topic'"),
        ("notifications:\n  topic: meu tópico\n", "'notifications.topic'"),
        ("notifications:\n  topic: " + "a" * 65 + "\n", "'notifications.topic'"),
        ("notifications:\n  topic: [t]\n", "'notifications.topic'"),
        ("notifications:\n  topic: t\n  server: http://ntfy.sh\n", "'notifications.server'"),
        ("notifications:\n  topic: t\n  server: ntfy.sh\n", "'notifications.server'"),
        ("notifications:\n  topic: t\n  server: 443\n", "'notifications.server'"),
    ],
    ids=[
        "not-mapping",
        "no-topic",
        "empty-topic",
        "spaces",
        "too-long",
        "not-text",
        "unencrypted",
        "no-scheme",
        "number",
    ],
)
def test_invalid_local_settings_are_reported(tmp_path: Path, local: str, message: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", local)
    with pytest.raises(InvalidDataError) as excinfo:
        load_config()
    assert excinfo.value.path.name == "local.yaml"
    assert message in excinfo.value.detail


def test_corrupt_local_file_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", "notifications: [\n")
    with pytest.raises(CorruptDataFileError):
        load_config()


def test_the_topic_is_never_written_by_the_program(tmp_path: Path) -> None:
    # Whoever knows the topic can read the notifications: it stays in the git-ignored file
    shared = _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", "notifications:\n  topic: segredo-3f9a1c\n")

    save_state(load_config())

    assert "segredo-3f9a1c" not in shared.read_text(encoding="utf-8")
    assert "segredo-3f9a1c" not in (tmp_path / "config" / "state.yaml").read_text(encoding="utf-8")


def test_the_font_size_chosen_is_kept_for_next_time(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    cfg = load_config()
    assert cfg.font_size == 100

    cfg.font_size = 130
    save_state(cfg)

    assert load_config().font_size == 130


@pytest.mark.parametrize("value", ["79", "161", "110.5", "big", "true"])
def test_a_wrong_font_size_is_refused(tmp_path: Path, value: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"font_size: {value}\n")
    with pytest.raises(InvalidDataError, match="'font_size' must be a whole number from 80 to 160"):
        load_config()


def test_notifications_set_in_the_window_are_saved_and_read_back(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    cfg = load_config()
    cfg.window_notifications = NotificationSettings(topic="abc", server="https://ntfy.example.com")
    save_state(cfg)

    assert load_config().notifications == cfg.window_notifications

    cfg.window_notifications = NotificationSettings(topic="abc")  # ntfy's server is not written
    save_state(cfg)

    assert "server" not in (tmp_path / "config" / "state.yaml").read_text(encoding="utf-8")
    assert load_config().notifications == NotificationSettings(topic="abc")

    cfg.window_notifications = None
    save_state(cfg)

    assert load_config().notifications is None


def test_local_yaml_naming_a_topic_wins_over_the_windows(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", "notifications:\n  topic: from-local\n")
    _write(tmp_path, "state.yaml", "notifications:\n  topic: from-window\n")

    cfg = load_config()

    assert cfg.notifications == NotificationSettings(topic="from-local")
    assert cfg.window_notifications == NotificationSettings(topic="from-window")  # kept


@pytest.mark.parametrize(
    "old, new",
    [("craft_cost", "manufacturing_cost"), ("min_sell_or_cost", "min_price_or_cost")],
)
def test_a_tab_saved_with_a_sorts_old_id_keeps_its_sort(tmp_path: Path, old: str, new: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"tabs:\n  equipment:\n    sort: {old}\n")

    cfg = load_config()

    assert cfg.tabs["equipment"].sort == new
    save_state(cfg)
    assert f"sort: {new}\n" in (tmp_path / "config" / "state.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("sort", ["item", "price"])
def test_a_tab_sorted_by_a_column_only_header_opens_again(tmp_path: Path, sort: str) -> None:
    # The Item and Price headers sort, but are not in the Sort by box: their ids were once refused
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", f"tabs:\n  equipment:\n    sort: {sort}\n    turned: true\n")

    cfg = load_config()

    assert cfg.tabs["equipment"].sort == sort
    assert cfg.tabs["equipment"].turned


@pytest.mark.parametrize(
    "state, message",
    [
        ("notifications:\n  topic: meu tópico\n", "'notifications.topic'"),
        ("notifications:\n  topic: t\n  server: http://ntfy.sh\n", "'notifications.server'"),
        ("window_geometry: 5\n", "'window_geometry'"),
        ("window_geometry: '***'\n", "'window_geometry'"),
        ("tabs: []\n", "'tabs'"),
        ("tabs:\n  runes: {}\n", "'tabs'"),
        ("tabs:\n  equipment: 1\n", "'tabs'"),
        ("tabs:\n  equipment:\n    sort: cheapest\n", "'tabs'"),
        ("tabs:\n  equipment:\n    profession: 3\n", "'tabs'"),
        ("tabs:\n  equipment:\n    first_level: 0\n", "'tabs'"),
    ],
)
def test_wrong_window_state_is_refused(tmp_path: Path, state: str, message: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", state)
    with pytest.raises(InvalidDataError, match=message):
        load_config()
