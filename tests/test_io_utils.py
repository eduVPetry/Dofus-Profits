from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import io_utils


def test_load_data_creates_file_if_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # make io_utils write/read inside tmp dir
    monkeypatch.chdir(tmp_path)

    missing = Path("missing.json")

    # Act
    data = io_utils.load_json_data(missing)

    # Assert
    assert data == {}
    created_file = tmp_path / "missing.json"
    assert created_file.exists()
    # file should actually contain {}
    assert json.loads(created_file.read_text(encoding="utf-8")) == {}


def test_load_data_reads_existing_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    filename = tmp_path / "data.json"
    payload = {"x": 1, "y": {"z": 2}}
    filename.write_text(json.dumps(payload), encoding="utf-8")

    result = io_utils.load_json_data(Path("data.json"))

    assert result == payload


def test_save_data_writes_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    target = Path("out.json")
    data = {"name": "Dofus", "level": 200}

    io_utils.save_json_data(data, target)

    saved_path = tmp_path / "out.json"
    assert saved_path.exists()

    loaded = json.loads(saved_path.read_text(encoding="utf-8"))
    assert loaded == data


def test_load_equipments_just_returns_typed_dict(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    # what the JSON will look like on disk
    equipments_json = {
        "sword_1": {"name": "Sword of Testing", "level": 50},
        "hat_1": {"name": "Hat of QA", "level": 10},
    }

    (tmp_path / "equipments.json").write_text(
        json.dumps(equipments_json),
        encoding="utf-8",
    )

    result = io_utils.load_json_equipments(Path("equipments.json"))

    # at runtime it's just a dict[str, dict[str, Any]] because of cast()
    assert result == equipments_json
    assert "sword_1" in result


def test_load_recipes_and_resources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    recipes_json = {
        "bread": {"ingredients": ["flour", "water"], "time": 5},
    }
    resources_json = {
        "flour": {"id": 1, "price": 100},
    }

    (tmp_path / "recipes.json").write_text(json.dumps(recipes_json), encoding="utf-8")
    (tmp_path / "resources.json").write_text(json.dumps(resources_json), encoding="utf-8")

    recipes = io_utils.load_json_recipes(Path("recipes.json"))
    resources = io_utils.load_json_resources(Path("resources.json"))

    assert recipes == recipes_json
    assert resources == resources_json
