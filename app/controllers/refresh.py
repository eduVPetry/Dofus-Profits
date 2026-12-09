"""The price-reading loop for one market, shared by the three price updates.

What differs between them is stated as a ``RefreshPolicy``:

* the price update: reuse prices younger than the configured threshold; OCR failures
  are collected and offered for manual entry after the batch;
* rereading item prices (to fix a wrong one) and rereading resource prices: always read;
  failures are collected the same way.

OCR failures are never asked for during the batch, so the player can leave the program
reading on its own and type the missing prices at the end (``enter_manually``).

Rules common to all of them:

* blacklisted names are always typed by the player, because searching for them can
  open the wrong item;
* a price is saved as soon as it is known, so an interruption loses nothing;
* an OCR failure is never stored and never replaces a stored price;
* a suspicious reading (a single-digit unit price no other lot backs up) is not stored
  and not asked for: the stored price is set aside and the item is incomplete until a
  price is read or typed;
* automated input only runs inside a checked automation session; when automation is
  unavailable, nothing is sent and the names go to manual entry;
* when the player has turned automatic reading off (``RefreshIO.automated``), no
  session is opened: every price of the market that is not recent is typed, the
  blacklisted names among the others.

Typed prices are asked a list at a time (``RefreshIO.ask_prices``): the blacklisted
names of a market, the names that could not be read, or the whole market with reading
off. The window shows the list as one form; the terminal asks the names one by one,
each when the service takes its answer, so its lines come in the order the names are read.

The service prints nothing, so both interfaces can use it: it reports each step as an event to
``RefreshIO.progress`` and asks for typed prices through ``RefreshIO.ask_prices``
with a list of ``PriceRequest``. ``app/views/refresh_cli.py`` shows them in the terminal; a
window can show the same events its own way.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field

from ..models.price_book import AnyPriceBook
from ..services.automation import AutomationUnavailable, Session
from ..services.market_reading import Outcome, Reading


@dataclass(frozen=True)
class RefreshPolicy:
    """How one price update treats prices already stored."""

    reuse_fresh_hours: int | None  # None: read every price, even recent ones


def option1_policy(max_age_hours: int) -> RefreshPolicy:
    """The price update's policy: prices younger than ``max_age_hours`` are kept, not read again."""
    return RefreshPolicy(reuse_fresh_hours=max_age_hours)


OPTION4_POLICY = RefreshPolicy(reuse_fresh_hours=None)
OPTION5_POLICY = RefreshPolicy(reuse_fresh_hours=None)


# ---------------------------------------------------------------- progress events
@dataclass(frozen=True)
class BlacklistNotice:
    """Some names of ``category`` are blacklisted: their prices will be typed."""

    category: str


@dataclass(frozen=True)
class ItemStarted:
    """Name ``count`` of ``total`` in this step is being handled."""

    count: int
    total: int
    label: str  # what the price is: "Preço de venda" or "Preço de compra"
    name: str


@dataclass(frozen=True)
class PriceKept:
    """The stored price is recent enough and is not read again."""

    name: str
    price: int | None


@dataclass(frozen=True)
class PriceRead:
    """OCR read the price, and it is saved."""

    name: str
    price: int


@dataclass(frozen=True)
class ReadingSuspicious:
    """A single-digit price no other lot backs up: not stored, the item is incomplete."""

    name: str


@dataclass(frozen=True)
class PriceNotFound:
    """OCR found no price; ``note`` says why, when known."""

    name: str
    note: str | None


@dataclass(frozen=True)
class TypingNotice:
    """Automatic reading is off: the prices of this market that are not recent are typed."""

    category: str


@dataclass(frozen=True)
class StepEnded:
    """The blacklisted names, or the others, are done."""


Event = (
    BlacklistNotice | TypingNotice | ItemStarted | PriceKept | PriceRead | ReadingSuspicious | PriceNotFound | StepEnded
)


@dataclass(frozen=True)
class PriceRequest:
    """A price the user is asked to type. An empty answer keeps ``current``."""

    name: str
    current: int | None


@dataclass(frozen=True)
class RefreshIO:
    """The side effects the service needs, supplied by the CLI (and replaced in tests)."""

    copy: Callable[[str], None]  # put the name on the clipboard for the automatic market search
    # Prices the user types (label: "Preço de venda" or "Preço de compra"): one answer per request, in
    # order; None = skipped. They may come all at once (the window's list) or each as it is taken (the
    # terminal asks one by one). Putting the names on the clipboard for the user's search is up to it.
    ask_prices: Callable[[str, Sequence[PriceRequest]], Iterable[int | None]]
    progress: Callable[[Event], None]  # what happened, to show
    read_price: Callable[[str], Reading]  # OCR for one name
    session: Callable[[], AbstractContextManager[Session]]
    report_unavailable: Callable[[AutomationUnavailable], None]
    automated: bool = True  # False: the player turned automatic reading off; every price is typed


@dataclass
class RefreshReport:
    """What became of each name in one market: kept, read, typed, skipped, not found or suspicious."""

    cached: list[str] = field(default_factory=list)  # fresh enough, not read again
    read: list[str] = field(default_factory=list)  # read by OCR and saved
    manual: list[str] = field(default_factory=list)  # typed by the user and saved
    skipped: list[str] = field(default_factory=list)  # the user left the answer empty
    not_found: list[str] = field(default_factory=list)  # OCR failed, nothing asked yet
    suspicious: list[str] = field(default_factory=list)  # read, but not trusted: now incomplete
    automated: list[str] = field(default_factory=list)  # names handled by the automatic step (none when it is off)
    automation_unavailable: bool = False


def enter_manually(
    book: AnyPriceBook, names: Iterable[str], label: str, io: RefreshIO, report: RefreshReport | None = None
) -> RefreshReport:
    """Ask for each price, as one list; an empty answer leaves the stored price as it was."""
    report = report if report is not None else RefreshReport()
    names = list(names)
    answers = _ask(book, names, label, io)
    for count, name in enumerate(names, start=1):
        io.progress(ItemStarted(count, len(names), label, name))
        _store_answer(book, name, next(answers), report)
    return report


def _ask(book: AnyPriceBook, names: list[str], label: str, io: RefreshIO) -> Iterator[int | None]:
    """The answers for ``names``, in order. Taken one at a time with ``next``, right after the
    name's ``ItemStarted``: the terminal asks each only then, on the line that event began."""
    return iter(io.ask_prices(label, [PriceRequest(name, book.price(name)) for name in names]))


def _store_answer(book: AnyPriceBook, name: str, price: int | None, report: RefreshReport) -> None:
    """Save a typed price, or record that the user left it empty (the stored price stays)."""
    if price is None:
        report.skipped.append(name)
    else:
        book.set_price(name, price)
        report.manual.append(name)


def refresh_prices(
    book: AnyPriceBook,
    names: Iterable[str],
    blacklist: Iterable[str],
    *,
    label: str,
    category: str,
    policy: RefreshPolicy,
    io: RefreshIO,
) -> RefreshReport:
    """Bring the prices of ``names`` in one market up to date, following ``policy``.

    Blacklisted names are typed; the others are read from the game (or typed, with reading
    off). Each price is saved as soon as it is known. The names that could not be read are
    reported in ``not_found`` for the caller to offer for typing.
    """
    report = RefreshReport()
    wanted = set(names)
    blacklisted = sorted(wanted & set(blacklist))
    others = sorted(wanted - set(blacklist))
    report.automated = others if io.automated else []

    def fresh(name: str) -> bool:
        hours = policy.reuse_fresh_hours
        return hours is not None and book.is_fresh(name, hours)

    def kept(count: int, total: int, name: str) -> None:
        io.progress(ItemStarted(count, total, label, name))
        io.progress(PriceKept(name, book.price(name)))
        report.cached.append(name)

    def typed(names: list[str], notice: Event) -> None:
        """The user types these prices, asked as one list; recent ones are kept."""
        if not names:
            return
        io.progress(notice)
        # Decided once: the user may take long enough to type that a price would turn old in between
        recent = {name for name in names if fresh(name)}
        answers = _ask(book, [name for name in names if name not in recent], label, io)
        for count, name in enumerate(names, start=1):
            if name in recent:
                kept(count, len(names), name)
            else:
                io.progress(ItemStarted(count, len(names), label, name))
                _store_answer(book, name, next(answers), report)
        io.progress(StepEnded())

    if not io.automated:  # nothing is sent to the game; the whole market is one list to type
        typed(sorted(wanted), TypingNotice(category))
        return report

    # Blacklisted names: the market search is unreliable for them, so the user types the price
    typed(blacklisted, BlacklistNotice(category))

    # Everything else is read automatically
    to_read = [name for name in others if not fresh(name)]
    if not to_read:
        for count, name in enumerate(others, start=1):
            kept(count, len(others), name)
    else:
        try:
            with io.session():
                for count, name in enumerate(others, start=1):
                    if fresh(name):
                        kept(count, len(others), name)
                        continue
                    io.progress(ItemStarted(count, len(others), label, name))
                    io.copy(name)
                    reading = io.read_price(name)
                    if reading.outcome is Outcome.PRICE and reading.price is not None:
                        book.set_price(name, reading.price)  # saved at once: an abort keeps it
                        report.read.append(name)
                        io.progress(PriceRead(name, reading.price))
                        continue
                    if reading.outcome is Outcome.SUSPICIOUS:
                        # Not stored, not asked; the item is incomplete until a trusted price comes
                        book.mark_suspicious(name)
                        report.suspicious.append(name)
                        io.progress(ReadingSuspicious(name))
                        continue
                    io.progress(PriceNotFound(name, reading.note))
                    report.not_found.append(name)  # offered for manual entry after the batch
        except AutomationUnavailable as error:
            # Manual fallback (automation unavailable): nothing was sent
            io.report_unavailable(error)
            report.automation_unavailable = True
            report.not_found = to_read
    if others:
        io.progress(StepEnded())

    return report
