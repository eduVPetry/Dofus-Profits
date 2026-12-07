from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import clock
from app.price_book import PriceBook

NOW = datetime(2026, 12, 7, 12, 0, 0)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now", lambda: NOW)


def _write(path: Path, data: dict[str, object]) -> None:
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
