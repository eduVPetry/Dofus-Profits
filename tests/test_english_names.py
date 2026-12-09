"""The data files older versions named in Portuguese get their English names at start, and nothing else changes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models.english_names import NamesConflictError, rename_to_english
from app.models.io_utils import CorruptDataFileError, load_game_items
from app.models.path_utils import DataLayoutError, get_game_items_path, get_game_recipes_dir, get_prices_dir

CATALOGUE = {
    "1": {"name": "Espada", "market": "equipamentos", "level": 10, "type": "Espada"},
    "2": {"name": "Ferro", "market": "recursos", "level": 1},
    "3": {"name": "Poção", "market": "consumíveis"},
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_the_price_and_recipe_files_take_their_english_names() -> None:
    server = get_prices_dir() / "draco"
    _write(server / "ferreiro.json", '{"1": {"sell_price": 900}}')
    _write(server / "caçador.json", "{}")
    _write(server / "recursos.json", '{"2": {"price": 10}}')
    _write(get_game_recipes_dir() / "alfaiate.json", '{"1": {"recipe": {"2": 3}}}')

    rename_to_english()

    assert sorted(path.name for path in server.iterdir()) == ["hunter.json", "resources.json", "smith.json"]
    assert (server / "smith.json").read_text(encoding="utf-8") == '{"1": {"sell_price": 900}}'
    assert (server / "resources.json").read_text(encoding="utf-8") == '{"2": {"price": 10}}'
    assert [path.name for path in get_game_recipes_dir().iterdir()] == ["tailor.json"]


def test_the_catalogues_name_the_markets_in_english() -> None:
    for language in ("pt", "fr"):
        _write(get_game_items_path(language), json.dumps(CATALOGUE))

    rename_to_english()

    for language in ("pt", "fr"):
        catalogue = load_game_items(get_game_items_path(language))
        assert {item_id: item["market"] for item_id, item in catalogue.items()} == {
            1: "equipment",
            2: "resources",
            3: "consumables",
        }
        assert catalogue[1]["name"] == "Espada" and catalogue[1]["level"] == 10


def test_a_catalogue_already_in_english_is_not_rewritten() -> None:
    path = get_game_items_path()
    text = '{"1": {"name": "Espada", "market": "equipment"}}'
    _write(path, text)

    rename_to_english()

    assert path.read_text(encoding="utf-8") == text


def test_with_no_data_nothing_happens() -> None:
    rename_to_english()

    assert not get_prices_dir().exists() and not get_game_recipes_dir().exists()


def test_the_old_files_by_name_and_a_copy_in_progress_are_left_alone() -> None:
    old = get_prices_dir().parent / "servers" / "draco" / "ferreiro.json"
    _write(old, "{}")
    stopped = get_prices_dir() / ".draco.partial" / "ferreiro.json"
    _write(stopped, "{}")

    rename_to_english()

    assert old.is_file() and stopped.is_file()


def test_a_file_under_both_names_stops_the_start_and_nothing_changes() -> None:
    server = get_prices_dir() / "draco"
    _write(server / "ferreiro.json", '{"old": true}')
    _write(server / "smith.json", '{"new": true}')
    _write(server / "recursos.json", "{}")

    with pytest.raises(NamesConflictError) as refused:
        rename_to_english()

    assert isinstance(refused.value, DataLayoutError)
    assert refused.value.pairs == [(server / "ferreiro.json", server / "smith.json")]
    assert "ferreiro.json" in str(refused.value) and "smith.json" in str(refused.value)
    assert sorted(path.name for path in server.iterdir()) == ["ferreiro.json", "recursos.json", "smith.json"]


def test_a_damaged_catalogue_is_reported_and_not_changed() -> None:
    path = get_game_items_path()
    _write(path, '{"1": {"market": "recursos"')

    with pytest.raises(CorruptDataFileError):
        rename_to_english()

    assert path.read_text(encoding="utf-8") == '{"1": {"market": "recursos"'
