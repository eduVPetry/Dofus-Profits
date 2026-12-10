"""The three price updates, shared by the terminal and the window.

Each update reads its prices market by market. For one market (``update_market``):

1. the user is told which market to open, and says when it is ready;
2. the prices are read (``app/controllers/refresh.py``, with the update's policy);
3. the price update notifies the user after more than ``NOTIFY_AFTER_READS`` readings, so a
   long run left alone can be checked from elsewhere (only when the prices were really read).
   The notification says what was read, whether the program now waits for the player, and,
   when the update is over, the most profitable items;
4. the prices that could not be read are offered for typing once the whole market is read,
   so the player can leave the reading running and type them on coming back.

A reading that stops while the player may be away (the game lost the focus, or an error) is
notified too, in every update: the player learns to come back. A stop of the player's own (the
abort key, the mouse corner, the window's Stop, Ctrl+C) is not.

What differs between the updates:

* the price update (``update_profits``): the items, then their ingredients; recent prices are
  kept (thresholds in ``config.yaml``); each item in the market that sells it;
* rereading item prices (``update_items``): the items only, read again even when recent; each
  item in the market that sells it;
* rereading resource prices (``update_resources``): the resources chosen, read again even when
  recent; each in the market that sells it.

Items are known by their id; the catalogue says which market sells each, and its name in the
game. A name the market's search cannot tell apart from another item's is always typed, as the
blacklisted names are.

The steps print nothing and ask nothing themselves: the questions and messages go through
``UpdateIO``, which the terminal (``main.py``) and the window supply. How to choose the items,
and the recipes typed for items without one, stay with each interface.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import Enum
from functools import partial

from ..models.config import BLACKLIST_MARKETS, Config, Thresholds
from ..models.dofus_types import ItemId, ResourceEntry, market_label
from ..models.game_items import GameItems
from ..models.i18n import N_, _, ngettext
from ..models.numbers import format_decimal, format_kamas
from ..models.price_book import AnyPriceBook, PriceBook
from ..models.profession import Profession
from ..models.professions import profession_label
from ..services.automation import AutomationAborted, StopCause
from ..services.market_reading import Reading
from .refresh import (
    REREAD_POLICY,
    Event,
    PriceRead,
    RefreshIO,
    RefreshPolicy,
    RefreshReport,
    StepEnded,
    enter_manually,
    option1_policy,
    refresh_prices,
)

log = logging.getLogger(__name__)

NOTIFY_AFTER_READS = 20  # notify after more than this many prices read in one market (price update only)
NOTIFY_BEST_ITEMS = 3  # how many of the most profitable items a finished update's notification names

# What a price is, told before each name, in the interface's language when shown
SELL_PRICE = N_("Sell price")
BUY_PRICE = N_("Buy price")


class Stage(Enum):
    """The price update's two stages, announced as each begins."""

    ITEMS = "items"
    INGREDIENTS = "ingredients"


STAGE_TEXT = {
    Stage.ITEMS: N_("Starting to read the prices of craftable items."),
    Stage.INGREDIENTS: N_("Starting to read the prices of resources for crafting."),
}

# Said when an update stops early, after what stopped it
PRICES_SAVED = N_("The prices obtained so far were saved.")

Reader = Callable[[str], Reading]  # reads one name's price in the open market (app/services/auto.py)


def game_readers(language: str) -> dict[str, Reader]:
    """Reading prices from the game, by market, the game in ``language``. The terminal and the
    window both read with these. Imported when an update starts: it needs OpenCV."""
    from ..services.auto import (
        fetch_consumable_price,
        fetch_equipment_price,
        fetch_resource_price,
        fetch_rune_price,
        fetch_soul_price,
    )

    return {
        "equipment": partial(fetch_equipment_price, language=language),
        "resources": partial(fetch_resource_price, language=language),
        "consumables": partial(fetch_consumable_price, language=language),
        "runes": partial(fetch_rune_price, language=language),
        "souls": partial(fetch_soul_price, language=language),
    }


@dataclass(frozen=True)
class Notification:
    """A notification telling the user how a long reading went, and whether the program waits for them."""

    subject: str
    text: str
    waiting: bool = False  # the program waits for the player: sent so that the phone alerts them


# Builds the notification from what became of the market's names
NotificationFor = Callable[[RefreshReport], Notification]


class StoppedByPlayer(Exception):
    """The player stopped the update from the interface (the window's Stop, or a market not opened)."""


@dataclass(frozen=True)
class UpdateIO:
    """What the update steps need from an interface."""

    refresh: Callable[[str], RefreshIO]  # the refresh service's side effects for a market
    go_to_market: Callable[[str], None]  # the user opens this market; returns once it is ready
    offer_manual_entry: Callable[[str], bool]  # type the prices of this market that could not be read?
    notify: Callable[[Notification], None]  # notify the user (nothing is sent when no topic is configured)
    stage: Callable[[Stage], None]  # the price update: the items or the ingredients begin


def blacklists(config: Config) -> dict[str, set[str]]:
    """The names typed by hand in each market, because searching for them is unreliable."""
    return {market: set(getattr(config.blacklist, market)) for market in BLACKLIST_MARKETS}


def typed_by_hand(catalogue: GameItems, items: Iterable[ItemId], blacklist: Iterable[str]) -> set[ItemId]:
    """The items whose price is typed rather than read: those of a blacklisted name, and those whose
    name another item of the same market also has, since the search would show either of them."""
    names = set(blacklist)
    shared = catalogue.shared_in_market()
    return {item for item in items if item in shared or catalogue.name(item) in names}


def update_market(
    book: AnyPriceBook,
    category: str,
    items: Iterable[ItemId],
    *,
    catalogue: GameItems,
    label: str,
    policy: RefreshPolicy,
    blacklist: Iterable[str],
    io: UpdateIO,
    notification: NotificationFor | None = None,
) -> RefreshReport:
    """Read the prices of ``items`` in one market, then offer to type the ones that could not be read.
    ``label`` says what the prices are (``SELL_PRICE`` or ``BUY_PRICE``)."""
    items = list(items)
    label = _(label)
    io.go_to_market(category)
    refresh_io = io.refresh(category)
    saved = 0  # prices read and saved so far: a notification of a stop says how many are kept

    def progress(event: Event) -> None:
        nonlocal saved
        if isinstance(event, PriceRead):
            saved += 1
        refresh_io.progress(event)

    try:
        report = refresh_prices(
            book,
            items,
            typed_by_hand(catalogue, items, blacklist),
            catalogue=catalogue,
            label=label,
            category=category,
            policy=policy,
            io=replace(refresh_io, progress=progress),
        )
    except StoppedByPlayer:
        raise
    except AutomationAborted as stop:
        if stop.cause is StopCause.FOCUS_LOST:
            reason = _("{reason}. Another window may have come in front of the game").format(reason=stop.reason)
            _notify_stop(io, _stopped(category, reason, saved))
        raise
    except Exception:
        # Only the computer shows the error: its text may hold paths, which must not leave it
        _notify_stop(io, _stopped(category, _("an unexpected error (see the message on the computer)"), saved))
        raise
    # Only prices really read count: none are when the automation could not start
    if notification is not None and len(report.read) > NOTIFY_AFTER_READS:
        io.notify(notification(report))
    if report.not_found and io.offer_manual_entry(category):
        enter_manually(book, report.not_found, label, refresh_io, catalogue, report)
        refresh_io.progress(StepEnded())
    return report


def _stopped(category: str, reason: str, saved: int) -> Notification:
    """The notification of a reading that stopped while the player may be away."""
    return Notification(
        subject=_("Price reading stopped"),
        text=_(
            "Reading the {market} market stopped: {reason}.\n"
            "Prices read and saved before the stop: {saved}.\n"
            "Come back to the computer to continue."
        ).format(market=market_label(category), reason=reason, saved=saved),
        waiting=True,
    )


def _notify_stop(io: UpdateIO, notification: Notification) -> None:
    """Notify a stopped reading; a failure to notify must not hide why the reading stopped."""
    try:
        io.notify(notification)
    except Exception:
        log.exception("the notification of a stopped reading failed")


def _best_items(data: Profession, items: Iterable[ItemId]) -> list[str]:
    """The lines naming the most profitable of ``items``, and how many could not be valued."""
    valued = [(data.label(item), data.valuation(item)) for item in items]
    profits = [(item, v.profit, v.roi) for item, v in valued if v.profit is not None]
    best = sorted(((item, p, r) for item, p, r in profits if p > 0), key=lambda e: (-e[1], e[0]))[:NOTIFY_BEST_ITEMS]
    lines = []
    if best:
        lines.append(_("Most profitable:"))
        for item, profit, roi in best:
            if roi is None:
                line = _("• {item}: {profit} profit").format(item=item, profit=format_kamas(profit))
            else:
                line = _("• {item}: {profit} profit (ROI {roi}%)").format(
                    item=item, profit=format_kamas(profit), roi=format_decimal(roi, 0)
                )
            lines.append(line)
    elif profits:
        lines.append(_("No item makes a profit at the current prices."))
    incomplete = len(valued) - len(profits)
    if incomplete:
        lines.append(
            ngettext(
                "{n} item with an incomplete calculation.", "{n} items with an incomplete calculation.", incomplete
            ).format(n=incomplete)
        )
    return lines


def _notification(
    report: RefreshReport,
    *,
    data: Profession,
    items: list[ItemId],
    what: str,
    levels: tuple[int, int] | None,
    next_market: str | None,
) -> Notification:
    """What the player needs to know, away from the computer, once a market of the price update is read:
    what was read, whether the program now waits for them and for what, and, at the end, the best items."""
    name = profession_label(data.name)
    profession = name[:1].upper() + name[1:]  # not capitalize(): it would lower German nouns ("alle Berufe")
    scope = _(", levels {first}-{last}").format(first=levels[0], last=levels[1]) if levels is not None else ""
    read, cached, not_found, suspicious = (
        len(report.read),
        len(report.cached),
        len(report.not_found),
        len(report.suspicious),
    )
    counts = [ngettext("{n} price read", "{n} prices read", read).format(n=read)]
    if cached:
        counts.append(ngettext("{n} recent one kept", "{n} recent ones kept", cached).format(n=cached))
    if not_found:
        counts.append(ngettext("{n} not read", "{n} not read", not_found).format(n=not_found))
    if suspicious:
        counts.append(ngettext("{n} suspicious", "{n} suspicious", suspicious).format(n=suspicious))
    lines = [
        _("{what} ({profession}{scope}): {counts}.").format(
            # The first letter only: capitalize() would lower German nouns ("herstellbare Ausrüstung")
            what=what[:1].upper() + what[1:],
            profession=name,
            scope=scope,
            counts=", ".join(counts),
        )
    ]
    if not_found:
        lines.append(
            ngettext("Waiting for you to type {n} price.", "Waiting for you to type {n} prices.", not_found).format(
                n=not_found
            )
        )
    elif next_market is not None:
        lines.append(
            _("Waiting for you to open the {market} market in the game.").format(market=market_label(next_market))
        )
    else:
        return Notification(
            subject=_("{profession}: update finished").format(profession=profession),
            text="\n".join([*lines, *_best_items(data, items)]),
        )
    return Notification(
        subject=_("{profession}: {what} read, waiting for you").format(profession=profession, what=what),
        text="\n".join(lines),
        waiting=True,
    )


def update_profits(
    data: Profession,
    item_ids: Iterable[ItemId],
    *,
    thresholds: Thresholds,
    blacklists: Mapping[str, Iterable[str]],
    io: UpdateIO,
    levels: tuple[int, int] | None = None,
) -> None:
    """The price update: the items' sell prices, then their ingredients' buy prices; recent prices are kept.
    ``levels`` is the range the items were chosen by, for the notification (None: chosen by name)."""
    items = list(item_ids)
    steps = (
        (Stage.ITEMS, data.items, set(items), SELL_PRICE, thresholds.item_update_hours, N_("craftable {market}")),
        (
            Stage.INGREDIENTS,
            data.resources,
            data.ingredients(items),
            BUY_PRICE,
            thresholds.resource_update_hours,
            "{market}",
        ),
    )
    by_market = {stage: data.catalogue.by_market(ids) for stage, _book, ids, *_rest in steps}
    # The markets in the order they are read, each with the one after it: the notification says
    # whether the program will wait for the player to open another
    order = [(stage, category) for stage, markets in by_market.items() for category in markets]
    next_market = dict(zip(order, [category for _stage, category in order[1:]] + [None], strict=True))
    for stage, book, _ids, label, max_age_hours, what in steps:
        io.stage(stage)
        for category, to_read in by_market[stage].items():
            update_market(
                book,
                category,
                to_read,
                catalogue=data.catalogue,
                label=label,
                policy=option1_policy(max_age_hours),
                blacklist=blacklists[category],
                io=io,
                notification=partial(
                    _notification,
                    data=data,
                    items=items,
                    what=_(what).format(market=market_label(category)),
                    levels=levels,
                    next_market=next_market[stage, category],
                ),
            )


def update_items(
    data: Profession, item_ids: Iterable[ItemId], *, blacklists: Mapping[str, Iterable[str]], io: UpdateIO
) -> None:
    """Rereading item prices: the items' sell prices, read again even when recent; each item in its market."""
    for category, items in data.catalogue.by_market(item_ids).items():
        update_market(
            data.items,
            category,
            items,
            catalogue=data.catalogue,
            label=SELL_PRICE,
            policy=REREAD_POLICY,
            blacklist=blacklists[category],
            io=io,
        )


def update_resources(
    book: PriceBook[ResourceEntry],
    items: Iterable[ItemId],
    *,
    catalogue: GameItems,
    blacklists: Mapping[str, Iterable[str]],
    io: UpdateIO,
    max_age_hours: int | None = None,
) -> None:
    """The resources' buy prices: read again even when recent (rereading), or, with ``max_age_hours``,
    those older than that only (the window's price update on the resources tab). Each is read in the
    market that sells it: a rune in the runes market, a soul stone in the souls market."""
    for category, in_market in catalogue.by_market(items).items():
        update_market(
            book,
            category,
            in_market,
            catalogue=catalogue,
            label=BUY_PRICE,
            policy=REREAD_POLICY if max_age_hours is None else option1_policy(max_age_hours),
            blacklist=blacklists[category],
            io=io,
        )
