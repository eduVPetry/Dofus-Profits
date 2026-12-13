"""The thresholds, the blacklists, the notifications, the sale tax, the XP level window and the reading
from the game, as the player sets them in the window's Settings.

config.yaml holds everyone's, and is never written: the player's own are saved in state.yaml
(``save_state``) once they differ from it, and restoring config.yaml's removes them from there. A
blacklist is the game language's: OCR misreads different names in each. A change that cannot be
saved is undone, so what is shown is always what is saved, and the error goes on to the interface.
"""

from __future__ import annotations

import secrets

from ..models.config import (
    ABORT_KEYS,
    BLACKLIST_MARKETS,
    DEFAULT_NTFY_SERVER,
    NOTIFY_AFTER_READS_MAX,
    NOTIFY_AFTER_READS_MIN,
    NOTIFY_BEST_ITEMS_MAX,
    NOTIFY_BEST_ITEMS_MIN,
    READING_WAIT_MAX,
    READING_WAIT_MIN,
    SALE_TAX_MAX,
    SALE_TAX_MIN,
    THRESHOLD_MAX_HOURS,
    THRESHOLD_MIN_HOURS,
    XP_WINDOW_MAX,
    XP_WINDOW_MIN,
    Blacklists,
    Config,
    NotificationOptions,
    NotificationSettings,
    ReadingOptions,
    Thresholds,
    is_ntfy_server,
    is_ntfy_topic,
    save_state,
)
from ..models.dofus_types import market_label
from ..models.game_items import GameItems
from ..models.i18n import N_, _

# What each threshold is, as the window labels it
THRESHOLD_LABELS = {
    "item_update_hours": N_("Hours before an item's sell price is updated again"),
    "resource_update_hours": N_("Hours before a resource's buy price is updated again"),
    "api_update_hours": N_("Hours before the recipes are downloaded again at start"),
}


class SettingRefused(Exception):
    """A value the settings cannot take; the message says why, in the interface's language."""


def _check_thresholds(thresholds: Thresholds) -> None:
    """Raise ``SettingRefused`` for an hour count out of its range: the API's is never below its cooldown."""
    for key, low in THRESHOLD_MIN_HOURS.items():
        hours = getattr(thresholds, key)
        if not low <= hours <= THRESHOLD_MAX_HOURS:
            raise SettingRefused(
                _("Enter a whole number of hours from {low} to {high}.").format(low=low, high=THRESHOLD_MAX_HOURS)
            )


def notification_settings(topic: str, server: str) -> NotificationSettings | None:
    """Where the notifications typed go, or None with an empty topic (nothing is sent). An empty
    server means ntfy's own. Raises ``SettingRefused`` for a topic or server ntfy cannot take."""
    topic, server = topic.strip(), server.strip() or DEFAULT_NTFY_SERVER
    if not topic:
        return None
    if not is_ntfy_topic(topic):
        raise SettingRefused(_("A topic is made of letters, digits, '-' and '_', up to 64."))
    if not is_ntfy_server(server):
        raise SettingRefused(_("The server must be an https:// address, such as https://ntfy.sh."))
    return NotificationSettings(topic=topic, server=server.rstrip("/"))


def new_topic() -> str:
    """A topic name nobody could guess: whoever knows it can read the notifications."""
    return "dofus-profits-" + secrets.token_hex(8)


def change_settings(
    config: Config,
    thresholds: Thresholds,
    blacklist: Blacklists,
    notifications: NotificationSettings | None,
    *,
    sale_tax_percent: int | None = None,
    xp_level_window: int | None = None,
    notification_options: NotificationOptions | None = None,
    reading_options: ReadingOptions | None = None,
) -> None:
    """Use ``thresholds``, ``blacklist`` as the game language's, and ``notifications`` as the
    window's, ``sale_tax_percent`` (None: the tax stays) and ``xp_level_window`` (None: it stays) and
    ``notification_options`` and ``reading_options`` (None: they stay), from now on, and save them at once. Raises
    ``SettingRefused`` for an hour count, a tax, a window, a notification's number or a wait out of its range, or a key that cannot stop the
    reading, and nothing changes."""
    _check_thresholds(thresholds)
    tax = config.sale_tax_percent if sale_tax_percent is None else sale_tax_percent
    if not SALE_TAX_MIN <= tax <= SALE_TAX_MAX:
        raise SettingRefused(
            _("Enter a whole percentage from {low} to {high}.").format(low=SALE_TAX_MIN, high=SALE_TAX_MAX)
        )
    window = config.xp_level_window if xp_level_window is None else xp_level_window
    if not XP_WINDOW_MIN <= window <= XP_WINDOW_MAX:
        raise SettingRefused(
            _("Enter a whole number of levels from {low} to {high}.").format(low=XP_WINDOW_MIN, high=XP_WINDOW_MAX)
        )
    options = config.notification_options if notification_options is None else notification_options
    if not NOTIFY_AFTER_READS_MIN <= options.after_reads <= NOTIFY_AFTER_READS_MAX:
        raise SettingRefused(
            _("Enter a whole number of prices from {low} to {high}.").format(
                low=NOTIFY_AFTER_READS_MIN, high=NOTIFY_AFTER_READS_MAX
            )
        )
    if not NOTIFY_BEST_ITEMS_MIN <= options.best_items <= NOTIFY_BEST_ITEMS_MAX:
        raise SettingRefused(
            _("Enter a whole number of items from {low} to {high}.").format(
                low=NOTIFY_BEST_ITEMS_MIN, high=NOTIFY_BEST_ITEMS_MAX
            )
        )
    reading = config.reading_options if reading_options is None else reading_options
    if reading.abort_key not in ABORT_KEYS:
        raise SettingRefused(_("The stop key must be one of: {keys}.").format(keys=", ".join(ABORT_KEYS)))
    waits = (reading.search_wait_seconds, reading.panel_wait_seconds)
    if not all(READING_WAIT_MIN <= seconds <= READING_WAIT_MAX for seconds in waits):
        raise SettingRefused(
            _("Enter a whole number of seconds from {low} to {high}.").format(
                low=READING_WAIT_MIN, high=READING_WAIT_MAX
            )
        )
    kept = Blacklists(*(list(dict.fromkeys(getattr(blacklist, market))) for market in BLACKLIST_MARKETS))
    language = config.game_language
    previous = (
        config.thresholds,
        dict(config.blacklists),
        config.window_notifications,
        config.sale_tax_percent,
        config.xp_level_window,
        config.notification_options,
        config.reading_options,
    )
    config.reading_options = reading
    config.notification_options = options
    config.sale_tax_percent = tax
    config.xp_level_window = window
    config.window_notifications = notifications
    config.thresholds = thresholds
    config.blacklists[language] = kept
    try:
        save_state(config)
    except Exception:
        (
            config.thresholds,
            config.blacklists,
            config.window_notifications,
            config.sale_tax_percent,
            config.xp_level_window,
            config.notification_options,
            config.reading_options,
        ) = previous
        raise


def blacklisted_name(catalogue: GameItems, market: str, typed: str, names: list[str]) -> str:
    """The name of the item of ``market`` that ``typed`` means, as the game writes it: the price
    updates compare that. Case, accents and punctuation do not count in what is typed. Raises
    ``SettingRefused`` for a name no item of the market has in ``catalogue`` (the game language's),
    or one already in ``names``."""
    found = [item for item in catalogue.matching(typed.strip()) if catalogue.market(item) == market]
    if not typed.strip() or not found:
        raise SettingRefused(
            _("No item of the {market} market is called {name}.").format(
                market=market_label(market), name=typed.strip()
            )
        )
    name = catalogue.name(found[0])
    if name in names:
        raise SettingRefused(_("{name} is already on the list.").format(name=name))
    return name


def default_blacklist(config: Config) -> Blacklists:
    """config.yaml's blacklist in the game's language."""
    return config.default_blacklists.get(config.game_language, Blacklists())
