"""Configuration: shared config.yaml (never written), per-user local.yaml, program state.yaml."""

from __future__ import annotations

import os
from datetime import datetime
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
  api_update_hours: 6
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
    assert cfg.thresholds == Thresholds(12, 24, 6)
    assert cfg.blacklists["pt"] == Blacklists(["madeira-podrë"], ["chapéu-rüim"], ["poção-estragada"])
    assert cfg.game_language == "en" and cfg.interface_language == "en"  # a new player: English until they choose
    assert cfg.blacklist == Blacklists()  # English lists no names
    assert saved_interface_language() == "en"
    assert cfg.current_server == ""
    assert cfg.last_api_update is None and cfg.notifications is None


def test_the_professions_of_older_files_are_portuguese(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED.replace("  - tailor\n  - smith\n", "  - alfaiate\n  - ferreiro\n"))

    assert load_config().professions == ["tailor", "smith"]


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


def test_the_blacklists_of_older_files_are_portugueses(tmp_path: Path) -> None:
    old = "resources_blacklist:\n  - madeira-podrë\nequipment_blacklist:\n  - chapéu-rüim\n"
    _write(tmp_path, "config.yaml", SHARED.split("blacklists:")[0] + old)
    cfg = load_config()
    cfg.game_language = "pt"

    assert cfg.blacklist == Blacklists(resources=["madeira-podrë"], equipment=["chapéu-rüim"])
    cfg.game_language = "en"
    assert cfg.blacklist == Blacklists()


def test_the_real_repository_config_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    # Read-only: the tracked config.yaml must pass the new validation (legacy config still loads).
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
        ("  - smith\n", "  - smith\n  - goldsmith\n", "professions without known recipes: goldsmith"),
        ("  api_update_hours: 6\n", "", "'thresholds.api_update_hours' must be"),
        ("  item_update_hours: 12", "  item_update_hours: doze", "'thresholds.item_update_hours' must be"),
        ("  item_update_hours: 12", "  item_update_hours: 0", "'thresholds.item_update_hours' must be"),
        ("  api_update_hours: 6\n", "  api_update_hours: 6\n  extra_hours: 1\n", "unknown keys: extra_hours"),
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
        ("blacklists:\n", "resources_blacklist: [Ferro]\nblacklists:\n", "'blacklists' replaces"),
    ],
    ids=[
        "no-servers", "unknown-profession", "threshold-missing",
        "threshold-text", "threshold-zero", "threshold-unknown-key", "thresholds-missing", "blacklist-not-list",
        "no-professions", "blank-name", "name-not-text", "consumable-not-text", "unknown-language",
        "unknown-market", "language-not-mapping", "blacklists-not-mapping", "old-and-new-blacklists",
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
def test_a_time_left_in_config_yaml_by_an_old_version_is_ignored(tmp_path: Path) -> None:
    # Older versions kept the time in config.yaml; only state.yaml has it now, since config.yaml is never written
    _write(tmp_path, "config.yaml", SHARED + "last_scraped: '2026-03-29T13:06:46.355855'\n")
    assert load_config().last_api_update is None

    _write(tmp_path, "state.yaml", "last_api_update: '2026-12-08T13:56:27'\n")
    assert load_config().last_api_update == datetime(2026, 12, 8, 13, 56, 27)


# ---------------------------------------------------------------- the old names, still read
def test_the_old_names_are_still_read(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED.replace("api_update_hours", "scraping_update_hours"))
    _write(tmp_path, "state.yaml", "last_scraped: '2026-12-08T13:56:27'\n")

    cfg = load_config()

    assert cfg.thresholds.api_update_hours == 6
    assert cfg.last_api_update == datetime(2026, 12, 8, 13, 56, 27)


def test_with_both_names_the_new_one_is_used(tmp_path: Path) -> None:
    shared = SHARED.replace("  api_update_hours: 6\n", "  api_update_hours: 6\n  scraping_update_hours: 99\n")
    _write(tmp_path, "config.yaml", shared)
    _write(tmp_path, "state.yaml", "last_scraped: '2026-01-01T00:00:00'\nlast_api_update: '2026-12-08T00:00:00'\n")

    cfg = load_config()

    assert cfg.thresholds.api_update_hours == 6  # no "unknown key" either
    assert cfg.last_api_update == datetime(2026, 12, 8)


def test_the_state_is_written_with_the_new_name(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    state = _write(tmp_path, "state.yaml", "last_scraped: '2026-12-08T13:56:27'\nautomation: false\n")

    save_state(load_config())  # e.g. the reading switch turned

    text = state.read_text(encoding="utf-8")
    assert "last_api_update: '2026-12-08T13:56:27'\n" in text and "last_scraped" not in text
    assert "automation: false\n" in text  # nothing else lost
    assert load_config().last_api_update == datetime(2026, 12, 8, 13, 56, 27)


def test_an_old_name_with_a_wrong_value_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_scraped: ontem\n")
    with pytest.raises(InvalidDataError, match="ISO 8601 date"):
        load_config()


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
def test_reading_from_the_game_is_on_until_the_player_turns_it_off(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    assert load_config().automation is True  # no state.yaml: the default (on until the first release)

    _write(tmp_path, "state.yaml", "last_api_update: '2026-01-01T00:00:00'\n")
    assert load_config().automation is True  # a state.yaml from before the setting

    cfg = load_config()
    cfg.automation = False
    save_state(cfg)

    reloaded = load_config()
    assert reloaded.automation is False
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


def test_the_game_language_of_an_older_state_is_portuguese_until_the_player_changes_it(tmp_path: Path) -> None:
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "state.yaml", "last_api_update: '2026-01-01T00:00:00'\nautomation: false\n")
    cfg = load_config()
    assert cfg.game_language == "pt"  # a state.yaml from before the setting

    cfg.game_language = "es"
    save_state(cfg)

    reloaded = load_config()
    assert reloaded.game_language == "es"
    assert reloaded.automation is False and reloaded.last_api_update == datetime(2026, 1, 1)  # the rest kept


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
    "local",
    [
        "notifications:\n  recipients: [b@example.com]\n",
        "notifications:\n  sender: dofusprofits@gmail.com\n  recipients: [b@example.com]\n",
        "notifications:\n  topic: t\n  recipients: [b@example.com]\n",
    ],
    ids=["recipients", "old-template", "both"],
)
def test_a_local_file_from_the_e_mail_notifications_says_what_to_change(tmp_path: Path, local: str) -> None:
    # Ignoring it would leave the player waiting for notifications that never come
    _write(tmp_path, "config.yaml", SHARED)
    _write(tmp_path, "local.yaml", local)
    with pytest.raises(InvalidDataError) as excinfo:
        load_config()
    assert "ntfy" in excinfo.value.detail and "'topic'" in excinfo.value.detail


def test_city_settings_left_in_old_files_are_ignored(tmp_path: Path) -> None:
    # Prices are per server: the city settings were removed, and files that still have them load
    _write(tmp_path, "config.yaml", SHARED + "cities:\n  - Bonta\ndefault_city: Bonta\n")
    _write(tmp_path, "local.yaml", "default_city: Brakmar\n")
    assert load_config().servers == ["talkasha", "rafal"]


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
