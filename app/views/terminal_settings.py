"""The terminal menu's Settings: the thresholds, the blacklist, and a recipe update asked for now.

The window offers the same in its menu bar (``app/views/settings_dialog.py``); both go through
``app/controllers/settings.py`` and ``app/controllers/recipes.py``, so they save the same values and
refuse the same ones.
"""

from __future__ import annotations

from datetime import timedelta

from ..controllers.recipes import RecipesUpdateTooSoon, duration_label, recipes_update_wait, update_recipes_on_request
from ..controllers.settings import (
    THRESHOLD_LABELS,
    SettingRefused,
    add_to_blacklist,
    blacklist_names,
    change_thresholds,
    remove_from_blacklist,
    restore_default_settings,
)
from ..models.config import BLACKLIST_MARKETS, THRESHOLD_MAX_HOURS, THRESHOLD_MIN_HOURS, Config, Thresholds
from ..models.dofus_types import market_label
from ..models.game_items import GameItems
from ..models.i18n import _
from ..models.languages import GAME_LANGUAGES
from ..services.game_api import download_from_api
from .ui import get_bool_input, get_integer_input, show_error


def thresholds_summary(thresholds: Thresholds) -> str:
    """The three thresholds on one line, as the Settings menu shows them."""
    return _("items {items} h, resources {resources} h, recipes {recipes} h").format(
        items=thresholds.item_update_hours,
        resources=thresholds.resource_update_hours,
        recipes=thresholds.api_update_hours,
    )


def settings_menu(config: Config) -> None:
    """The Settings menu, until Back: each choice comes back to it."""
    while True:
        print(_("========== Settings =========="))
        wait = recipes_update_wait(config)
        update = _("Update the recipes from the API now")
        if wait > timedelta(0):
            update += " " + _("(possible again in {wait})").format(wait=duration_label(wait))
        labels = [
            _("Freshness thresholds: {summary}").format(summary=thresholds_summary(config.thresholds)),
            _("Blacklist ({language})").format(language=GAME_LANGUAGES[config.game_language]),
            update,
            _("Restore the default settings"),
            _("Back"),
        ]
        print("".join(f"{number}. {label}\n" for number, label in enumerate(labels, start=1)))
        choice = get_integer_input("", low=1, high=len(labels))
        if choice == 1:
            ask_thresholds(config)
        elif choice == 2:
            choose_blacklist_market(config)
        elif choice == 3:
            request_recipes_update(config)
        elif choice == 4:
            if get_bool_input(_("Go back to the freshness thresholds and the blacklist of config/config.yaml? [Y/N] ")):
                restore_default_settings(config)
                print(_("The default settings are back.") + "\n")
        else:
            return


def _ask_hours(label: str, current: int, low: int) -> int:
    """A whole number of hours in [low, THRESHOLD_MAX_HOURS]; an empty answer keeps ``current``."""
    prompt = _("{label} ({low} to {high}, now {current}; empty keeps it): ").format(
        label=label, low=low, high=THRESHOLD_MAX_HOURS, current=current
    )
    while True:
        text = input(prompt).strip()
        if not text:
            return current
        if text.isdigit() and low <= int(text) <= THRESHOLD_MAX_HOURS:
            return int(text)
        show_error(_("Enter a whole number of hours from {low} to {high}.").format(low=low, high=THRESHOLD_MAX_HOURS))


def ask_thresholds(config: Config) -> None:
    """Ask each threshold in turn, then save them. The recipes' is never below the cooldown that
    keeps the free API from being asked too often."""
    hours = {
        key: _ask_hours(_(THRESHOLD_LABELS[key]), getattr(config.thresholds, key), low)
        for key, low in THRESHOLD_MIN_HOURS.items()
    }
    thresholds = Thresholds(**hours)
    if thresholds == config.thresholds:
        print()
        return
    try:
        change_thresholds(config, thresholds)
    except SettingRefused as refused:
        show_error(str(refused))
        return
    print(_("Freshness thresholds: {summary}.").format(summary=thresholds_summary(thresholds)) + "\n")


def choose_blacklist_market(config: Config) -> None:
    """Ask which market's blacklist to change, then change it."""
    print(_("========== Blacklist ({language}) ==========").format(language=GAME_LANGUAGES[config.game_language]))
    for number, market in enumerate(BLACKLIST_MARKETS, start=1):
        print(f"{number}. {market_label(market).capitalize()}")
    back = len(BLACKLIST_MARKETS) + 1
    print(f"{back}. {_('Back')}\n")
    choice = get_integer_input("", low=1, high=back)
    if choice != back:
        edit_blacklist(config, BLACKLIST_MARKETS[choice - 1])


def edit_blacklist(config: Config, market: str) -> None:
    """Show one market's blacklist and add or remove names until Back."""
    while True:
        names = blacklist_names(config, market)
        print(
            _("========== Blacklist: {market} ({language}) ==========").format(
                market=market_label(market), language=GAME_LANGUAGES[config.game_language]
            )
        )
        print(_("Their prices are always typed, never read from the game."))
        print("".join(f"  - {name}\n" for name in names) or _("  (no names)") + "\n")
        print(f"1. {_('Add a name')}\n2. {_('Remove a name')}\n3. {_('Back')}\n")
        choice = get_integer_input("", low=1, high=3)
        if choice == 1:
            ask_blacklisted_name(config, market)
        elif choice == 2:
            ask_name_to_remove(config, market, names)
        else:
            return


def ask_blacklisted_name(config: Config, market: str) -> None:
    """Ask a name to add until one is added, or none is typed."""
    catalogue = GameItems.load(config.game_language)
    while True:
        text = input(_("Name to add, as the game writes it (empty to go back): ")).strip()
        if not text:
            print()
            return
        try:
            name = add_to_blacklist(config, market, text, catalogue)
        except SettingRefused as refused:
            show_error(str(refused))
            continue
        print(_("{name} added: its price will be typed.").format(name=name) + "\n")
        return


def ask_name_to_remove(config: Config, market: str, names: list[str]) -> None:
    """Ask which name to take off the list."""
    if not names:
        show_error(_("The list has no names."))
        print()
        return
    for number, name in enumerate(names, start=1):
        print(f"{number}. {name}")
    back = len(names) + 1
    print(f"{back}. {_('Back')}\n")
    choice = get_integer_input("", low=1, high=back)
    if choice == back:
        return
    name = names[choice - 1]
    remove_from_blacklist(config, market, name)
    print(_("{name} removed: its price will be read from the game again.").format(name=name) + "\n")


def request_recipes_update(config: Config) -> None:
    """Download the recipes now, as after a game update, unless the last download was too recent."""
    wait = recipes_update_wait(config)
    if wait > timedelta(0):
        show_error(str(RecipesUpdateTooSoon(wait)))
        print()
        return
    print(_("Updating the recipes from the API…"))
    try:
        error = update_recipes_on_request(config, download_from_api)
    except RecipesUpdateTooSoon as too_soon:  # the wait checked above; kept for the controller's rule
        show_error(str(too_soon))
        print()
        return
    if error is not None:
        show_error(
            _("The recipes could not be updated from the API: {error}. The local data was kept.").format(error=error)
        )
        print()
        return
    print(_("Recipes updated from the API.") + "\n")
