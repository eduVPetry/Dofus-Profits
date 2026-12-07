"""Refresh service (ARC-01/02): one test group per policy, plus the rules they share."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from flow_harness import FakeDesktop

from app import automation, clock
from app.automation import AutomationUnavailable, Session
from app.io_utils import save_data
from app.market_reading import NOT_FOUND, SUSPICIOUS, Reading, price, wrong_item
from app.price_book import PriceBook
from app.refresh import (
    OPTION4_POLICY,
    OPTION5_POLICY,
    RefreshIO,
    RefreshPolicy,
    RefreshReport,
    enter_manually,
    option1_policy,
    refresh_prices,
)

NOW = datetime(2026, 12, 7, 12, 0, 0)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now", lambda: NOW)


class FakeIO:
    def __init__(
        self, market: dict[str, int | Reading], answers: Iterable[int | None] = (), desktop: FakeDesktop | None = None
    ) -> None:
        self.market = market
        self.answers: Iterator[int | None] = iter(answers)
        self.desktop = desktop or FakeDesktop()
        self.copied: list[str] = []
        self.reads: list[str] = []
        self.unavailable: list[AutomationUnavailable] = []

    def read(self, name: str) -> Reading:
        automation.checkpoint()  # like app/auto.py: only possible inside a session
        self.reads.append(name)
        value = self.market.get(name, NOT_FOUND)
        return value if isinstance(value, Reading) else price(value)

    def session(self) -> AbstractContextManager[Session]:
        return automation.session(self.desktop, lambda: True)

    def io(self) -> RefreshIO:
        return RefreshIO(
            copy=self.copied.append,
            ask_price=lambda: next(self.answers),
            read_price=self.read,
            session=self.session,
            report_unavailable=self.unavailable.append,
        )


@pytest.fixture
def book(tmp_path: Path) -> PriceBook:
    path = tmp_path / "recursos.json"
    save_data(
        {
            "Fresco": {"price": 10, "time_updated": (NOW - timedelta(minutes=30)).isoformat()},
            "Velho": {"price": 20, "time_updated": (NOW - timedelta(hours=5)).isoformat()},
        },
        path,
    )
    return PriceBook.resources(path)


def _run(
    book: PriceBook, io: FakeIO, names: list[str], policy: RefreshPolicy, blacklist: Sequence[str] = ()
) -> RefreshReport:
    return refresh_prices(
        book, names, blacklist, label="Preço de compra", category="recursos", policy=policy, io=io.io()
    )


# ---------------------------------------------------------------- option 1: reuse fresh prices, collect failures
def test_option1_reuses_fresh_prices_and_reads_stale_ones(book: PriceBook) -> None:
    io = FakeIO({"Velho": 25, "Novo": 7})

    report = _run(book, io, ["Fresco", "Velho", "Novo"], option1_policy(2))

    assert io.reads == ["Novo", "Velho"]  # alphabetical; Fresco reused
    assert (report.cached, sorted(report.read)) == (["Fresco"], ["Novo", "Velho"])
    assert book.price("Velho") == 25


def test_option1_everything_fresh_starts_no_session(book: PriceBook) -> None:
    io = FakeIO({})
    report = _run(book, io, ["Fresco"], option1_policy(2))
    assert report.cached == ["Fresco"] and io.desktop.sessions == 0


def test_option1_collects_failures_without_asking(book: PriceBook) -> None:
    io = FakeIO({}, answers=[])  # any question would raise StopIteration

    report = _run(book, io, ["Velho", "Novo"], option1_policy(2))

    assert report.not_found == ["Novo", "Velho"]
    assert book.price("Velho") == 20  # a failure never replaces a stored price
    assert book.price("Novo") is None


# ---------------------------------------------------------------- option 4: always read, ask at once (D-8)
def test_option4_reads_even_fresh_prices(book: PriceBook) -> None:
    io = FakeIO({"Fresco": 11})
    report = _run(book, io, ["Fresco"], OPTION4_POLICY)
    assert report.read == ["Fresco"] and book.price("Fresco") == 11


def test_option4_asks_at_once_and_keeps_price_when_skipped(book: PriceBook) -> None:
    io = FakeIO({"Fresco": 11}, answers=[None, 99])

    report = _run(book, io, ["Velho", "Novo", "Fresco"], OPTION4_POLICY)

    assert io.reads == ["Fresco", "Novo", "Velho"]
    assert (report.manual, report.skipped, report.not_found) == (["Velho"], ["Novo"], [])
    assert (book.price("Novo"), book.price("Velho")) == (None, 99)


def test_option4_unavailable_automation_asks_for_every_price(book: PriceBook) -> None:
    io = FakeIO({}, answers=[30, None], desktop=FakeDesktop(problem_list=["sem Tesseract"]))

    report = _run(book, io, ["Novo", "Velho"], OPTION4_POLICY)

    assert io.reads == [] and len(io.unavailable) == 1
    assert report.automation_unavailable
    assert (report.manual, report.skipped) == (["Novo"], ["Velho"])


# ---------------------------------------------------------------- option 5: always read, collect failures
def test_option5_reads_even_fresh_prices_and_collects_failures(book: PriceBook) -> None:
    io = FakeIO({"Fresco": 12})
    report = _run(book, io, ["Fresco", "Novo"], OPTION5_POLICY)
    assert (report.read, report.not_found) == (["Fresco"], ["Novo"])


def test_option5_unavailable_automation_reports_every_stale_name(book: PriceBook) -> None:
    io = FakeIO({}, desktop=FakeDesktop(problem_list=["sem DISPLAY"]))
    report = _run(book, io, ["Fresco", "Novo"], OPTION5_POLICY)
    assert report.not_found == ["Fresco", "Novo"] and report.automation_unavailable


# ---------------------------------------------------------------- shared rules
@pytest.mark.parametrize("policy", [option1_policy(2), OPTION4_POLICY, OPTION5_POLICY], ids=["opt1", "opt4", "opt5"])
def test_blacklisted_names_are_always_typed(book: PriceBook, policy: RefreshPolicy) -> None:
    io = FakeIO({"Velho": 1, "Novo": 2}, answers=[40, None])

    report = _run(book, io, ["Velho", "Novo"], policy, blacklist=["Velho", "Novo"])

    assert io.reads == [] and io.desktop.sessions == 0  # no automation for blacklisted names
    assert io.copied == ["Novo", "Velho"]  # copied for the user's own market search
    assert (report.manual, report.skipped) == (["Novo"], ["Velho"])
    assert book.price("Velho") == 20  # skipped: unchanged


def test_option1_reuses_fresh_blacklisted_prices(book: PriceBook) -> None:
    io = FakeIO({}, answers=[])
    report = _run(book, io, ["Fresco"], option1_policy(2), blacklist=["Fresco"])
    assert report.cached == ["Fresco"]


def test_automated_lists_the_non_blacklisted_names(book: PriceBook) -> None:
    io = FakeIO({"Novo": 1}, answers=[None])
    report = _run(book, io, ["Novo", "Velho"], OPTION5_POLICY, blacklist=["Velho"])
    assert report.automated == ["Novo"]


def test_enter_manually_reports_saved_and_skipped(book: PriceBook) -> None:
    io = FakeIO({}, answers=[5, None])
    report = enter_manually(book, ["Novo", "Velho"], "Preço de compra", io.io())
    assert (report.manual, report.skipped) == (["Novo"], ["Velho"])
    assert book.price("Novo") == 5 and book.price("Velho") == 20


# ---------------------------------------------------------------- suspicious readings (D-11)
@pytest.mark.parametrize("policy", [option1_policy(2), OPTION4_POLICY, OPTION5_POLICY], ids=["opt1", "opt4", "opt5"])
def test_suspicious_reading_is_not_stored_nor_asked_and_sets_the_old_price_aside(
    book: PriceBook, policy: RefreshPolicy
) -> None:
    io = FakeIO({"Velho": SUSPICIOUS}, answers=[])  # any question would raise StopIteration

    report = _run(book, io, ["Velho"], policy)

    assert report.suspicious == ["Velho"]
    assert (report.read, report.manual, report.not_found) == ([], [], [])
    assert book.price("Velho") is None and book.is_suspicious("Velho")  # incomplete (D-11 d)


def test_a_later_trusted_price_clears_the_suspicion(book: PriceBook) -> None:
    _run(book, FakeIO({"Velho": SUSPICIOUS}), ["Velho"], OPTION5_POLICY)
    _run(book, FakeIO({"Velho": 22}), ["Velho"], OPTION5_POLICY)
    assert book.price("Velho") == 22 and not book.is_suspicious("Velho")


def test_wrong_item_is_a_failure_that_keeps_the_old_price_and_says_what_opened(
    book: PriceBook, capsys: pytest.CaptureFixture[str]
) -> None:
    io = FakeIO({"Velho": wrong_item("Velho maior")})

    report = _run(book, io, ["Velho"], OPTION5_POLICY)

    assert report.not_found == ["Velho"] and book.price("Velho") == 20
    assert 'não encontrado (item aberto: "Velho maior")' in capsys.readouterr().out
