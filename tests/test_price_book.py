"""The price store: each price saved at once, by the item's id; invalid prices never stored, other programs'
changes kept."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import app.models.price_book
from app.models import clock
from app.models.dofus_types import GameItem, ItemEntry
from app.models.game_items import GameItems
from app.models.io_utils import CorruptDataFileError, DataFileWriteError, save_by_id
from app.models.price_book import PriceBook

NOW = datetime(2026, 12, 7, 12, 0, 0)
FERRO, ESPADA, OURO = 311, 44, 313  # the items' ids in the game


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs at the same instant, so ages are exact."""
    monkeypatch.setattr(clock, "now", lambda: NOW)


def _write(path: Path, data: dict[str, object]) -> None:
    """Write a price file as another program would."""
    path.write_text(json.dumps(data), encoding="utf-8")


def test_set_price_is_saved_immediately(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    book = PriceBook.resources(path)

    book.set_price(FERRO, 120)

    assert json.loads(path.read_text(encoding="utf-8")) == {"311": {"price": 120, "time_updated": NOW.isoformat()}}


def test_records_are_saved_in_id_order(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"313": {"price": 1}, "44": {"price": 2}})
    book = PriceBook.resources(path)

    book.set_price(FERRO, 3)

    assert list(json.loads(path.read_text(encoding="utf-8"))) == ["44", "311", "313"]  # by number, not as text
    assert book.ids() == [ESPADA, FERRO, OURO]


@pytest.mark.parametrize("bad", [0, -1])
def test_invalid_prices_are_never_stored(tmp_path: Path, bad: int) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"311": {"price": 100, "time_updated": "2026-12-07T11:00:00"}})
    book = PriceBook.resources(path)

    with pytest.raises(ValueError):
        book.set_price(FERRO, bad)

    assert json.loads(path.read_text(encoding="utf-8"))["311"]["price"] == 100


def test_freshness_requires_a_known_recent_price(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(
        path,
        {
            "1": {"price": 5, "time_updated": (NOW - timedelta(hours=1)).isoformat()},  # recent
            "2": {"price": 5, "time_updated": (NOW - timedelta(hours=3)).isoformat()},  # old
            "3": {"price": 5},  # no time
        },
    )
    book = PriceBook.resources(path)

    assert [book.is_fresh(item, 2) for item in (1, 2, 3, 4)] == [True, False, False, False]  # 4: no record


def test_a_file_from_before_the_rename_is_read_and_saved_under_the_new_key(tmp_path: Path) -> None:
    path = tmp_path / "smith.json"
    _write(path, {"44": {"sell_price": 10, "time_updated": NOW.isoformat()}, "45": {"sell_price": 20}})
    book = PriceBook.items(path)

    assert book.saved_price(ESPADA) == 10
    book.set_price(ESPADA + 1, 30)

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "44": {"price": 10, "time_updated": NOW.isoformat()},
        "45": {"price": 30, "time_updated": NOW.isoformat()},
    }


def test_ensure_records_creates_an_empty_entry_once(tmp_path: Path) -> None:
    path = tmp_path / "smith.json"
    book = PriceBook.items(path)

    book.ensure_records([ESPADA])
    book.set_price(ESPADA, 10)
    book.ensure_records([ESPADA])

    assert json.loads(path.read_text(encoding="utf-8")) == {"44": {"price": 10, "time_updated": NOW.isoformat()}}
    assert book.ids() == [ESPADA]


# ---------------------------------------------------------------- two programs on the same file
# Each has its own copy of the file.
WRITERS = {
    "set_price": lambda book: book.set_price(OURO, 50),
    "mark_suspicious": lambda book: book.mark_suspicious(OURO),
    "ensure_records": lambda book: book.ensure_records([OURO]),
}


@pytest.mark.parametrize("write", WRITERS.values(), ids=WRITERS)
def test_a_change_keeps_what_another_program_saved_meanwhile(tmp_path: Path, write: object) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"311": {"price": 10, "time_updated": "2026-12-01T00:00:00"}})
    window, other = PriceBook.resources(path), PriceBook.resources(path)

    other.set_price(FERRO, 777)
    assert callable(write)
    write(window)

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["311"] == {"price": 777, "time_updated": NOW.isoformat()}  # not put back to 10
    assert "313" in stored
    assert window.price(FERRO) == 777  # memory follows the file once it is written


def test_a_file_broken_meanwhile_is_reported_and_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"311": {"price": 10}})
    book = PriceBook.resources(path)
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(CorruptDataFileError):
        book.set_price(FERRO, 20)

    assert path.read_text(encoding="utf-8") == "{not json"
    assert book.price(FERRO) == 10


def test_a_failed_write_leaves_memory_as_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"311": {"price": 10}})
    book = PriceBook.resources(path)

    def fail(data: object, filename: Path) -> None:
        raise DataFileWriteError(filename, "disco cheio")

    monkeypatch.setattr(app.models.price_book, "save_by_id", fail)
    with pytest.raises(DataFileWriteError):
        book.set_price(FERRO, 20)

    assert book.price(FERRO) == 10  # not a price that only exists in memory
    assert json.loads(path.read_text(encoding="utf-8")) == {"311": {"price": 10}}


def test_a_record_already_on_disk_is_not_written_again(tmp_path: Path) -> None:
    path = tmp_path / "smith.json"
    _write(path, {"44": {"price": 10}})
    book = PriceBook.items(path)
    before = path.stat().st_mtime_ns, path.read_bytes()

    book.ensure_records([ESPADA])

    assert (path.stat().st_mtime_ns, path.read_bytes()) == before


def test_many_records_are_read_and_saved_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "smith.json"
    book = PriceBook.items(path)
    book.set_price(ESPADA, 10)
    calls: list[str] = []
    load = book._load

    def counted_load(file: Path) -> Mapping[int, ItemEntry]:
        calls.append("read")
        return load(file)

    def counted_save(entries: Mapping[int, object], file: Path) -> None:
        calls.append("save")
        save_by_id(entries, file)

    monkeypatch.setattr(book, "_load", counted_load)
    monkeypatch.setattr(app.models.price_book, "save_by_id", counted_save)
    book.ensure_records(range(1, 101))

    assert calls == ["read", "save"]
    assert book.ids() == list(range(1, 101))
    assert book.price(ESPADA) == 10  # an item already listed keeps its price

    book.ensure_records([])
    assert calls == ["read", "save"]  # nothing to list: the file is not even read


NAMES = {1: "Poção-Ácida", 2: "bota", 3: "Lã", 4: "Água", 5: "La", 6: "Poção de Cura"}


def _catalogue(names: dict[int, str], levels: dict[int, int] | None = None) -> GameItems:
    """A catalogue of resources with these names, and these levels (the others have none)."""
    items: dict[int, GameItem] = {item: {"name": name, "market": "resources"} for item, name in names.items()}
    for item, level in (levels or {}).items():
        items[item]["level"] = level
    return GameItems(items)


def test_names_are_listed_ignoring_case_accents_and_punctuation(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(path, {str(item): {} for item in NAMES})
    book = PriceBook.resources(path)
    order = _catalogue(NAMES).order

    def names(items: list[int]) -> list[str]:
        return [NAMES[item] for item in items]

    # "La" and "Lã" are the same for the order: the names themselves break the tie, whatever the ids say
    assert names(book.listing(order, by_price=False)) == [
        "Água",
        "bota",
        "La",
        "Lã",
        "Poção-Ácida",
        "Poção de Cura",
    ]
    assert names(book.listing(order, by_price=False, reverse=True)) == [
        "Poção de Cura",
        "Poção-Ácida",
        "Lã",
        "La",
        "bota",
        "Água",
    ]


def test_items_of_one_name_are_listed_by_level_then_id(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(path, {str(item): {} for item in (6, 7, 8, 9, 10)})
    book = PriceBook.resources(path)
    catalogue = _catalogue({6: "Pá", 7: "Pá", 8: "Ferro", 9: "Pá", 10: "Pá"}, levels={6: 100, 7: 59, 9: 59})

    # The level as a number (59 before 100), an unknown level first; the id when the levels are equal
    assert book.listing(catalogue.order, by_price=False) == [8, 10, 7, 9, 6]


def test_the_price_order_breaks_ties_by_name_and_puts_unknown_prices_last(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"1": {"price": 5}, "2": {"price": 3}, "3": {}, "4": {"price": 5}, "5": {}})
    book = PriceBook.resources(path)
    order = _catalogue({1: "Zinco", 2: "Cobre", 3: "Ouro", 4: "Ferro", 5: "Bronze"}).order

    assert book.listing(order, by_price=True) == [2, 4, 1, 5, 3]
    assert book.listing(order, by_price=True, reverse=True) == [4, 1, 2, 5, 3]  # equal prices: still by name


def test_items_without_a_record_are_listed_too_when_asked(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    _write(path, {"1": {"price": 5}, "2": {"price": 3}})
    book = PriceBook.resources(path)
    before = path.read_bytes()
    order = _catalogue({1: "Zinco", 2: "Cobre", 3: "Ouro", 4: "Bronze"}).order

    # Each once, even when it has a record; its price unknown, so last by price, and never written
    assert book.listing(order, by_price=False, also=[3, 4, 1]) == [4, 2, 3, 1]
    assert book.listing(order, by_price=True, also=[3, 4, 1]) == [2, 1, 4, 3]
    assert book.listing(order, by_price=True, reverse=True, also=[3, 4]) == [1, 2, 4, 3]
    assert book.ids() == [1, 2] and path.read_bytes() == before


def test_a_price_copied_from_another_book_keeps_the_time_it_was_seen(tmp_path: Path) -> None:
    book = PriceBook.resources(tmp_path / "resources.json")
    seen = NOW - timedelta(hours=3)

    book.set_price(FERRO, 120, observed=seen)

    assert book.updated(FERRO) == seen
    assert not book.is_fresh(FERRO, 2)
    assert book.updated(OURO) is None  # no record
