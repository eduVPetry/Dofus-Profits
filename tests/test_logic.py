from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

import pytest

from app import logic
from app.dofus_types import EquipmentEntry, RecipeEntry, ResourceEntry


def test_ensure_fresh_with_none() -> None:
    assert logic.ensure_fresh(None, 5) is False


def test_ensure_fresh_true_when_within_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    # fake "now" to a fixed time
    fixed_now = datetime(2025, 1, 1, 12, 0, 0)
    monkeypatch.setattr(logic, "datetime", _FrozenDatetime(fixed_now))

    ts = fixed_now - timedelta(hours=2)
    assert logic.ensure_fresh(ts, 3) is True  # 2h < 3h


def test_ensure_fresh_false_when_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed_now = datetime(2025, 1, 1, 12, 0, 0)
    monkeypatch.setattr(logic, "datetime", _FrozenDatetime(fixed_now))

    ts = fixed_now - timedelta(hours=5)
    assert logic.ensure_fresh(ts, 3) is False  # 5h > 3h


def test_ensure_fresh_boundary_case(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that data exactly at the threshold boundary is considered stale."""
    threshold_hours = 24
    fixed_now = datetime(2025, 1, 1, 12, 0, 0)
    monkeypatch.setattr(logic, "datetime", _FrozenDatetime(fixed_now))

    exactly_at_threshold = fixed_now - timedelta(hours=threshold_hours)

    assert logic.ensure_fresh(exactly_at_threshold, threshold_hours) is False


def test_calculate_profit_and_roi() -> None:
    assert logic.calculate_profit(1000, 400) == 600
    assert logic.calculate_roi(600, 400) == pytest.approx(150.0)
    assert logic.calculate_roi(0, 0) == 0  # guard


def test_update_equipment_populates_fields() -> None:
    resources: dict[str, ResourceEntry] = {
        "madeira": {"price": 100},
        "ferro": {"price": 200},
    }
    recipes: dict[str, RecipeEntry] = {
        "machado": {
            "recipe": {
                "madeira": 2,  # 2 * 100 = 200
                "ferro": 1,  # 1 * 200 = 200
            },
            "level": 10,
        }
    }
    equipments: dict[str, EquipmentEntry] = {
        "machado": {
            "sell_price": 700,
        }
    }

    logic.update_equipment(resources, recipes, equipments, "machado")

    assert equipments["machado"]["craft_cost"] == 400
    assert equipments["machado"]["profit"] == 300
    assert equipments["machado"]["roi"] == pytest.approx(75.0)


def test_update_equipment_creates_entry_if_missing() -> None:
    resources: dict[str, ResourceEntry] = {"madeira": {"price": 50}}
    recipes: dict[str, RecipeEntry] = {
        "bastao": {
            "recipe": {"madeira": 3},  # 3 * 50 = 150
            "level": 5,
        }
    }
    equipments: dict[str, EquipmentEntry] = {}

    logic.update_equipment(resources, recipes, equipments, "bastao")

    assert "bastao" in equipments
    assert equipments["bastao"]["craft_cost"] == 150
    # sell_price was missing -> default 0 → profit negative
    assert equipments["bastao"]["sell_price"] == 0
    assert equipments["bastao"]["profit"] == -150


def test_update_equipment_handles_missing_resource_price() -> None:
    """Test that equipment with missing ingredient prices are handled gracefully."""
    recipes: dict[str, RecipeEntry] = {
        "sword": {
            "recipe": {"iron": 5, "wood": 2},
            "level": 10,
        }
    }
    resources: dict[str, ResourceEntry] = {
        "iron": {"price": 100},
        # "wood" is missing - no price data
    }
    equipments: dict[str, EquipmentEntry] = {"sword": {}}

    logic.update_equipment(resources, recipes, equipments, "sword")

    assert equipments["sword"]["craft_cost"] == 500  # 5*100 + 2*0


def test_update_all_saves_only_professions_that_use_updated_resources(monkeypatch: pytest.MonkeyPatch) -> None:
    # patch paths
    monkeypatch.setattr(logic, "get_profession_path", lambda s, p: Path(f"{s}-{p}.json"))
    monkeypatch.setattr(logic, "get_recipes_path", lambda p: Path(f"recipes-{p}.json"))

    files: dict[Path, dict] = {}

    def fake_load(path: Path) -> dict:
        return files.setdefault(path, {})

    saved: list[Path] = []

    def fake_save(data: dict, path: Path) -> None:
        saved.append(path)
        files[path] = data

    # setup
    files[Path("talkasha-alfaiate.json")] = {"chapeu": {"sell_price": 1000}}
    files[Path("recipes-alfaiate.json")] = {"chapeu": {"recipe": {"madeira": 1}, "level": 10}}
    files[Path("talkasha-ferreiro.json")] = {"espada": {"sell_price": 2000}}
    files[Path("recipes-ferreiro.json")] = {"espada": {"recipe": {"ferro": 3}, "level": 20}}

    logic.update_all_equipments_given_resources(
        resources={"madeira": {"price": 100}, "ferro": {"price": 999}},
        updated_resources={"madeira"},
        server="talkasha",
        PROFESSIONS=["alfaiate", "ferreiro"],
        load_data_func=fake_load,
        save_data_func=fake_save,
    )

    assert Path("talkasha-alfaiate.json") in saved
    assert Path("talkasha-ferreiro.json") not in saved


def test_update_all_recomputes_equipment_when_resource_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logic, "get_profession_path", lambda s, p: Path(f"{s}-{p}.json"))
    monkeypatch.setattr(logic, "get_recipes_path", lambda p: Path(f"recipes-{p}.json"))

    files: dict[Path, dict] = {
        Path("talkasha-alfaiate.json"): {"chapeu": {"sell_price": 500}},
        Path("recipes-alfaiate.json"): {"chapeu": {"recipe": {"madeira": 2}, "level": 10}},
    }

    def fake_load(path: Path) -> dict:
        return files.setdefault(path, {})

    def fake_save(data: dict, path: Path) -> None:
        files[path] = data

    logic.update_all_equipments_given_resources(
        resources={"madeira": {"price": 100}},
        updated_resources={"madeira"},
        server="talkasha",
        PROFESSIONS=["alfaiate"],
        load_data_func=fake_load,
        save_data_func=fake_save,
    )

    chapeu = files[Path("talkasha-alfaiate.json")]["chapeu"]
    assert chapeu["craft_cost"] == 200
    assert "profit" in chapeu
    assert "roi" in chapeu


def test_update_all_skips_non_dict_recipe(monkeypatch: pytest.MonkeyPatch) -> None:
    # Patch to avoid filesystem access
    monkeypatch.setattr(logic, "get_profession_path", lambda s, p: Path(f"{s}-{p}.json"))
    monkeypatch.setattr(logic, "get_recipes_path", lambda p: Path(f"recipes-{p}.json"))

    files: dict[Path, dict[str, Any]] = {
        Path("talkasha-alfaiate.json"): {"chapeu": {"sell_price": 1000}},
        Path("recipes-alfaiate.json"): {"chapeu": None},  # triggers `else` branch
    }

    saved: list[Path] = []

    logic.update_all_equipments_given_resources(
        resources={"madeira": {"price": 100}},
        updated_resources={"madeira"},
        server="talkasha",
        PROFESSIONS=["alfaiate"],
        load_data_func=lambda p: files[p],
        save_data_func=lambda d, p: saved.append(p),
    )

    # Since recipe wasn't a dict, it should not save anything
    assert saved == []


def test_get_equipment_info_str_formats_correctly() -> None:
    equipments: dict[str, EquipmentEntry] = {
        "chapeu": {
            "sell_price": 2000,
            "craft_cost": 500,
            "profit": 1500,
            "roi": 300.0,
        }
    }
    recipes: dict[str, RecipeEntry] = {
        "chapeu": {
            "level": 10,
            "recipe": {},
        }
    }

    s = logic.get_equipment_info_str(equipments, recipes, "chapeu")

    assert "chapeu" in s
    assert "Level 10" in s
    assert "Preço de Venda: 2.000" in s  # thousands with dot
    assert "Custo de Craft: 500" in s
    assert "Lucro: [#00FF00]1.500[/#00FF00] Kamas (ROI: 300.00%)" in s


def test_get_multiple_equipments_info_str_joins_with_blank_line() -> None:
    equipments: dict[str, EquipmentEntry] = {
        "a": {"sell_price": 1000, "craft_cost": 400, "profit": 600, "roi": 150.0},
        "b": {"sell_price": 2000, "craft_cost": 1200, "profit": 800, "roi": 66.66},
    }
    recipes: dict[str, RecipeEntry] = {
        "a": {"level": 10, "recipe": {}},
        "b": {"level": 20, "recipe": {}},
    }

    s = logic.get_multiple_equipments_info_str(equipments, recipes, ["a", "b"])

    # two blocks, separated by blank line
    parts = s.split("\n\n")
    assert len(parts) == 2
    assert "a" in parts[0]
    assert "b" in parts[1]


# helper for freezing datetime.now()
class _FrozenDatetime:
    """Simple stand-in object exposing a static .now()"""

    def __init__(self, fixed_now: datetime):
        self._fixed_now = fixed_now

    def now(self, tz: tzinfo | None = None) -> datetime:
        if tz:
            return self._fixed_now.replace(tzinfo=tz)
        return self._fixed_now
