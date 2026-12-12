"""Configuration: shared config.yaml (never written), per-user local.yaml, program state.yaml."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.models.config import (
    Blacklists,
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
blacklists:
  pt:
    resources:
      - madeira-podrë
    equipment:
      - chapéu-rüim
    consumables:
      - poção-estragada
  fr:
    resources:
      - bois-pourri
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
    assert cfg.blacklists["pt"] == Blacklists(["madeira-podrë"], ["chapéu-rüim"], ["poção-estragada"])
    assert cfg.game_language == "en" and cfg.interface_language == "en"  # a new player: English until they choose
    assert cfg.blacklist == Blacklists()  # English lists no names
    assert saved_interface_language() == "en"
    assert cfg.last_api_update is None and cfg.notifications is None


def test_blacklists_are_optional(tmp_path: Path) -> None:
    text = SHARED.split("blacklists:")[0]
    _write(tmp_path, "config.yaml", text)
    assert load_config().blacklist == Blacklists()


def test_the_blacklist_is_the_game_languages(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    cfg = load_config()

    cfg.game_language = "fr"
    assert cfg.blacklist == Blacklists(resources=["bois-pourri"])
    cfg.game_language = "en"  # no list: nothing always typed
    assert cfg.blacklist == Blacklists()


def test_a_language_listed_without_names_types_none(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED.split("blacklists:")[0] + "blacklists:\n  pt:\n")
    assert load_config().blacklist == Blacklists()


def test_the_real_repository_config_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    # Read-only: the tracked config.yaml must pass the validation.
    real_root = Path(__file__).resolve().parents[1]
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
        ("    equipment:\n      - chapéu-rüim", "    equipment: chapéu-rüim", "'blacklists.pt.equipment' must be"),
        ("professions:\n  - tailor\n  - smith\n", "professions: []\n", "'professions' must be a non-empty list of texts"),
        ("  - madeira-podrë", "  - '  '", "'blacklists.pt.resources' must be a list of texts"),
        ("  - chapéu-rüim", "  - 5", "'blacklists.pt.equipment' must be a list of texts"),
        ("  - poção-estragada", "  - [poção]", "'blacklists.pt.consumables' must be a list of texts"),
        ("  fr:", "  it:", "'blacklists' has an unknown language: it"),
        ("    consumables:", "    potions:", "'blacklists.pt' has unknown keys: potions"),
        ("  fr:\n    resources:\n      - bois-pourri\n", "  fr: bois-pourri\n", "'blacklists.fr' must be a mapping"),
        ("blacklists:\n", "blacklists: [madeira]\nold:\n", "'blacklists' must be a mapping by game language"),
    ],
    ids=[
        "no-servers", "server-relative-path", "server-absolute-path", "server-twice", "unknown-profession", "threshold-missing",
        "threshold-text", "threshold-zero", "threshold-unknown-key", "threshold-mixed-keys",
        "thresholds-missing", "blacklist-not-list",
        "no-professions", "blank-name", "name-not-text", "consumable-not-text", "unknown-language",
        "unknown-market", "language-not-mapping", "blacklists-not-mapping",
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
    "state, message",
    [
        ("notifications:\n  topic: meu tópico\n", "'notifications.topic'"),
        ("notifications:\n  topic: t\n  server: http://ntfy.sh\n", "'notifications.server'"),
        ("window_geometry: 5\n", "'window_geometry'"),
        ("window_geometry: '***'\n", "'window_geometry'"),
        ("tabs: []\n", "'tabs'"),
        ("tabs:\n  runes: {}\n", "'tabs'"),
        ("tabs:\n  equipment: 1\n", "'tabs'"),
        ("tabs:\n  equipment:\n    sort: price\n", "'tabs'"),
        ("tabs:\n  equipment:\n    profession: 3\n", "'tabs'"),
        ("tabs:\n  equipment:\n    first_level: 0\n", "'tabs'"),
    ],
)
def test_wrong_window_state_is_refused(tmp_path: Path, state: str, message: str) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", state)
    with pytest.raises(InvalidDataError, match=message):
        load_config()
