"""Price refresh service (ARC-01, ARC-02): one loop for options 1, 4 and 5.

What differs between the options is stated as a ``RefreshPolicy``:

* option 1: reuse prices younger than the configured threshold; OCR failures are
  collected and offered for manual entry after the batch;
* option 4 (correction workflow, Q-05): always read; on an OCR failure ask for
  the price at once (D-8);
* option 5: always read; failures are collected as in option 1.

Rules common to all options:

* blacklisted names are always typed by the user (Q-06);
* a price is saved as soon as it is known (REL-02);
* an OCR failure is never stored and never replaces a stored price (Q-01);
* a suspicious reading (D-5, D-11) is not stored and not asked for: the stored
  price is set aside and the item is incomplete until a price is read or typed;
* automated input only runs inside a checked automation session (Q-09); when
  automation is unavailable, nothing is sent and the names go to manual entry (Q-08).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import Enum

from .automation import AutomationUnavailable, Session
from .market_reading import Outcome, Reading
from .price_book import PriceBook
from .render import format_kamas, format_price


class OnReadFailure(Enum):
    COLLECT = "collect"  # report it; the caller may offer manual entry afterwards
    ASK_NOW = "ask_now"  # ask the user for the price right away (D-8)


@dataclass(frozen=True)
class RefreshPolicy:
    reuse_fresh_hours: int | None  # None: read every price, even recent ones
    on_read_failure: OnReadFailure


def option1_policy(max_age_hours: int) -> RefreshPolicy:
    return RefreshPolicy(reuse_fresh_hours=max_age_hours, on_read_failure=OnReadFailure.COLLECT)


OPTION4_POLICY = RefreshPolicy(reuse_fresh_hours=None, on_read_failure=OnReadFailure.ASK_NOW)
OPTION5_POLICY = RefreshPolicy(reuse_fresh_hours=None, on_read_failure=OnReadFailure.COLLECT)


@dataclass(frozen=True)
class RefreshIO:
    """The side effects the service needs, supplied by the CLI (and replaced in tests)."""

    copy: Callable[[str], None]  # put the name on the clipboard for the market search
    ask_price: Callable[[], int | None]  # read a price typed by the user; None = skipped
    read_price: Callable[[str], Reading]  # OCR for one name
    session: Callable[[], AbstractContextManager[Session]]
    report_unavailable: Callable[[AutomationUnavailable], None]


@dataclass
class RefreshReport:
    cached: list[str] = field(default_factory=list)  # fresh enough, not read again
    read: list[str] = field(default_factory=list)  # read by OCR and saved
    manual: list[str] = field(default_factory=list)  # typed by the user and saved
    skipped: list[str] = field(default_factory=list)  # the user left the answer empty
    not_found: list[str] = field(default_factory=list)  # OCR failed, nothing asked yet (COLLECT)
    suspicious: list[str] = field(default_factory=list)  # read, but not trusted (D-11): now incomplete
    automated: list[str] = field(default_factory=list)  # names handled by the automatic step
    automation_unavailable: bool = False


def enter_manually(
    book: PriceBook, names: Iterable[str], label: str, io: RefreshIO, report: RefreshReport | None = None
) -> RefreshReport:
    """Ask for each price; an empty answer leaves the stored price as it was."""
    report = report if report is not None else RefreshReport()
    names = list(names)
    for count, name in enumerate(names, start=1):
        print(f"[{count}/{len(names)}] {label} de [{name}]: ", end="", flush=True)
        io.copy(name)
        _store_answer(book, name, io.ask_price(), report)
    return report


def _store_answer(book: PriceBook, name: str, price: int | None, report: RefreshReport) -> None:
    if price is None:
        report.skipped.append(name)
    else:
        book.set_price(name, price)
        report.manual.append(name)


def refresh_prices(
    book: PriceBook,
    names: Iterable[str],
    blacklist: Iterable[str],
    *,
    label: str,
    category: str,
    policy: RefreshPolicy,
    io: RefreshIO,
) -> RefreshReport:
    report = RefreshReport()
    wanted = set(names)
    blacklisted = sorted(wanted & set(blacklist))
    others = sorted(wanted - set(blacklist))
    report.automated = others

    def fresh(name: str) -> bool:
        hours = policy.reuse_fresh_hours
        return hours is not None and book.is_fresh(name, hours)

    def ask_now(name: str) -> None:
        print(
            f"Não foi possível ler o preço de [{name}]. Informe-o manualmente "
            f"(vazio mantém o preço atual: {format_price(book.price(name))}): ",
            end="",
            flush=True,
        )
        _store_answer(book, name, io.ask_price(), report)

    # Blacklisted names: the market search is unreliable for them, so the user types the price (Q-06)
    if blacklisted:
        print(f"Alguns {category} estão na blacklist e precisam ser atualizados manualmente.")
    for count, name in enumerate(blacklisted, start=1):
        print(f"[{count}/{len(blacklisted)}] {label} de [{name}]: ", end="", flush=True)
        if fresh(name):
            print(format_price(book.price(name)))
            report.cached.append(name)
        else:
            io.copy(name)
            _store_answer(book, name, io.ask_price(), report)
    if blacklisted:
        print()

    # Everything else is read automatically
    to_read = [name for name in others if not fresh(name)]
    if not to_read:
        for count, name in enumerate(others, start=1):
            print(f"[{count}/{len(others)}] {label} de [{name}]: {format_price(book.price(name))}")
            report.cached.append(name)
    else:
        try:
            with io.session() as session:
                for count, name in enumerate(others, start=1):
                    print(f"[{count}/{len(others)}] {label} de [{name}]: ", end="", flush=True)
                    if fresh(name):
                        print(format_price(book.price(name)))
                        report.cached.append(name)
                        continue
                    io.copy(name)
                    reading = io.read_price(name)
                    if reading.outcome is Outcome.PRICE and reading.price is not None:
                        book.set_price(name, reading.price)  # saved at once: an abort keeps it (REL-02)
                        report.read.append(name)
                        print(format_kamas(reading.price))
                        continue
                    if reading.outcome is Outcome.SUSPICIOUS:
                        # D-11: not stored, not asked; the item is incomplete until a trusted price comes
                        book.mark_suspicious(name)
                        report.suspicious.append(name)
                        print("leitura suspeita (preço de um dígito sem confirmação de outro lote)")
                        continue
                    print(f"não encontrado ({reading.note})" if reading.note else "não encontrado")
                    if policy.on_read_failure is OnReadFailure.ASK_NOW:
                        # The user types in the terminal: focus checks pause, and input resumes
                        # only once the game has the focus again.
                        with session.user_turn():
                            ask_now(name)
                    else:
                        report.not_found.append(name)
        except AutomationUnavailable as error:
            # Manual fallback (Q-08): nothing was sent
            io.report_unavailable(error)
            report.automation_unavailable = True
            if policy.on_read_failure is OnReadFailure.ASK_NOW:
                for name in to_read:
                    ask_now(name)
            else:
                report.not_found = to_read
    if others:
        print()

    return report
