"""PER-05 / D-4: one data root, independent of the working directory."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from app.models import path_utils

REPO = Path(__file__).resolve().parents[1]


def test_without_override_the_root_is_the_repository_whatever_the_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Path computation only: nothing is read or written in the repository.
    monkeypatch.delenv(path_utils.DATA_ROOT_ENV)
    elsewhere = tmp_path / "outro" / "lugar"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)

    assert path_utils.data_root() == REPO
    assert path_utils.get_recipes_path("ferreiro") == REPO / "data" / "recipes" / "ferreiro.json"
    assert path_utils.get_config_path() == REPO / "config" / "config.yaml"


def test_override_points_every_path_at_the_data_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data = tmp_path / "dados"
    monkeypatch.setenv(path_utils.DATA_ROOT_ENV, str(data))

    assert path_utils.get_profession_path("draco", "caçador") == data / "data" / "servers" / "draco" / "caçador.json"
    assert path_utils.get_resources_path("draco") == data / "data" / "servers" / "draco" / "recursos.json"
    assert path_utils.get_game_data_resources_path() == data / "data" / "game_data" / "resources.csv"
    assert path_utils.get_local_config_path() == data / "config" / "local.yaml"
    assert path_utils.get_state_path() == data / "config" / "state.yaml"


def test_relative_override_is_resolved_once(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(path_utils.DATA_ROOT_ENV, "dados")
    assert path_utils.data_root() == tmp_path / "dados"


# Every helper, as the original per-function tests did (they asserted the old CWD rule, replaced in Phase 6).
@pytest.mark.parametrize(
    "helper, expected",
    [
        (lambda: path_utils.get_absolute_path(Path("some/dir/file.json")), "some/dir/file.json"),
        (lambda: path_utils.get_profession_path("talkasha", "alfaiate"), "data/servers/talkasha/alfaiate.json"),
        (lambda: path_utils.get_recipes_path("joalheiro"), "data/recipes/joalheiro.json"),
        (lambda: path_utils.get_resources_path("talkasha"), "data/servers/talkasha/recursos.json"),
        (path_utils.get_recipes_dir, "data/recipes"),
        (path_utils.get_game_data_dir, "data/game_data"),
        (path_utils.get_game_data_equipment_path, "data/game_data/equipments.csv"),
        (path_utils.get_game_data_resources_path, "data/game_data/resources.csv"),
        (path_utils.get_game_data_consumables_path, "data/game_data/consumables.csv"),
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


def test_data_left_in_the_old_folders_is_refused(tmp_path: Path) -> None:
    # D-32: the data moved from app/ to data/; a copy left behind would not be seen
    (tmp_path / "app" / "servers" / "draco").mkdir(parents=True)
    (tmp_path / "app" / "servers" / "draco" / "recursos.json").write_text("{}", encoding="utf-8")
    (tmp_path / "app" / "recipes").mkdir(parents=True)  # empty: nothing left there
    (tmp_path / "app" / "game_data").mkdir(parents=True)
    (tmp_path / "app" / "game_data" / "resources.csv").write_text("name\n", encoding="utf-8")

    with pytest.raises(path_utils.DataNotMovedError) as refused:
        path_utils.check_data_moved()

    assert refused.value.folders == [tmp_path / "app" / "servers", tmp_path / "app" / "game_data"]
    assert "data/" in str(refused.value) and str(tmp_path / "app" / "servers") in str(refused.value)


def test_moved_data_or_empty_old_folders_start_normally(tmp_path: Path) -> None:
    (tmp_path / "data" / "servers" / "draco").mkdir(parents=True)
    (tmp_path / "data" / "servers" / "draco" / "recursos.json").write_text("{}", encoding="utf-8")
    (tmp_path / "app" / "servers").mkdir(parents=True)  # left empty after the move

    path_utils.check_data_moved()  # no error
