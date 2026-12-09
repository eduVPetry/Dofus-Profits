"""The thresholds and the blacklists the player sets, shared by the terminal and the window.

config.yaml holds everyone's, and is never written: the player's own are saved in state.yaml
(``save_state``) once they differ from it, and restoring config.yaml's removes them from there. A
blacklist is the game language's: OCR misreads different names in each. A change that cannot be
saved is undone, so what is shown is always what is saved, and the error goes on to the interface.
"""

from __future__ import annotations

from dataclasses import replace

from ..models.config import (
    BLACKLIST_MARKETS,
    THRESHOLD_MAX_HOURS,
    THRESHOLD_MIN_HOURS,
    Blacklists,
    Config,
    Thresholds,
    save_state,
)
from ..models.dofus_types import market_label
from ..models.game_items import GameItems
from ..models.i18n import N_, _

# What each threshold is, as the terminal asks for it and the window labels it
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


def change_settings(config: Config, thresholds: Thresholds, blacklist: Blacklists) -> None:
    """Use ``thresholds``, and ``blacklist`` as the game language's, from now on, and save them at
    once. Raises ``SettingRefused`` for an hour count out of its range, and nothing changes."""
    _check_thresholds(thresholds)
    kept = Blacklists(*(list(dict.fromkeys(getattr(blacklist, market))) for market in BLACKLIST_MARKETS))
    language = config.game_language
    previous = config.thresholds, dict(config.blacklists)
    config.thresholds = thresholds
    config.blacklists[language] = kept
    try:
        save_state(config)
    except Exception:
        config.thresholds, config.blacklists = previous
        raise


def change_thresholds(config: Config, thresholds: Thresholds) -> None:
    """Use ``thresholds`` from now on, and save them. Raises ``SettingRefused`` for an hour count out
    of its range: the API's is never below its cooldown."""
    change_settings(config, thresholds, config.blacklist)


def blacklist_names(config: Config, market: str) -> list[str]:
    """The names always typed in ``market``, in the game's language."""
    return list(getattr(config.blacklist, market))


def change_blacklist(config: Config, market: str, names: list[str]) -> None:
    """Make ``names`` the game language's blacklist for ``market``, and save it; a name given twice is kept once."""
    change_settings(config, config.thresholds, replace(config.blacklist, **{market: names}))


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


def add_to_blacklist(config: Config, market: str, typed: str, catalogue: GameItems) -> str:
    """Add the item of ``market`` that ``typed`` means to the game language's blacklist and save it;
    returns its name as kept (``blacklisted_name``, which raises ``SettingRefused`` for a name refused)."""
    names = blacklist_names(config, market)
    name = blacklisted_name(catalogue, market, typed, names)
    change_blacklist(config, market, [*names, name])
    return name


def remove_from_blacklist(config: Config, market: str, name: str) -> None:
    """Take ``name`` off the game language's blacklist for ``market`` and save it."""
    change_blacklist(config, market, [each for each in blacklist_names(config, market) if each != name])


def restore_default_settings(config: Config) -> None:
    """Go back to config.yaml's thresholds and blacklist in the game's language, and save."""
    change_settings(config, config.default_thresholds, default_blacklist(config))


def default_blacklist(config: Config) -> Blacklists:
    """config.yaml's blacklist in the game's language."""
    return config.default_blacklists.get(config.game_language, Blacklists())
