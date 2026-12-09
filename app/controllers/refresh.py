"""The price-reading loop for one market, shared by the three price updates.

What differs between them is stated as a ``RefreshPolicy``:

* the price update: reuse prices younger than the configured threshold; OCR failures
  are collected and offered for manual entry after the batch;
* rereading item prices (to fix a wrong one) and rereading resource prices: always read;
  failures are collected the same way.

OCR failures are never asked for during the batch, so the player can leave the program
reading on its own and type the missing prices at the end (``enter_manually``).

Rules common to all of them:

* blacklisted names, and names that another item of the same market also has, are
  always typed by the player, because searching for them can open the wrong item;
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

Items are known by their id; the catalogue gives the name searched for in the market
and the name shown to the player (with its level when another item has that name too).
The names of a market are read in alphabetical order.

The service prints nothing, so both interfaces can use it: it reports each step as an event to
``RefreshIO.progress`` and asks for typed prices through ``RefreshIO.ask_prices``
with a list of ``PriceRequest``. ``app/views/refresh_cli.py`` shows them in the terminal; a
window can show the same events its own way.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field

from ..models.dofus_types import ItemId
from ..models.game_items import GameItems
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
    """Some names of ``category`` are blacklisted, or shared by two items of the market: their prices
    will be typed."""

    category: str


@dataclass(frozen=True)
class ItemStarted:
    """Name ``count`` of ``total`` in this step is being handled. In every event, ``name`` is the
    item as the player sees it."""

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

    name: str  # the item's name in the game: put on the clipboard for the market's search
    shown: str  # the item as the player sees it (with its level when another item has the name)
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
    """What became of each item in one market: kept, read, typed, skipped, not found or suspicious."""

    cached: list[ItemId] = field(default_factory=list)  # fresh enough, not read again
    read: list[ItemId] = field(default_factory=list)  # read by OCR and saved
    manual: list[ItemId] = field(default_factory=list)  # typed by the user and saved
    skipped: list[ItemId] = field(default_factory=list)  # the user left the answer empty
    not_found: list[ItemId] = field(default_factory=list)  # OCR failed, nothing asked yet
    suspicious: list[ItemId] = field(default_factory=list)  # read, but not trusted: now incomplete
    automated: list[ItemId] = field(default_factory=list)  # handled by the automatic step (none when it is off)
    automation_unavailable: bool = False


def reading_order(items: Iterable[ItemId], catalogue: GameItems) -> list[ItemId]:
    """The items in the order their prices are read and asked: alphabetical by the game's name
    (as before items were known by id), items with the same name by level (an unknown level
    first), then by id."""
    return sorted(set(items), key=lambda item: (catalogue.name(item), catalogue.level(item) or 0, item))


def enter_manually(
    book: AnyPriceBook,
    items: Iterable[ItemId],
    label: str,
    io: RefreshIO,
    catalogue: GameItems,
    report: RefreshReport | None = None,
) -> RefreshReport:
    """Ask for each price, as one list; an empty answer leaves the stored price as it was."""
    report = report if report is not None else RefreshReport()
    items = list(items)
    answers = _ask(book, items, label, io, catalogue)
    for count, item in enumerate(items, start=1):
        io.progress(ItemStarted(count, len(items), label, catalogue.label(item)))
        _store_answer(book, item, next(answers), report)
    return report


def _ask(
    book: AnyPriceBook, items: list[ItemId], label: str, io: RefreshIO, catalogue: GameItems
) -> Iterator[int | None]:
    """The answers for ``items``, in order. Taken one at a time with ``next``, right after the
    item's ``ItemStarted``: the terminal asks each only then, on the line that event began."""
    requests = [PriceRequest(catalogue.name(item), catalogue.label(item), book.price(item)) for item in items]
    return iter(io.ask_prices(label, requests))


def _store_answer(book: AnyPriceBook, item: ItemId, price: int | None, report: RefreshReport) -> None:
    """Save a typed price, or record that the user left it empty (the stored price stays)."""
    if price is None:
        report.skipped.append(item)
    else:
        book.set_price(item, price)
        report.manual.append(item)


def refresh_prices(
    book: AnyPriceBook,
    items: Iterable[ItemId],
    typed_by_hand: Iterable[ItemId],
    *,
    catalogue: GameItems,
    label: str,
    category: str,
    policy: RefreshPolicy,
    io: RefreshIO,
) -> RefreshReport:
    """Bring the prices of ``items`` in one market up to date, following ``policy``.

    The items ``typed_by_hand`` (the blacklisted names, and the names the market's search cannot
    tell apart) are typed; the others are read from the game (or typed, with reading off). Each
    price is saved as soon as it is known. The items that could not be read are reported in
    ``not_found`` for the caller to offer for typing.
    """
    report = RefreshReport()
    wanted = reading_order(items, catalogue)
    by_hand = set(typed_by_hand)
    blacklisted = [item for item in wanted if item in by_hand]
    others = [item for item in wanted if item not in by_hand]
    report.automated = others if io.automated else []

    def fresh(item: ItemId) -> bool:
        hours = policy.reuse_fresh_hours
        return hours is not None and book.is_fresh(item, hours)

    def started(count: int, total: int, item: ItemId) -> None:
        io.progress(ItemStarted(count, total, label, catalogue.label(item)))

    def kept(count: int, total: int, item: ItemId) -> None:
        started(count, total, item)
        io.progress(PriceKept(catalogue.label(item), book.price(item)))
        report.cached.append(item)

    def typed(items: list[ItemId], notice: Event) -> None:
        """The user types these prices, asked as one list; recent ones are kept."""
        if not items:
            return
        io.progress(notice)
        # Decided once: the user may take long enough to type that a price would turn old in between
        recent = {item for item in items if fresh(item)}
        answers = _ask(book, [item for item in items if item not in recent], label, io, catalogue)
        for count, item in enumerate(items, start=1):
            if item in recent:
                kept(count, len(items), item)
            else:
                started(count, len(items), item)
                _store_answer(book, item, next(answers), report)
        io.progress(StepEnded())

    if not io.automated:  # nothing is sent to the game; the whole market is one list to type
        typed(wanted, TypingNotice(category))
        return report

    # Blacklisted names: the market search is unreliable for them, so the user types the price
    typed(blacklisted, BlacklistNotice(category))

    # Everything else is read automatically
    to_read = [item for item in others if not fresh(item)]
    if not to_read:
        for count, item in enumerate(others, start=1):
            kept(count, len(others), item)
    else:
        try:
            with io.session():
                for count, item in enumerate(others, start=1):
                    if fresh(item):
                        kept(count, len(others), item)
                        continue
                    started(count, len(others), item)
                    name, shown = catalogue.name(item), catalogue.label(item)
                    io.copy(name)
                    reading = io.read_price(name)
                    if reading.outcome is Outcome.PRICE and reading.price is not None:
                        book.set_price(item, reading.price)  # saved at once: an abort keeps it
                        report.read.append(item)
                        io.progress(PriceRead(shown, reading.price))
                        continue
                    if reading.outcome is Outcome.SUSPICIOUS:
                        # Not stored, not asked; the item is incomplete until a trusted price comes
                        book.mark_suspicious(item)
                        report.suspicious.append(item)
                        io.progress(ReadingSuspicious(shown))
                        continue
                    io.progress(PriceNotFound(shown, reading.note))
                    report.not_found.append(item)  # offered for manual entry after the batch
        except AutomationUnavailable as error:
            # Manual fallback (automation unavailable): nothing was sent
            io.report_unavailable(error)
            report.automation_unavailable = True
            report.not_found = to_read
    if others:
        io.progress(StepEnded())

    return report
