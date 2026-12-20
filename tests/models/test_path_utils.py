"""One data root, independent of the working directory, so the program finds its data wherever it is started."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.models import config, path_utils

REPO = Path(__file__).resolve().parents[2]


def test_without_override_the_root_is_the_repository_whatever_the_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Path computation only: nothing is read or written in the repository.
    monkeypatch.delenv(path_utils.DATA_ROOT_ENV)
    elsewhere = tmp_path / "outro" / "lugar"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)

    assert path_utils.data_root() == REPO
    assert path_utils.get_game_recipes_path("smith") == REPO / "data" / "game" / "recipes" / "smith.json"
    assert path_utils.get_config_path() == REPO / "config" / "config.yaml"


@pytest.fixture
def packaged(monkeypatch: pytest.MonkeyPatch) -> None:
    """The program as PyInstaller runs it, with no data folder chosen."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv(path_utils.DATA_ROOT_ENV)


_USER_FOLDERS = [("win32", "LOCALAPPDATA", "AppData/Local"), ("linux", "XDG_DATA_HOME", ".local/share")]


@pytest.mark.parametrize("system, variable, _default", _USER_FOLDERS)
def test_the_package_keeps_the_data_in_the_players_folder(
    packaged: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, system: str, variable: str, _default: str
) -> None:
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setenv(variable, str(tmp_path))
    root = tmp_path / "dofus-profits"

    assert path_utils.get_resource_prices_path("draco") == root / "data" / "prices" / "draco" / "resources.json"
    assert path_utils.get_game_items_path("en") == root / "data" / "game" / "items.en.json"
    # The pictures too: an update replaces the package's folder, and they would be downloaded again
    assert path_utils.get_icons_dir() == root / "data" / "icons"
    assert path_utils.get_local_config_path() == root / "config" / "local.yaml"
    assert path_utils.get_state_path() == root / "config" / "state.yaml"


@pytest.mark.parametrize("value", [None, "", "relative/folder"])
@pytest.mark.parametrize("system, variable, default", _USER_FOLDERS)
def test_the_players_folder_without_a_usable_variable_is_in_their_home(
    packaged: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    system: str,
    variable: str,
    default: str,
    value: str | None,
) -> None:
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    if value is None:
        monkeypatch.delenv(variable, raising=False)
    else:
        monkeypatch.setenv(variable, value)

    assert path_utils.data_root() == tmp_path / default / "dofus-profits"


def test_the_packages_shared_settings_come_with_it(packaged: None) -> None:
    assert path_utils.get_config_path() == REPO / "config" / "config.yaml"


def test_the_package_starts_and_saves_with_no_folder_yet(
    packaged: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(path_utils, "user_data_dir", lambda: tmp_path / "new" / "dofus-profits")
    cfg = config.load_config()
    cfg.game_language = "fr"

    config.save_state(cfg)

    assert (tmp_path / "new" / "dofus-profits" / "config" / "state.yaml").is_file()
    assert config.load_config().game_language == "fr"


def test_a_chosen_folder_is_used_by_the_package_too(
    packaged: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(path_utils.DATA_ROOT_ENV, str(tmp_path))
    assert path_utils.data_root() == tmp_path
    assert path_utils.get_config_path() == tmp_path / "config" / "config.yaml"


def test_override_points_every_path_at_the_data_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data = tmp_path / "dados"
    monkeypatch.setenv(path_utils.DATA_ROOT_ENV, str(data))

    assert path_utils.get_resource_prices_path("draco") == data / "data" / "prices" / "draco" / "resources.json"
    assert path_utils.get_local_config_path() == data / "config" / "local.yaml"
    assert path_utils.get_state_path() == data / "config" / "state.yaml"


def test_relative_override_is_resolved_once(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(path_utils.DATA_ROOT_ENV, "dados")
    assert path_utils.data_root() == tmp_path / "dados"


# Every helper resolves under the data root, not the working directory.
@pytest.mark.parametrize(
    "helper, expected",
    [
        (lambda: path_utils.get_absolute_path(Path("some/dir/file.json")), "some/dir/file.json"),
        (lambda: path_utils.get_game_recipes_path("jeweller"), "data/game/recipes/jeweller.json"),
        (lambda: path_utils.get_game_items_path("pt"), "data/game/items.pt.json"),
        (lambda: path_utils.get_game_items_path("en"), "data/game/items.en.json"),
        (lambda: path_utils.get_game_items_path("fr"), "data/game/items.fr.json"),
        (lambda: path_utils.get_game_items_path("es"), "data/game/items.es.json"),
        (lambda: path_utils.get_item_prices_path("talkasha", "tailor"), "data/prices/talkasha/tailor.json"),
        (lambda: path_utils.get_resource_prices_path("talkasha"), "data/prices/talkasha/resources.json"),
        (path_utils.get_icons_dir, "data/icons"),
        (path_utils.get_config_path, "config/config.yaml"),
        (path_utils.get_local_config_path, "config/local.yaml"),
        (path_utils.get_state_path, "config/state.yaml"),
    ],
)
def test_every_helper_is_absolute_under_the_data_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, helper: Callable[[], Path], expected: str
) -> None:
    monkeypatch.setenv(path_utils.DATA_ROOT_ENV, str(tmp_path))
    result = helper()
    assert result.is_absolute()
    assert result == tmp_path / expected


@pytest.mark.parametrize("language", ["it", "PT", "", "../en"])
def test_a_catalogue_in_an_unknown_language_has_no_path(language: str) -> None:
    with pytest.raises(ValueError, match="unknown game language"):
        path_utils.get_game_items_path(language)
