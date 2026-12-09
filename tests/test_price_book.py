"""The price store: each price saved at once, invalid prices never stored, other programs' changes kept."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import app.models.price_book
from app.models import clock
from app.models.io_utils import CorruptDataFileError, DataFileWriteError
from app.models.price_book import PriceBook

NOW = datetime(2026, 12, 7, 12, 0, 0)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs at the same instant, so ages are exact."""
    monkeypatch.setattr(clock, "now", lambda: NOW)


def _write(path: Path, data: dict[str, object]) -> None:
    """Write a price file as another program would."""
    path.write_text(json.dumps(data), encoding="utf-8")


def test_set_price_is_saved_immediately(tmp_path: Path) -> None:
    path = tmp_path / "recursos.json"
    book = PriceBook.resources(path)

    book.set_price("Ferro", 120)

    assert json.loads(path.read_text(encoding="utf-8")) == {"Ferro": {"price": 120, "time_updated": NOW.isoformat()}}


@pytest.mark.parametrize("bad", [0, -1])
def test_invalid_prices_are_never_stored(tmp_path: Path, bad: int) -> None:
    path = tmp_path / "recursos.json"
    _write(path, {"Ferro": {"price": 100, "time_updated": "2026-12-07T11:00:00"}})
    book = PriceBook.resources(path)

    with pytest.raises(ValueError):
        book.set_price("Ferro", bad)

    assert json.loads(path.read_text(encoding="utf-8"))["Ferro"]["price"] == 100


def test_legacy_zero_is_unknown_and_never_fresh(tmp_path: Path) -> None:
    path = tmp_path / "ferreiro.json"
    _write(path, {"Espada": {"sell_price": 0, "time_updated": (NOW - timedelta(minutes=5)).isoformat()}})
    book = PriceBook.items(path)

    assert book.price("Espada") is None
    assert book.is_fresh("Espada", 12) is False


def test_freshness_requires_a_known_recent_price(tmp_path: Path) -> None:
    path = tmp_path / "recursos.json"
    _write(
        path,
        {
            "Recent": {"price": 5, "time_updated": (NOW - timedelta(hours=1)).isoformat()},
            "Old": {"price": 5, "time_updated": (NOW - timedelta(hours=3)).isoformat()},
            "NoTime": {"price": 5},
        },
    )
    book = PriceBook.resources(path)

    assert [book.is_fresh(n, 2) for n in ("Recent", "Old", "NoTime", "Absent")] == [True, False, False, False]


def test_legacy_derived_fields_are_left_untouched(tmp_path: Path) -> None:
    path = tmp_path / "ferreiro.json"
    _write(path, {"Espada": {"sell_price": 900, "craft_cost": 1, "profit": 899, "roi": 1.0}})
    book = PriceBook.items(path)

    book.set_price("Espada", 1000)

    stored = json.loads(path.read_text(encoding="utf-8"))["Espada"]
    assert stored["sell_price"] == 1000
    assert (stored["craft_cost"], stored["profit"], stored["roi"]) == (1, 899, 1.0)  # ignored, not deleted


def test_ensure_record_creates_an_empty_entry_once(tmp_path: Path) -> None:
    path = tmp_path / "ferreiro.json"
    book = PriceBook.items(path)

    book.ensure_record("Espada")
    book.set_price("Espada", 10)
    book.ensure_record("Espada")

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "Espada": {"sell_price": 10, "time_updated": NOW.isoformat()}
    }
    assert book.names() == ["Espada"]


# ---------------------------------------------------------------- two programs on the same file
# The window and the terminal may be open at the same time, each with its own copy of a file.
WRITERS = {
    "set_price": lambda book: book.set_price("Ouro", 50),
    "mark_suspicious": lambda book: book.mark_suspicious("Ouro"),
    "ensure_record": lambda book: book.ensure_record("Ouro"),
}


@pytest.mark.parametrize("write", WRITERS.values(), ids=WRITERS)
def test_a_change_keeps_what_another_program_saved_meanwhile(tmp_path: Path, write: object) -> None:
    path = tmp_path / "recursos.json"
    _write(path, {"Ferro": {"price": 10, "time_updated": "2026-12-01T00:00:00"}})
    window, terminal = PriceBook.resources(path), PriceBook.resources(path)

    terminal.set_price("Ferro", 777)
    assert callable(write)
    write(window)

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["Ferro"] == {"price": 777, "time_updated": NOW.isoformat()}  # not put back to 10
    assert "Ouro" in stored
    assert window.price("Ferro") == 777  # memory follows the file once it is written


def test_a_file_broken_meanwhile_is_reported_and_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "recursos.json"
    _write(path, {"Ferro": {"price": 10}})
    book = PriceBook.resources(path)
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(CorruptDataFileError):
        book.set_price("Ferro", 20)

    assert path.read_text(encoding="utf-8") == "{not json"
    assert book.price("Ferro") == 10


def test_a_failed_write_leaves_memory_as_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "recursos.json"
    _write(path, {"Ferro": {"price": 10}})
    book = PriceBook.resources(path)

    def fail(data: object, filename: Path) -> None:
        raise DataFileWriteError(filename, "disco cheio")

    monkeypatch.setattr(app.models.price_book, "save_data", fail)
    with pytest.raises(DataFileWriteError):
        book.set_price("Ferro", 20)

    assert book.price("Ferro") == 10  # not a price that only exists in memory
    assert json.loads(path.read_text(encoding="utf-8")) == {"Ferro": {"price": 10}}


def test_a_record_already_on_disk_is_not_written_again(tmp_path: Path) -> None:
    path = tmp_path / "ferreiro.json"
    _write(path, {"Espada": {"sell_price": 10}})
    book = PriceBook.items(path)
    before = path.stat().st_mtime_ns, path.read_bytes()

    book.ensure_record("Espada")

    assert (path.stat().st_mtime_ns, path.read_bytes()) == before


def test_names_are_listed_ignoring_case_accents_and_punctuation(tmp_path: Path) -> None:
    path = tmp_path / "recursos.json"
    _write(path, {name: {} for name in ("Poção-Ácida", "bota", "La", "Água", "Lã", "Poção de Cura")})
    book = PriceBook.resources(path)

    # "La" and "Lã" are the same for the order: the names themselves break the tie, whatever the file says
    assert book.listing(by_price=False) == ["Água", "bota", "La", "Lã", "Poção-Ácida", "Poção de Cura"]
    assert book.listing(by_price=False, reverse=True) == ["Poção de Cura", "Poção-Ácida", "Lã", "La", "bota", "Água"]
