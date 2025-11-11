from __future__ import annotations

from pathlib import Path

import pytest

from app import path_utils


def test_get_absolute_path_uses_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Arrange: fake the current working directory
    monkeypatch.chdir(tmp_path)

    relative = Path("some/dir/file.json")

    # Act
    result = path_utils.get_absolute_path(relative)

    # Assert
    assert result == tmp_path / relative
    assert result.is_absolute()


def test_get_profession_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    server = "talkasha"
    profession = "alfaiate"

    result = path_utils.get_profession_path(server, profession)

    expected = tmp_path / "app" / "servers" / server / f"{profession}.json"
    assert result == expected


def test_get_recipes_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    profession = "joalheiro"

    result = path_utils.get_recipes_path(profession)

    expected = tmp_path / "app" / "recipes" / f"{profession}.json"
    assert result == expected


def test_get_resources_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    server = "talkasha"

    result = path_utils.get_resources_path(server)

    expected = tmp_path / "app" / "servers" / server / "recursos.json"
    assert result == expected


def test_get_game_data_equipment_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    result = path_utils.get_game_data_equipment_path()

    expected = tmp_path / "app" / "game_data" / "equipments.csv"
    assert result == expected


def test_get_game_data_resources_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    result = path_utils.get_game_data_resources_path()

    expected = tmp_path / "app" / "game_data" / "resources.csv"
    assert result == expected


def test_get_game_data_consumables_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    result = path_utils.get_game_data_consumables_path()

    expected = tmp_path / "app" / "game_data" / "consumables.csv"
    assert result == expected
