"""The terminal menu's options: updating prices, the rankings and the resource prices.

Each option is called with the configuration from the menu in ``main.py``:

* ``option1``: Atualizar preços e calcular lucros;
* ``option2``: Ver classificação de itens;
* ``option3``: Ver preços de recursos;
* ``option4``: Reler preços de venda de itens;
* ``option5``: Reler preços de compra de recursos.

The update steps are shared with the window (``app/controllers/updates.py``); the terminal's side of
them is ``app/views/terminal_update.py``.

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
from ..models.profession import Profession
from ..models.professions import profession_label
from ..models.ranking import SORTS, sort_by_number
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
    details = [_("nível desconhecido") if level is None else _("nível {level}").format(level=level)]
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
        print(_("[{name}] não está no catálogo do jogo: confira o nome. Ignorado.").format(name=name))
        return None
    if len(candidates) == 1:
        (item,) = candidates
        if catalogue.name(item) != name:
            print(_("[{name}] está no catálogo como [{found}].").format(name=name, found=catalogue.name(item)))
        return item
    candidates.sort(key=lambda item: (catalogue.level(item) or 0, catalogue.name(item), item))
    print(_("[{name}] é o nome de {count} itens. Qual deles?").format(name=name, count=len(candidates)))
    for number, item in enumerate(candidates, start=1):
        print(f"{number}. {describe(catalogue, item, candidates)}")
    none = len(candidates) + 1
    print(f"{none}. " + _("Nenhum (ignorar [{name}])").format(name=name) + "\n")
    choice = get_integer_input("", low=1, high=none)
    return None if choice == none else candidates[choice - 1]


def choose_items(names: Iterable[str], catalogue: GameItems, preferred: Collection[ItemId] = ()) -> list[ItemId]:
    """The items the typed names mean (``choose_item``), in the order typed, each once. A name that
    means none is left out with a message; without a catalogue (never downloaded) every one is."""
    if not len(catalogue):
        print(
            _(
                "O catálogo do jogo ainda não foi baixado, e os nomes são procurados nele. "
                "Abra o programa com acesso à internet para baixá-lo."
            )
        )
        return []
    chosen: dict[ItemId, None] = {}
    for name in names:
        item = choose_item(name, catalogue, preferred)
        if item is not None:
            chosen[item] = None
    return list(chosen)


def prompt_recipe(data: Profession, item: ItemId) -> IdRecipeEntry:
    """Ask the user for a recipe: its ingredients by name, each the one item it means, and their
    quantities. The item's level is the catalogue's."""
    shown = data.label(item)
    ingredients_of_recipes = every_ingredient()
    while True:
        names = get_names_input(_('Recursos ("[rec1] [rec2] [rec3] ...") da receita de [{item}]: ').format(item=shown))
        ingredients = [choose_item(name, data.catalogue, ingredients_of_recipes) for name in names]
        chosen = [ingredient for ingredient in ingredients if ingredient is not None]
        if len(chosen) == len(ingredients) and len(set(chosen)) == len(chosen):
            break
        show_error(_("Cada recurso da receita deve ser um item do catálogo, uma vez só. Informe os recursos de novo."))

    quantities = get_quantities_input(
        _("Quantidades (separadas por espaço) de recursos da receita de [{item}]: ").format(item=shown), len(chosen)
    )

    return {"recipe": dict(zip(chosen, quantities, strict=True))}


def option1(config: Config) -> None:
    """
    (1) Atualizar preços e calcular lucros.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession, GameItems.load(config.game_language))

    # Prompt user for option
    input_option = get_integer_input(
        _("========== Entrada ==========") + f"\n1. {_('Manual')}\n2. {_('Intervalo de nível')}\n3. {_('Voltar')}\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    levels: tuple[int, int] | None = None
    if input_option == 1:
        # Ask user for item names: each the item the profession crafts, when it is one of several
        names = get_names_input(_('Itens ("[item1] [item2] [item3] ...") para calcular: '))
        items = choose_items(names, data.catalogue, data.recipes.keys())
        if not items:
            return
    else:  # input_option == 2
        # Ask user for level interval
        levels = start_level, end_level = get_level_interval_input()
        items, unknown_level = data.recipes_in_levels(start_level, end_level)
        if unknown_level:
            print(
                _("{count} receita(s) de {profession} sem nível conhecido não entram no intervalo.").format(
                    count=unknown_level, profession=profession_label(profession)
                )
            )
        if not items:
            print(
                _("Não há itens de {profession} de nível {first}-{last}.").format(
                    profession=profession_label(profession), first=start_level, last=end_level
                )
            )
            return  # No items in this level range
        print(
            _("Há {count} itens de {profession} de nível {first}-{last}.").format(
                count=len(items), profession=profession_label(profession), first=start_level, last=end_level
            )
        )
        if not get_bool_input(_("Deseja prosseguir? [S/N] ")):
            return  # User chose not to procceed

    # Ensure recipes exist
    for item in items:
        if not data.has_recipe(item):
            print(
                _("A receita de [{item}] está faltando. É necessário adicionar sua receita.").format(
                    item=data.label(item)
                )
            )
            print(
                _(
                    "Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. "
                    "Neste caso, volte e tente novamente."
                ).format(profession=profession_label(profession))
                + "\n"
            )
            data.add_recipe(item, prompt_recipe(data, item))
            print()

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

    data = Profession.load(config.current_server, profession, GameItems.load(config.game_language))

    # Ask for sort option
    back = len(SORTS) + 1
    choices = "".join(f"{sort.number}. {_(sort.label)}\n" for sort in SORTS)
    sort_option = get_integer_input(
        _("========== Ordenar por ==========") + f"\n{choices}{back}. {_('Voltar')}\n\n",
        low=1,
        high=back,
    )
    if sort_option == back:
        return  # User chose to go back to main menu
    sort = sort_by_number(sort_option)

    if sort.uses_xp:
        user_level = get_integer_input(
            _("Qual é seu nível de {profession}? ").format(profession=profession_label(profession)), low=1, high=200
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
        _("========== Ordenar por ==========") + f"\n1. {_('Ordem alfabética')}\n2. {_('Preço')}\n3. {_('Voltar')}\n\n",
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
    (4) Reler preços de venda de itens: reread prices the player believes are wrong.

    Unlike the price update (1) it does not reuse fresh prices and sends no notification.
    When OCR fails, the stored price is kept; the prices that could not be read
    are offered for typing once the market is read.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession, GameItems.load(config.game_language))

    # Ask for the items to update: each the item the profession crafts, when it is one of several
    names = get_names_input(_('Itens ("[item1] [item2] [item3] ...") a serem atualizados: '))
    items = choose_items(names, data.catalogue, data.recipes.keys())
    if not items:
        return

    # Ensure that the item recipe exists; a typed recipe is saved at once. A later API refresh may replace it.
    for item in items:
        if not data.has_recipe(item):
            print(
                _("A receita de {item} está faltando. É necessário adicionar sua receita.").format(
                    item=data.label(item)
                )
                + "\n"
            )
            data.add_recipe(item, prompt_recipe(data, item))
        print()

    for item in items:
        data.items.ensure_record(item)

    # Each item in the market that sells it: potions, planks etc. are not sold with the equipment
    update_items(data, items, blacklists=blacklists(config), io=update_io(config))

    display_items(render_items(data.rows(items)))


def option5(config: Config) -> None:
    """
    (5) Reler preços de compra de recursos.
    """
    catalogue = GameItems.load(config.game_language)
    resources = PriceBook.resources(get_resource_prices_path(config.current_server))

    names = sorted(set(get_names_input(_('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: '))))
    items = choose_items(names, catalogue, every_ingredient())  # a resource's name: the ingredient, first
    if not items:
        return

    # Rereading resources names no market, since the player is already at the resources market,
    # and its question is about resources, not items
    io = replace(
        update_io(config),
        go_to_market=lambda category: None,
        offer_manual_entry=lambda category: get_bool_input(
            _("O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] ")
        ),
    )
    update_resources(resources, items, catalogue=catalogue, blacklist=config.blacklist.resources, io=io)
    # Items that use these resources are revalued whenever they are displayed: nothing derived is stored.
