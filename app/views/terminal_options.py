"""The terminal menu's options: updating prices, the rankings and the resource prices.

Each option is called with the configuration from the menu in ``main.py``:

* ``option1``: Update prices and work out profits;
* ``option2``: See the item ranking;
* ``option3``: See resource prices;
* ``option4``: Reread item sell prices;
* ``option5``: Reread resource buy prices.

The update steps are shared with the window (``app/controllers/updates.py``); the terminal's side of
them is ``app/views/terminal_update.py``.

With more than one profession, All professions ranks and updates every profession's items together
(``AllProfessions``), as in the window; the XP sorts are not offered then, since they need the
player's level in one profession.

Items are typed by name and known by their id: each name typed is looked up in the game's
catalogue (``choose_items``), and when it is the name of several items the player chooses one.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import replace

from ..controllers.updates import blacklists, update_items, update_profits, update_resources
from ..models.config import Config
from ..models.dofus_types import IdRecipeEntry, ItemId
from ..models.game_items import GameItems
from ..models.game_recipes import every_ingredient
from ..models.i18n import _
from ..models.path_utils import get_resource_prices_path
from ..models.price_book import PriceBook
from ..models.profession import AllProfessions, Profession
from ..models.professions import ALL_PROFESSIONS, profession_label
from ..models.ranking import SORTS
from .render import format_price, render_items, render_ranking
from .terminal_update import update_io
from .ui import (
    display_items,
    get_bool_input,
    get_integer_input,
    get_level_interval_input,
    get_names_input,
    get_profession_input,
    get_quantities_input,
    show_error,
)


def describe(catalogue: GameItems, item: ItemId, among: Collection[ItemId]) -> str:
    """An item as the player chooses it among items of the same name: its level and type, and its
    id when another of ``among`` has the same name, level and type."""
    level, kind = catalogue.level(item), catalogue.type(item)
    details = [_("unknown level") if level is None else _("level {level}").format(level=level)]
    details += [kind] if kind else []
    twin = (catalogue.name(item), level, kind)
    if any(
        other != item and (catalogue.name(other), catalogue.level(other), catalogue.type(other)) == twin
        for other in among
    ):
        details.append(_("id {id}").format(id=item))
    return f"{catalogue.name(item)} ({', '.join(details)})"


def choose_item(name: str, catalogue: GameItems, preferred: Collection[ItemId] = ()) -> ItemId | None:
    """The item a typed name means, or None when it means none.

    The name means the items with exactly that name, or else those whose name differs only in case,
    accents and punctuation, as the market's search ignores them. When several items match, those of
    ``preferred`` (the profession's items, or the recipes' ingredients) are kept, if any is; when
    several still match, the player chooses one, by level and type, or none."""
    candidates = catalogue.matching(name)
    candidates = [item for item in candidates if item in preferred] or candidates
    if not candidates:
        print(_("[{name}] is not in the game's catalogue: check the name. Skipped.").format(name=name))
        return None
    if len(candidates) == 1:
        (item,) = candidates
        if catalogue.name(item) != name:
            print(_("[{name}] is in the catalogue as [{found}].").format(name=name, found=catalogue.name(item)))
        return item
    candidates.sort(key=lambda item: (catalogue.level(item) or 0, catalogue.name(item), item))
    print(_("[{name}] is the name of {count} items. Which one?").format(name=name, count=len(candidates)))
    for number, item in enumerate(candidates, start=1):
        print(f"{number}. {describe(catalogue, item, candidates)}")
    none = len(candidates) + 1
    print(f"{none}. " + _("None (skip [{name}])").format(name=name) + "\n")
    choice = get_integer_input("", low=1, high=none)
    return None if choice == none else candidates[choice - 1]


def choose_items(names: Iterable[str], catalogue: GameItems, preferred: Collection[ItemId] = ()) -> list[ItemId]:
    """The items the typed names mean (``choose_item``), in the order typed, each once. A name that
    means none is left out with a message; without a catalogue (never downloaded) every one is."""
    if not len(catalogue):
        print(
            _(
                "The game's catalogue has not been downloaded yet, and names are looked up in it. Open the "
                "program with internet access to download it."
            )
        )
        return []
    chosen: dict[ItemId, None] = {}
    for name in names:
        item = choose_item(name, catalogue, preferred)
        if item is not None:
            chosen[item] = None
    return list(chosen)


def load_profession(config: Config, profession: str) -> Profession:
    """The chosen profession's files on the current server; with ``ALL_PROFESSIONS``, every
    profession's together (as the window loads them)."""
    catalogue = GameItems.load(config.game_language)
    if profession == ALL_PROFESSIONS:
        return AllProfessions([Profession.load(config.current_server, p, catalogue) for p in config.professions])
    return Profession.load(config.current_server, profession, catalogue)


def add_missing_recipes(data: Profession, items: list[ItemId]) -> list[ItemId]:
    """Ask the recipe of each item without one; a typed recipe is saved at once (a later API refresh
    may replace it). With every profession at once, an item no profession crafts or prices cannot be
    given a recipe, since it is not known whose it is: it is left out, with a message. The items kept."""
    kept: list[ItemId] = []
    for item in items:
        if not data.has_recipe(item):
            if isinstance(data, AllProfessions) and data.owner(item) is None:
                print(
                    _(
                        "No profession has the recipe of [{item}]: choose its profession to add the recipe. Skipped."
                    ).format(item=data.label(item))
                    + "\n"
                )
                continue
            print(_("The recipe of [{item}] is missing. Its recipe must be added.").format(item=data.label(item)))
            if not isinstance(data, AllProfessions):
                print(
                    _(
                        "The chosen profession ({profession}) may be wrong for this item. If so, go back and try again."
                    ).format(profession=profession_label(data.name))
                    + "\n"
                )
            data.add_recipe(item, prompt_recipe(data, item))
            print()
        kept.append(item)
    return kept


def prompt_recipe(data: Profession, item: ItemId) -> IdRecipeEntry:
    """Ask the user for a recipe: its ingredients by name, each the one item it means, and their
    quantities. The item's level is the catalogue's."""
    shown = data.label(item)
    ingredients_of_recipes = every_ingredient()
    while True:
        names = get_names_input(
            _('Resources ("[res1] [res2] [res3] ...") of the recipe of [{item}]: ').format(item=shown)
        )
        ingredients = [choose_item(name, data.catalogue, ingredients_of_recipes) for name in names]
        chosen = [ingredient for ingredient in ingredients if ingredient is not None]
        if len(chosen) == len(ingredients) and len(set(chosen)) == len(chosen):
            break
        show_error(
            _("Each resource of the recipe must be an item of the catalogue, only once. Enter the resources again.")
        )

    quantities = get_quantities_input(
        _("Quantities (separated by spaces) of the resources of the recipe of [{item}]: ").format(item=shown),
        len(chosen),
    )

    return {"recipe": dict(zip(chosen, quantities, strict=True))}


def option1(config: Config) -> None:
    """
    (1) Update prices and work out profits.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = load_profession(config, profession)

    # Prompt user for option
    input_option = get_integer_input(
        _("========== Choose items ==========") + f"\n1. {_('By name')}\n2. {_('Level range')}\n3. {_('Back')}\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    levels: tuple[int, int] | None = None
    if input_option == 1:
        # Ask user for item names: each the item the profession crafts, when it is one of several
        names = get_names_input(_('Items ("[item1] [item2] [item3] ...") to work out: '))
        items = choose_items(names, data.catalogue, data.recipes.keys())
        if not items:
            return
    else:  # input_option == 2
        # Ask user for level interval
        levels = start_level, end_level = get_level_interval_input()
        items, unknown_level = data.recipes_in_levels(start_level, end_level)
        every = profession == ALL_PROFESSIONS
        name = profession_label(profession)
        if unknown_level:
            if every:
                print(_("{0} recipe(s) without a known level are left out of the range.").format(unknown_level))
            else:
                print(
                    _("{count} {profession} recipe(s) without a known level are left out of the range.").format(
                        count=unknown_level, profession=name
                    )
                )
        if not items:
            if every:
                print(_("There are no items of level {0}-{1} in any profession.").format(start_level, end_level))
            else:
                print(
                    _("There are no {profession} items of level {first}-{last}.").format(
                        profession=name, first=start_level, last=end_level
                    )
                )
            return  # No items in this level range
        if every:
            text = _("There are {count} items of level {first}-{last} in all professions.")
        else:
            text = _("There are {count} {profession} items of level {first}-{last}.")
        print(text.format(count=len(items), profession=name, first=start_level, last=end_level))
        if not get_bool_input(_("Go on? [Y/N] ")):
            return  # User chose not to procceed

    # Ensure recipes exist
    items = add_missing_recipes(data, items)
    if not items:
        return

    # Keep every selected item listed, even while its price is unknown: it shows what is missing
    for item in items:
        data.items.ensure_record(item)

    # Items, then their ingredients, market by market (app/controllers/updates.py)
    update_profits(
        data,
        items,
        thresholds=config.thresholds,
        blacklists=blacklists(config),
        io=update_io(config),
        levels=levels,
    )

    # Display results: derived values are always computed from current prices, never stored
    display_items(render_items(data.rows(items)))


def option2(config: Config) -> None:
    """
    (2) Ver equipamentos
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = load_profession(config, profession)

    # Ask for sort option. The XP sorts need the player's level in one profession: none with every one
    every = profession == ALL_PROFESSIONS
    sorts = [sort for sort in SORTS if not (every and sort.uses_xp)]
    back = len(sorts) + 1
    choices = "".join(f"{number}. {_(sort.label)}\n" for number, sort in enumerate(sorts, start=1))
    note = _("(The XP sorts need your level in one profession: choose a single profession for them.)") + "\n"
    sort_option = get_integer_input(
        _("========== Sort by ==========") + f"\n{choices}{back}. {_('Back')}\n\n" + (note if every else ""),
        low=1,
        high=back,
    )
    if sort_option == back:
        return  # User chose to go back to main menu
    sort = sorts[sort_option - 1]

    if sort.uses_xp:
        user_level = get_integer_input(
            _("What is your {profession} level? ").format(profession=profession_label(profession)), low=1, high=200
        )
        ranking = data.ranking(sort, user_level=user_level)
    else:
        ranking = data.ranking(sort, levels=get_level_interval_input())

    # Items with an unknown level are listed in their own block: no level sort can place them
    display_items(render_ranking(ranking.ranked, ranking.incomplete, ranking.unknown_level))


def option3(config: Config) -> None:
    """
    (3) Ver recursos
    """
    sort_option = get_integer_input(
        _("========== Sort by ==========") + f"\n1. {_('Alphabetical order')}\n2. {_('Price')}\n3. {_('Back')}\n\n",
        low=1,
        high=3,
    )
    if sort_option == 3:
        return  # User chose to go back to main menu

    catalogue = GameItems.load(config.game_language)
    resources = PriceBook.resources(get_resource_prices_path(config.current_server))
    for item in resources.listing(catalogue.order, by_price=sort_option == 2):  # the window lists them alike
        print(f"[{catalogue.label(item)}]: {format_price(resources.price(item))}")


def option4(config: Config) -> None:
    """
    (4) Reread item sell prices: reread prices the player believes are wrong.

    Unlike the price update (1) it does not reuse fresh prices and sends no notification.
    When OCR fails, the stored price is kept; the prices that could not be read
    are offered for typing once the market is read.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = load_profession(config, profession)

    # Ask for the items to update: each the item the profession crafts, when it is one of several
    names = get_names_input(_('Items ("[item1] [item2] [item3] ...") to update: '))
    items = choose_items(names, data.catalogue, data.recipes.keys())
    if not items:
        return

    # Ensure that the item recipe exists; a typed recipe is saved at once. A later API refresh may replace it.
    items = add_missing_recipes(data, items)
    if not items:
        return

    for item in items:
        data.items.ensure_record(item)

    # Each item in the market that sells it: potions, planks etc. are not sold with the equipment
    update_items(data, items, blacklists=blacklists(config), io=update_io(config))

    display_items(render_items(data.rows(items)))


def option5(config: Config) -> None:
    """
    (5) Reread resource buy prices.
    """
    catalogue = GameItems.load(config.game_language)
    resources = PriceBook.resources(get_resource_prices_path(config.current_server))

    names = sorted(set(get_names_input(_('Resources ("[res1] [res2] [res3] ...") to update: '))))
    items = choose_items(names, catalogue, every_ingredient())  # a resource's name: the ingredient, first
    if not items:
        return

    # Rereading resources names no market when it is the resources one, since the player is already
    # there; runes and soul stones are sold in markets of their own. Its question is about resources
    terminal = update_io(config)
    io = replace(
        terminal,
        go_to_market=lambda category: None if category == "resources" else terminal.go_to_market(category),
        offer_manual_entry=lambda category: get_bool_input(
            _("The prices of some resources were not found. Type them by hand? [Y/N] ")
        ),
    )
    update_resources(resources, items, catalogue=catalogue, blacklists=blacklists(config), io=io)
    # Items that use these resources are revalued whenever they are displayed: nothing derived is stored.
