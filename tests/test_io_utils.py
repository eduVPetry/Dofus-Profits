"""Reading and writing the data files: damaged files are reported, never overwritten."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from app.models import io_utils
from app.models.dofus_types import GameItem, IdRecipeEntry, ItemEntry, RecipeEntry, ResourceEntry
from app.models.io_utils import (
    CorruptDataFileError,
    DataFileReadError,
    DataFileWriteError,
    InvalidDataError,
)

POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")


def _tmp_files(directory: Path) -> list[Path]:
    """Temporary files an atomic write left behind."""
    return [p for p in directory.iterdir() if p.name.endswith(".tmp")]


# ---------------------------------------------------------------- load_data
def test_load_data_missing_file_returns_empty_without_creating_anything(tmp_path: Path) -> None:
    missing = tmp_path / "nested" / "missing.json"

    assert io_utils.load_data(missing) == {}

    # Reads must not create files or directories: only saving a price writes
    assert not missing.exists()
    assert not missing.parent.exists()


def test_load_data_reads_existing_file(tmp_path: Path) -> None:
    filename = tmp_path / "data.json"
    payload = {"x": 1, "y": {"z": 2}}
    filename.write_text(json.dumps(payload), encoding="utf-8")

    assert io_utils.load_data(Path("data.json")) == payload


@pytest.mark.parametrize(
    "content",
    [
        '{"Espada": {"sell_price": 10',  # truncated mid-write
        '{"a": 1,}',  # invalid JSON
        "",  # empty file: what an interrupted legacy write leaves behind
        "   \n",
    ],
    ids=["truncated", "invalid", "empty", "whitespace"],
)
def test_load_data_corrupt_file_raises_and_leaves_file_untouched(tmp_path: Path, content: str) -> None:
    path = tmp_path / "ferreiro.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(CorruptDataFileError) as excinfo:
        io_utils.load_data(path)

    assert excinfo.value.path == path
    assert path.read_text(encoding="utf-8") == content


def test_load_data_non_object_root_is_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CorruptDataFileError):
        io_utils.load_data(path)


def test_load_data_invalid_utf8_is_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_bytes(b'{"Ferro": "\xff\xfe"}')
    with pytest.raises(CorruptDataFileError):
        io_utils.load_data(path)


def test_load_data_unreadable_path_raises_read_error(tmp_path: Path) -> None:
    directory = tmp_path / "is_a_directory.json"
    directory.mkdir()
    with pytest.raises(DataFileReadError):
        io_utils.load_data(directory)


@POSIX_ONLY
def test_load_data_permission_denied_raises_read_error(tmp_path: Path) -> None:
    path = tmp_path / "secret.json"
    path.write_text("{}", encoding="utf-8")
    path.chmod(0)
    try:
        if os.access(path, os.R_OK):  # running as root
            pytest.skip("permissions are not enforced for this user")
        with pytest.raises(DataFileReadError):
            io_utils.load_data(path)
    finally:
        path.chmod(0o644)


# ---------------------------------------------------------------- save_data
def test_save_data_writes_json_and_creates_parent_directories(tmp_path: Path) -> None:
    target = tmp_path / "data" / "servers" / "draco" / "recursos.json"
    data = {"name": "Dofus", "level": 200}

    io_utils.save_data(data, target)

    assert json.loads(target.read_text(encoding="utf-8")) == data
    assert _tmp_files(target.parent) == []


def test_unicode_names_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "servers" / "talkasha" / "caçador.json"
    data = {"Lã de Papatudo": {"price": 12}, "Poção de lembrança": {"price": 7}}

    io_utils.save_data(data, target)

    assert io_utils.load_data(target) == data
    assert "Lã de Papatudo" in target.read_text(encoding="utf-8")  # not \u-escaped


def test_data_files_stay_readable_and_diffable(tmp_path: Path) -> None:
    # One key per line, indented by four: people read these files and compare their versions
    target = tmp_path / "recursos.json"

    io_utils.save_data({"Ferro": {"price": 12}}, target)

    # (read as text: Windows ends the lines with \r\n, as it always has)
    assert target.read_text(encoding="utf-8") == '{\n    "Ferro": {\n        "price": 12\n    }\n}'


@POSIX_ONLY
def test_a_new_data_file_is_readable_by_others(tmp_path: Path) -> None:
    target = tmp_path / "data.json"  # the temporary file it comes from is private (0o600)

    io_utils.save_data({"a": 1}, target)

    assert target.stat().st_mode & 0o777 == 0o644


def test_save_data_replaces_atomically_from_same_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "data.json"
    target.write_text('{"old": 1}', encoding="utf-8")
    calls: list[tuple[str, Path]] = []
    real_replace = os.replace

    def spy_replace(src: str, dst: Path) -> None:
        calls.append((src, dst))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy_replace)

    io_utils.save_data({"new": 2}, target)

    assert len(calls) == 1
    src, dst = calls[0]
    assert Path(src).parent == target.parent  # same filesystem, so the rename is atomic
    assert dst == target
    assert io_utils.load_data(target) == {"new": 2}


def test_unserialisable_data_never_touches_the_file(tmp_path: Path) -> None:
    target = tmp_path / "data.json"
    target.write_text('{"keep": 1}', encoding="utf-8")

    with pytest.raises(TypeError):
        io_utils.save_data({"bad": object()}, target)

    assert target.read_text(encoding="utf-8") == '{"keep": 1}'
    assert _tmp_files(tmp_path) == []


@pytest.mark.parametrize("failing", ["fsync", "replace"])
def test_failure_during_write_keeps_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    target = tmp_path / "data.json"
    target.write_text('{"keep": 1}', encoding="utf-8")

    def boom(*args: Any, **kwargs: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, failing, boom)

    with pytest.raises(DataFileWriteError) as excinfo:
        io_utils.save_data({"new": 2}, target)

    assert excinfo.value.path == target
    assert target.read_text(encoding="utf-8") == '{"keep": 1}'
    assert _tmp_files(tmp_path) == []


def test_keyboard_interrupt_during_write_keeps_previous_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "data.json"
    target.write_text('{"keep": 1}', encoding="utf-8")

    def interrupt(fd: int) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "fsync", interrupt)

    with pytest.raises(KeyboardInterrupt):
        io_utils.save_data({"new": 2}, target)

    assert target.read_text(encoding="utf-8") == '{"keep": 1}'
    assert _tmp_files(tmp_path) == []


@POSIX_ONLY
def test_overwrite_preserves_file_permissions(tmp_path: Path) -> None:
    target = tmp_path / "data.json"
    target.write_text("{}", encoding="utf-8")
    target.chmod(0o640)

    io_utils.save_data({"a": 1}, target)

    assert target.stat().st_mode & 0o777 == 0o640


def test_windows_sharing_violation_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "data.json"
    real_replace = os.replace
    attempts: list[int] = []

    def flaky_replace(src: str, dst: Path) -> None:
        attempts.append(1)
        if len(attempts) < 3:
            raise PermissionError("file in use")
        real_replace(src, dst)

    monkeypatch.setattr(io_utils, "_IS_WINDOWS", True)
    monkeypatch.setattr(os, "replace", flaky_replace)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    io_utils.save_data({"a": 1}, target)

    assert len(attempts) == 3
    assert io_utils.load_data(target) == {"a": 1}


def test_windows_file_locked_through_every_retry_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "data.json"
    io_utils.save_data({"a": 1}, target)
    attempts: list[int] = []

    def locked(src: str, dst: Path) -> None:
        attempts.append(1)
        raise PermissionError("file in use")

    monkeypatch.setattr(io_utils, "_IS_WINDOWS", True)
    monkeypatch.setattr(os, "replace", locked)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    with pytest.raises(DataFileWriteError):  # never reported as saved
        io_utils.save_data({"a": 2}, target)

    assert len(attempts) == io_utils._REPLACE_RETRIES
    assert io_utils.load_data(target) == {"a": 1}  # the previous content is intact
    assert _tmp_files(tmp_path) == []


def test_permission_error_is_not_retried_outside_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []

    def denied(src: str, dst: Path) -> None:
        attempts.append(1)
        raise PermissionError("denied")

    monkeypatch.setattr(io_utils, "_IS_WINDOWS", False)
    monkeypatch.setattr(os, "replace", denied)

    with pytest.raises(DataFileWriteError):
        io_utils.save_data({"a": 1}, tmp_path / "data.json")
    assert len(attempts) == 1


# ---------------------------------------------------------------- typed loaders + validation
def test_typed_loaders_accept_existing_data_shapes(tmp_path: Path) -> None:
    items = {
        "Espada": {
            "sell_price": 1000,
            "craft_cost": 400,
            "profit": 600,
            "roi": 150.0,
            "time_updated": "2026-03-29T13:06:46.355855",
        },
        "Chapéu": {},  # created by the price update before its price is read
    }
    recipes = {
        "Espada": {"level": 10, "recipe": {"Ferro": 3}},
        "Sem nível": {"recipe": {}},  # level unknown (typed recipe)
        "Nível null": {"level": None, "recipe": {"Ferro": 1}},  # written by older API refreshes
    }
    resources = {"Ferro": {"price": 100, "time_updated": "2026-03-29T13:06:46"}, "Extra": {"price": 1, "id": 7}}
    (tmp_path / "items.json").write_text(json.dumps(items), encoding="utf-8")
    (tmp_path / "recipes.json").write_text(json.dumps(recipes), encoding="utf-8")
    (tmp_path / "resources.json").write_text(json.dumps(resources), encoding="utf-8")

    assert io_utils.load_items(Path("items.json")) == items
    assert io_utils.load_recipes(Path("recipes.json")) == recipes
    assert io_utils.load_resources(Path("resources.json")) == resources


@pytest.mark.parametrize(
    "loader, payload, fragment",
    [
        (io_utils.load_items, {"Espada": {"sell_price": "1.000"}}, "[Espada].sell_price"),
        (io_utils.load_items, {"Espada": {"sell_price": True}}, "[Espada].sell_price"),
        (io_utils.load_items, {"Espada": {"time_updated": "ontem"}}, "[Espada].time_updated"),
        (io_utils.load_items, {"Espada": {"roi": "alto"}}, "[Espada].roi"),
        (io_utils.load_resources, {"Ferro": {"time_updated": 1765108800}}, "[Ferro].time_updated"),
        (io_utils.load_items, {"Espada": 5}, "[Espada]: esperado um objeto"),
        (io_utils.load_resources, {"Ferro": {"price": 1.5}}, "[Ferro].price"),
        (io_utils.load_recipes, {"Espada": {"level": 10}}, "campo 'recipe' ausente"),
        (io_utils.load_recipes, {"Espada": {"level": "10", "recipe": {}}}, "[Espada].level"),
        (io_utils.load_recipes, {"Espada": {"level": 10, "recipe": {"Ferro": "3"}}}, "[Espada].recipe"),
    ],
)
def test_typed_loaders_reject_unexpected_structure(
    tmp_path: Path, loader: Any, payload: dict[str, Any], fragment: str
) -> None:
    path = tmp_path / "data.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(InvalidDataError) as excinfo:
        loader(path)

    assert fragment in excinfo.value.detail
    assert excinfo.value.path == path


def test_validation_reports_a_bounded_number_of_problems(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    path.write_text(json.dumps({f"R{i}": {"price": "x"} for i in range(25)}), encoding="utf-8")

    with pytest.raises(InvalidDataError) as excinfo:
        io_utils.load_resources(path)

    assert "e mais 15 problema(s)" in excinfo.value.detail


# ---------------------------------------------------------------- CSV
def test_load_csv_missing_returns_empty_without_creating(tmp_path: Path) -> None:
    path = tmp_path / "game_data" / "equipments.csv"
    assert io_utils.load_csv_data(path) == []
    assert not path.parent.exists()


def test_load_csv_empty_file_returns_empty(tmp_path: Path) -> None:
    path = tmp_path / "equipments.csv"
    path.write_text("", encoding="utf-8")
    assert io_utils.load_csv_data(path) == []


def test_csv_round_trip_unicode_and_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "game_data" / "resources.csv"

    io_utils.save_csv_data([{"name": "Lã de Papatudo", "level": 1}, {"name": "Ágata"}], path, fields=["name"])

    # same bytes as the previous csv.writer(newline="") implementation
    assert path.read_bytes() == "name\r\nLã de Papatudo\r\nÁgata\r\n".encode()
    assert io_utils.load_csv_data(path) == ["Lã de Papatudo", "Ágata"]
    assert _tmp_files(path.parent) == []


def test_save_csv_with_no_items_keeps_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "consumables.csv"
    path.write_text("name\nPoção\n", encoding="utf-8")

    io_utils.save_csv_data([], path)

    assert path.read_text(encoding="utf-8") == "name\nPoção\n"


def test_load_csv_invalid_utf8_is_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "equipments.csv"
    path.write_bytes(b"name\n\xff\n")
    with pytest.raises(CorruptDataFileError):
        io_utils.load_csv_data(path)


# ---------------------------------------------------------------- one list of fields (dofus_types)
@pytest.mark.parametrize(
    "shape, rules",
    [
        (ItemEntry, io_utils._ITEM_RULES),
        (ResourceEntry, io_utils._RESOURCE_RULES),
        (RecipeEntry, io_utils._RECIPE_RULES),
        (GameItem, io_utils._GAME_ITEM_RULES),
        (IdRecipeEntry, io_utils._ID_RECIPE_RULES),
    ],
    ids=["items", "resources", "recipes", "game-items", "game-recipes"],
)
def test_the_loaders_check_every_field_of_the_saved_shapes(shape: Any, rules: io_utils.Rules) -> None:
    """A field added to a TypedDict (or to the rules) and not to the other is caught here: the
    loader would let a wrong value through, or check a field the program never reads."""
    assert set(rules) == shape.__required_keys__ | shape.__optional_keys__


# ---------------------------------------------------------------- keyed by the game's item id
def test_records_by_id_are_saved_in_id_order_and_read_back(tmp_path: Path) -> None:
    items = tmp_path / "items.json"
    recipes = tmp_path / "ferreiro.json"

    io_utils.save_by_id(
        {303: {"name": "Ferro", "market": "recursos"}, 44: {"name": "Espada", "market": "equipamentos", "level": 7}},
        items,
    )
    io_utils.save_by_id({44: {"recipe": {303: 3}}}, recipes)

    assert list(json.loads(items.read_text(encoding="utf-8"))) == ["44", "303"]  # ids as text, in number order
    assert io_utils.load_game_items(items) == {
        44: {"name": "Espada", "market": "equipamentos", "level": 7},
        303: {"name": "Ferro", "market": "recursos"},
    }
    assert io_utils.load_game_recipes(recipes) == {44: {"recipe": {303: 3}}}


def test_records_by_id_are_empty_before_the_first_download(tmp_path: Path) -> None:
    assert io_utils.load_game_items(tmp_path / "items.json") == {}
    assert io_utils.load_game_recipes(tmp_path / "ferreiro.json") == {}


@pytest.mark.parametrize(
    "content, problem",
    [
        ({"Espada": {"name": "Espada", "market": "equipamentos"}}, "[Espada]: esperado o id numérico de um item"),
        ({"-1": {"name": "Espada", "market": "equipamentos"}}, "[-1]: esperado o id numérico de um item"),
        ({"44": {"market": "equipamentos"}}, "[44]: campo 'name' ausente"),
        ({"44": {"name": "", "market": "equipamentos"}}, "[44].name: esperado texto não vazio"),
        (
            {"44": {"name": "Espada", "market": "mercado"}},
            "[44].market: esperado equipamentos ou recursos ou consumíveis",
        ),
        ({"44": {"name": "Espada", "market": "recursos", "level": 1.5}}, "[44].level: esperado inteiro"),
        ({"44": {"name": "Espada", "market": "recursos", "type": None}}, "[44].type: esperado texto"),
        ({"44": ["Espada"]}, "[44]: esperado um objeto"),
    ],
    ids=["name-as-key", "negative", "no-name", "empty-name", "market", "level", "type", "not-object"],
)
def test_a_wrong_catalogue_is_refused_naming_the_problem(tmp_path: Path, content: object, problem: str) -> None:
    path = tmp_path / "items.json"
    path.write_text(json.dumps(content), encoding="utf-8")

    with pytest.raises(InvalidDataError) as raised:
        io_utils.load_game_items(path)

    assert problem in raised.value.detail and raised.value.path == path


@pytest.mark.parametrize(
    "content, problem",
    [
        ({"44": {}}, "[44]: campo 'recipe' ausente"),
        ({"44": {"recipe": {"Ferro": 3}}}, "[44].recipe: esperado objeto {id do ingrediente: quantidade inteira}"),
        ({"44": {"recipe": {"303": "3"}}}, "[44].recipe: esperado objeto {id do ingrediente: quantidade inteira}"),
        ({"Espada": {"recipe": {"303": 3}}}, "[Espada]: esperado o id numérico de um item"),
    ],
    ids=["no-recipe", "ingredient-name", "quantity-text", "name-as-key"],
)
def test_wrong_recipes_by_id_are_refused_naming_the_problem(tmp_path: Path, content: object, problem: str) -> None:
    path = tmp_path / "ferreiro.json"
    path.write_text(json.dumps(content), encoding="utf-8")

    with pytest.raises(InvalidDataError) as raised:
        io_utils.load_game_recipes(path)

    assert problem in raised.value.detail
