from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.config import Config, Thresholds, _serialize_dataclass, load_config, save_config


def test_from_dict_builds_config_and_sets_runtime_fields() -> None:
    data = {
        "servers": ["talkasha", "rafal"],
        "cities": ["Brakmar", "Bonta"],
        "default_city": "Brakmar",
        "professions": ["alfaiate", "ferreiro"],
        "thresholds": {
            "item_update_hours": 12,
            "resource_update_hours": 24,
            "scraping_update_hours": 6,
        },
        "last_scraped": "2025-01-02T03:04:05",
        "resources_blacklist": ["madeira-podre"],
        "equipment_blacklist": ["chapeu-ruim"],
        "consumables_blacklist": ["pocao-estragada"],
    }

    cfg = Config.from_dict(data)

    assert cfg.servers == ["talkasha", "rafal"]
    assert cfg.cities == ["Brakmar", "Bonta"]
    assert cfg.default_city == "Brakmar"
    assert cfg.professions == ["alfaiate", "ferreiro"]
    assert isinstance(cfg.thresholds, Thresholds)
    assert cfg.thresholds.item_update_hours == 12
    assert cfg.last_scraped == datetime(2025, 1, 2, 3, 4, 5)
    assert cfg.resources_blacklist == ["madeira-podre"]
    assert cfg.equipment_blacklist == ["chapeu-ruim"]
    assert cfg.consumables_blacklist == ["pocao-estragada"]
    assert cfg.current_city == "Brakmar"
    assert cfg.current_server == ""


def test_to_dict_does_not_persist_runtime_fields() -> None:
    cfg = Config(
        servers=["talkasha"],
        cities=["Brakmar"],
        default_city="Brakmar",
        professions=["ferreiro"],
        thresholds=Thresholds(12, 24, 6),
        last_scraped=datetime(2025, 1, 1, 0, 0, 0),
        resources_blacklist=["madeira-podre"],
        equipment_blacklist=["chapeu-ruim"],
        consumables_blacklist=["pocao-estragada"],
    )

    cfg.current_city = "Bonta"
    cfg.current_server = "talkasha"

    as_dict = cfg.to_dict()

    assert "current_city" not in as_dict
    assert "current_server" not in as_dict
    assert as_dict["servers"] == ["talkasha"]
    assert as_dict["cities"] == ["Brakmar"]
    assert as_dict["default_city"] == "Brakmar"
    assert as_dict["professions"] == ["ferreiro"]
    assert as_dict["thresholds"] == {
        "item_update_hours": 12,
        "resource_update_hours": 24,
        "scraping_update_hours": 6,
    }
    assert as_dict["last_scraped"] == "2025-01-01T00:00:00"
    assert as_dict["resources_blacklist"] == ["madeira-podre"]
    assert as_dict["equipment_blacklist"] == ["chapeu-ruim"]
    assert as_dict["consumables_blacklist"] == ["pocao-estragada"]


def test_save_and_load_roundtrip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    # create the directory that config.py expects
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    cfg = Config(
        servers=["talkasha", "rafal"],
        cities=["Brâkmàr", "Bõñtä"],  # Unicode characters
        default_city="Brâkmàr",  # Unicode
        professions=["ferreiro"],
        thresholds=Thresholds(10, 20, 30),
        last_scraped=datetime(2025, 2, 3, 4, 5, 6),
        resources_blacklist=["madeira-podrë"],  # Unicode
        equipment_blacklist=["chapéu-rüim"],  # Unicode
        consumables_blacklist=["poção-estragada"],  # Unicode
    )
    cfg.current_server = "talkasha"
    cfg.current_city = "Brâkmàr"  # Unicode (match default_city)

    # act: save
    save_config(cfg)
    saved_file = config_dir / "config.yaml"
    assert saved_file.exists()
    text = saved_file.read_text(encoding="utf-8")
    assert "talkasha" in text
    assert "Brâkmàr" in text  # Check Unicode is in file
    assert "current_server" not in text

    # act: load back
    loaded = load_config()
    assert loaded.servers == ["talkasha", "rafal"]
    assert loaded.cities == ["Brâkmàr", "Bõñtä"]  # Unicode
    assert loaded.default_city == "Brâkmàr"  # Unicode
    assert loaded.professions == ["ferreiro"]
    assert loaded.thresholds is not None
    assert loaded.thresholds.item_update_hours == 10
    assert loaded.resources_blacklist == ["madeira-podrë"]  # Unicode
    assert loaded.equipment_blacklist == ["chapéu-rüim"]  # Unicode
    assert loaded.consumables_blacklist == ["poção-estragada"]  # Unicode
    # runtime should be re-initialized
    assert loaded.current_city == "Brâkmàr"  # Unicode
    assert loaded.current_server == ""


def test_serialize_dict() -> None:
    data = {
        "a": 1,
        "b": {
            "c": 2,
        },
        "list": [1, 2, 3],
    }

    result = _serialize_dataclass(data)

    assert result == data
