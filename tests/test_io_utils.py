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
from app.models.dofus_types import GameItem, IdRecipeEntry, ItemEntry, ResourceEntry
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
        '{"Espada": {"price": 10',  # truncated mid-write
        '{"a": 1,}',  # invalid JSON
        "",  # empty file: what an interrupted write leaves behind
        "   \n",
    ],
    ids=["truncated", "invalid", "empty", "whitespace"],
)
def test_load_data_corrupt_file_raises_and_leaves_file_untouched(tmp_path: Path, content: str) -> None:
    path = tmp_path / "smith.json"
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
    target = tmp_path / "data" / "prices" / "draco" / "resources.json"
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
    target = tmp_path / "resources.json"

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


def test_save_flushes_the_file_to_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The tests skip the flush (conftest.py): this one checks a save still asks for it
    flushed: list[int] = []
    monkeypatch.setattr(os, "fsync", flushed.append)

    io_utils.save_data({"new": 2}, tmp_path / "data.json")

    assert flushed  # the temporary file's, before it replaces the old one (and the folder's, on POSIX)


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
        "44": {"price": 1000, "time_updated": "2026-03-29T13:06:46.355855"},
        "45": {},  # created by the price update before its price is read
    }
    resources = {"303": {"price": 100, "time_updated": "2026-03-29T13:06:46"}, "304": {"price": 1, "id": 7}}
    (tmp_path / "items.json").write_text(json.dumps(items), encoding="utf-8")
    (tmp_path / "resources.json").write_text(json.dumps(resources), encoding="utf-8")

    assert io_utils.load_item_prices(Path("items.json")) == {int(k): v for k, v in items.items()}
    assert io_utils.load_resource_prices(Path("resources.json")) == {int(k): v for k, v in resources.items()}


def test_item_prices_saved_under_the_old_key_are_read_as_price(tmp_path: Path) -> None:
    items = {
        "44": {"sell_price": 1000, "time_updated": "2026-03-29T13:06:46"},
        "45": {"sell_price": 5, "price": 7},  # both: the new name wins
    }
    (tmp_path / "items.json").write_text(json.dumps(items), encoding="utf-8")

    assert io_utils.load_item_prices(tmp_path / "items.json") == {
        44: {"price": 1000, "time_updated": "2026-03-29T13:06:46"},
        45: {"price": 7},
    }


def test_an_old_keys_wrong_value_is_reported_under_the_new_name(tmp_path: Path) -> None:
    (tmp_path / "items.json").write_text(json.dumps({"44": {"sell_price": "1.000"}}), encoding="utf-8")

    with pytest.raises(InvalidDataError, match=r"\[44\]\.price"):
        io_utils.load_item_prices(tmp_path / "items.json")


@pytest.mark.parametrize(
    "loader, payload, fragment",
    [
        (io_utils.load_item_prices, {"44": {"price": "1.000"}}, "[44].price"),
        (io_utils.load_item_prices, {"44": {"price": True}}, "[44].price"),
        (io_utils.load_item_prices, {"44": {"time_updated": "ontem"}}, "[44].time_updated"),
        (io_utils.load_resource_prices, {"303": {"time_updated": 1765108800}}, "[303].time_updated"),
        (io_utils.load_item_prices, {"44": 5}, "[44]: expected an object"),
        (io_utils.load_resource_prices, {"303": {"price": 1.5}}, "[303].price"),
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
    path.write_text(json.dumps({str(i): {"price": "x"} for i in range(25)}), encoding="utf-8")

    with pytest.raises(InvalidDataError) as excinfo:
        io_utils.load_resource_prices(path)

    assert "and 15 more problem(s)" in excinfo.value.detail


# ---------------------------------------------------------------- one list of fields (dofus_types)
@pytest.mark.parametrize(
    "shape, rules",
    [
        (ItemEntry, io_utils._PRICE_RULES),
        (ResourceEntry, io_utils._PRICE_RULES),
        (GameItem, io_utils._GAME_ITEM_RULES),
        (IdRecipeEntry, io_utils._ID_RECIPE_RULES),
    ],
    ids=["items", "resources", "game-items", "game-recipes"],
)
def test_the_loaders_check_every_field_of_the_saved_shapes(shape: Any, rules: io_utils.Rules) -> None:
    """A field added to a TypedDict (or to the rules) and not to the other is caught here: the
    loader would let a wrong value through, or check a field the program never reads."""
    assert set(rules) == shape.__required_keys__ | shape.__optional_keys__


# ---------------------------------------------------------------- keyed by the game's item id
def test_records_by_id_are_saved_in_id_order_and_read_back(tmp_path: Path) -> None:
    items = tmp_path / "items.json"
    recipes = tmp_path / "smith.json"

    io_utils.save_by_id(
        {303: {"name": "Ferro", "market": "resources"}, 44: {"name": "Espada", "market": "equipment", "level": 7}},
        items,
    )
    io_utils.save_by_id({44: {"recipe": {303: 3}}}, recipes)

    assert list(json.loads(items.read_text(encoding="utf-8"))) == ["44", "303"]  # ids as text, in number order
    assert io_utils.load_game_items(items) == {
        44: {"name": "Espada", "market": "equipment", "level": 7},
        303: {"name": "Ferro", "market": "resources"},
    }
    assert io_utils.load_game_recipes(recipes) == {44: {"recipe": {303: 3}}}


def test_records_by_id_are_empty_before_the_first_download(tmp_path: Path) -> None:
    assert io_utils.load_game_items(tmp_path / "items.json") == {}
    assert io_utils.load_game_recipes(tmp_path / "smith.json") == {}


@pytest.mark.parametrize(
    "content, problem",
    [
        ({"Espada": {"name": "Espada", "market": "equipment"}}, "[Espada]: expected an item's numeric id"),
        ({"-1": {"name": "Espada", "market": "equipment"}}, "[-1]: expected an item's numeric id"),
        ({"44": {"market": "equipment"}}, "[44]: field 'name' missing"),
        ({"44": {"name": "", "market": "equipment"}}, "[44].name: expected non-empty text"),
        (
            {"44": {"name": "Espada", "market": "mercado"}},
            "[44].market: expected equipment or resources or consumables or runes or souls or creatures",
        ),
        ({"44": {"name": "Espada", "market": "resources", "level": 1.5}}, "[44].level: expected whole number"),
        ({"44": {"name": "Espada", "market": "resources", "type": None}}, "[44].type: expected text"),
        ({"44": {"name": "Espada", "market": "equipment", "set": 1}}, "[44].set: expected text"),
        ({"44": {"name": "Pet", "market": "creatures", "single": 1}}, "[44].single: expected true or false"),
        ({"44": ["Espada"]}, "[44]: expected an object"),
    ],
    ids=["name-as-key", "negative", "no-name", "empty-name", "market", "level", "type", "set", "single", "not-object"],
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
        ({"44": {}}, "[44]: field 'recipe' missing"),
        ({"44": {"recipe": {"Ferro": 3}}}, "[44].recipe: expected object {ingredient id: whole quantity}"),
        ({"44": {"recipe": {"303": "3"}}}, "[44].recipe: expected object {ingredient id: whole quantity}"),
        ({"Espada": {"recipe": {"303": 3}}}, "[Espada]: expected an item's numeric id"),
    ],
    ids=["no-recipe", "ingredient-name", "quantity-text", "name-as-key"],
)
def test_wrong_recipes_by_id_are_refused_naming_the_problem(tmp_path: Path, content: object, problem: str) -> None:
    path = tmp_path / "smith.json"
    path.write_text(json.dumps(content), encoding="utf-8")

    with pytest.raises(InvalidDataError) as raised:
        io_utils.load_game_recipes(path)

    assert problem in raised.value.detail
