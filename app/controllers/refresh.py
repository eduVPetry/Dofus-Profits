"""The price-reading loop for one market, shared by the price updates.

Prices read from the game younger than ``max_age_hours`` are kept; the others are read, and OCR
failures are collected and offered for manual entry after the batch. A price the player types is
always asked, even a recent one: the player is there anyway, and a price that needs fixing can be
typed at once (or with Edit prices).

OCR failures are never asked for during the batch, so the player can leave the program
reading on its own and type the missing prices at the end (``enter_manually``).

Rules common to all of them:

* names that another item of the same market also has are always typed by the player,
  because searching for them can open the wrong item;
* a price is saved as soon as it is known, so an interruption loses nothing;
* an OCR failure is never stored and never replaces a stored price;
* a suspicious reading (a price too low or inconsistent to trust: the lots disagree, or it is
  far below the saved price) is not stored
  and not asked for: the stored price is set aside and the item is incomplete until a
  price is read or typed;
* automated input only runs inside a checked automation session; when automation is
  unavailable, nothing is sent and the names go to manual entry;
* when the player has turned automatic reading off (``RefreshIO.automated``), no
  session is opened: every price of the market is typed, recent or not, the
  shared names among the others.

Typed prices are asked a list at a time (``RefreshIO.ask_prices``): the shared
names of a market, the names that could not be read, or the whole market with reading
off. The window shows the list as one form, and saves each price as it is confirmed
(``PriceRequest.save``); the answers are saved when the list closes.

Items are known by their id; the catalogue gives the name searched for in the market
and the name shown to the player (with its level when another item has that name too).
The names of a market are read in alphabetical order.

The service shows nothing itself: it reports each step as an event to ``RefreshIO.progress``
and asks for typed prices through ``RefreshIO.ask_prices`` with a list of ``PriceRequest``;
the window shows them (``app/views/update_log.py``, ``app/views/price_dialogs.py``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial

from ..models.dofus_types import ItemId
from ..models.game_items import GameItems
from ..models.price_book import AnyPriceBook
from ..services.automation import AutomationUnavailable, Session
from ..services.market_reading import Outcome, Reading, checked_against_saved


# ---------------------------------------------------------------- progress events
@dataclass(frozen=True)
class SharedNamesNotice:
    """Some names of ``category`` are shared by two items of the market: their prices will be typed."""

    category: str


@dataclass(frozen=True)
class ItemStarted:
    """Name ``count`` of ``total`` in this step is being handled; ``name`` is the item as the player
    sees it. The events that end its handling carry it as ``started``."""

    count: int
    total: int
    label: str  # what the price is: "Price"
    name: str


@dataclass(frozen=True)
class PriceKept:
    """The stored price is recent enough and is not read again."""

    started: ItemStarted
    price: int | None


@dataclass(frozen=True)
class PriceRead:
    """OCR read the price, and it is saved."""

    started: ItemStarted
    price: int


@dataclass(frozen=True)
class ReadingSuspicious:
    """A price too low or inconsistent to trust: not stored, the item is incomplete."""

    started: ItemStarted


@dataclass(frozen=True)
class PriceNotFound:
    """OCR found no price; ``note`` says why, when known."""

    started: ItemStarted
    note: str | None


@dataclass(frozen=True)
class TypingNotice:
    """Automatic reading is off: every price of this market is typed."""

    category: str


Event = SharedNamesNotice | TypingNotice | ItemStarted | PriceKept | PriceRead | ReadingSuspicious | PriceNotFound


@dataclass(frozen=True)
class PriceRequest:
    """A price the user is asked to type. An empty answer keeps ``current``."""

    name: str  # the item's name in the game: put on the clipboard for the market's search
    shown: str  # the item as the player sees it (with its level when another item has the name)
    current: int | None
    # Saves a price at once, as the player confirms it, so a crash before the list is answered keeps it
    save: Callable[[int], None] = field(default=lambda price: None, compare=False, repr=False)


@dataclass(frozen=True)
class RefreshIO:
    """The side effects the service needs, supplied by the window (and replaced in tests)."""

    copy: Callable[[str], None]  # put the name on the clipboard for the automatic market search
    # Prices the user types (label: "Price"), asked as one list: one answer per
    # request, in order; None = skipped. Putting the names on the clipboard for the user's search is up to it.
    ask_prices: Callable[[str, Sequence[PriceRequest]], list[int | None]]
    progress: Callable[[Event], None]  # what happened, to show
    read_price: Callable[[str], Reading]  # OCR for one name
    read_single_price: Callable[[str], Reading]  # the same, for an item the market sells one by one, not in lots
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
    # What buying an item read costs, where rounding it up differs from the price saved
    rounded_up_prices: dict[ItemId, int] = field(default_factory=dict)
    # What an ingredient read sells for, where that differs from the price saved, rounded up to be paid
    nearest_prices: dict[ItemId, int] = field(default_factory=dict)


def reading_order(items: Iterable[ItemId], catalogue: GameItems) -> list[ItemId]:
    """The items in the order their prices are read and asked: alphabetical by the game's name,
    items with the same name by level (an unknown level first), then by id."""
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
        _store_answer(book, item, answers[item], report)
    return report


def _ask(
    book: AnyPriceBook, items: list[ItemId], label: str, io: RefreshIO, catalogue: GameItems
) -> dict[ItemId, int | None]:
    """The answer typed for each of ``items``, asked as one list."""
    requests = [
        PriceRequest(catalogue.name(item), catalogue.label(item), book.price(item), partial(book.set_price, item))
        for item in items
    ]
    return dict(zip(items, io.ask_prices(label, requests), strict=True))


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
    max_age_hours: int,
    io: RefreshIO,
    report: RefreshReport | None = None,
) -> RefreshReport:
    """Bring the prices of ``items`` in one market up to date: prices read from the game younger
    than ``max_age_hours`` are kept; typed prices are always asked, even recent ones.

    The items ``typed_by_hand`` (the names the market's search cannot tell apart) are typed; the
    others are read from the game (or typed, with reading off). Each price is saved as soon as it
    is known. The items that could not be read are reported in ``not_found`` for the caller to
    offer for typing. A caller that passes its own ``report`` keeps what was done before a stop.
    """
    report = report if report is not None else RefreshReport()
    market = _Market(book, catalogue, label, max_age_hours, io, report)
    wanted = reading_order(items, catalogue)
    if not io.automated:  # nothing is sent to the game; the whole market is one list to type
        market.type_prices(wanted, TypingNotice(category))
        return report

    by_hand = set(typed_by_hand)
    others = [item for item in wanted if item not in by_hand]
    report.automated = others
    # Shared names: the market search may open the other item, so the user types the price
    market.type_prices([item for item in wanted if item in by_hand], SharedNamesNotice(category))
    market.read_prices(others)
    return report


@dataclass(frozen=True)
class _Market:
    """One market's step of an update: where its prices are kept, and what each item's outcome is reported to."""

    book: AnyPriceBook
    catalogue: GameItems
    label: str
    max_age_hours: int
    io: RefreshIO
    report: RefreshReport

    def type_prices(self, items: list[ItemId], notice: Event) -> None:
        """The user types these prices, asked as one list, recent ones too."""
        if not items:
            return
        self.io.progress(notice)
        enter_manually(self.book, items, self.label, self.io, self.catalogue, self.report)

    def read_prices(self, items: list[ItemId]) -> None:
        """Read these prices from the game, but for the recent ones, which are kept. The session is
        opened only when there is a price to read."""
        to_read = [item for item in items if not self._fresh(item)]
        if not to_read:
            self._keep_or_read(items)
            return
        try:
            with self.io.session():
                self._keep_or_read(items)
        except AutomationUnavailable as error:
            # Manual fallback (automation unavailable): nothing was sent
            self.io.report_unavailable(error)
            self.report.automation_unavailable = True
            self.report.not_found = to_read

    def _fresh(self, item: ItemId) -> bool:
        return self.book.is_fresh(item, self.max_age_hours)

    def _keep_or_read(self, items: list[ItemId]) -> None:
        """Handle each item in turn: its price kept when it is recent, read when it is not."""
        for count, item in enumerate(items, start=1):
            fresh = self._fresh(item)
            started = ItemStarted(count, len(items), self.label, self.catalogue.label(item))
            self.io.progress(started)
            if fresh:
                self.io.progress(PriceKept(started, self.book.price(item)))
                self.report.cached.append(item)
            else:
                self._record(item, self._read(item), started)

    def _read(self, item: ItemId) -> Reading:
        """Read one price from the game, as this book keeps it, and compare it with the one saved."""
        name = self.catalogue.name(item)
        self.io.copy(name)
        read = self.io.read_single_price if self.catalogue.single(item) else self.io.read_price
        found = read(name)
        if self.book.holds_resource_prices:
            if found.rounded_up is not None and found.price is not None:
                self.report.nearest_prices[item] = found.price
            found = found.for_buying()
        return checked_against_saved(found, self.book.saved_price(item))

    def _record(self, item: ItemId, reading: Reading, started: ItemStarted) -> None:
        """Save a price read, or say why there is none."""
        if reading.outcome is Outcome.PRICE and reading.price is not None:
            self.book.set_price(item, reading.price)  # saved at once: an abort keeps it
            self.report.read.append(item)
            if reading.rounded_up is not None:
                self.report.rounded_up_prices[item] = reading.rounded_up
            self.io.progress(PriceRead(started, reading.price))
        elif reading.outcome is Outcome.SUSPICIOUS:
            # Not stored, not asked; the item is incomplete until a trusted price comes
            self.book.mark_suspicious(item)
            self.report.suspicious.append(item)
            self.io.progress(ReadingSuspicious(started))
        else:
            self.io.progress(PriceNotFound(started, reading.note))
            self.report.not_found.append(item)  # offered for manual entry after the batch
