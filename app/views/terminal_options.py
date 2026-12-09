"""The terminal menu's options: updating prices, the rankings and the resource prices.

Each option is called with the configuration from the menu in ``main.py``:

* ``option1``: Atualizar preços e calcular lucros;
* ``option2``: Ver classificação de itens;
* ``option3``: Ver preços de recursos;
* ``option4``: Reler preços de venda de itens;
* ``option5``: Reler preços de compra de recursos.

The update steps are shared with the window (``app/controllers/updates.py``); the terminal's side of
them is ``app/views/terminal_update.py``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..controllers.updates import blacklists, update_items, update_profits, update_resources
from ..models.catalogue import names_by_market
from ..models.config import Config
from ..models.dofus_types import RecipeEntry
from ..models.names import normalize_name
from ..models.path_utils import get_resources_path
from ..models.price_book import PriceBook
from ..models.profession import Profession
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
)


def prompt_recipe(item_name: str) -> RecipeEntry:
    """Ask the user for a recipe. The level is not asked: it stays unknown, and only the level filters and sorts leave the item out."""
    recipe_resources: list[str] = get_names_input(f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{item_name}]: ')

    quantities = get_quantities_input(
        f"Quantidades (separadas por espaço) de recursos da receita de [{item_name}]: ", len(recipe_resources)
    )

    return {
        "recipe": dict(zip(recipe_resources, quantities, strict=True)),
    }


def catalogue_spelling(names: Iterable[str]) -> list[str]:
    """Typed names as the catalogue writes them: recipes look prices up by the exact name, while the
    market search and the title check ignore case and accents. Unknown or ambiguous names are left
    out with a message. Without a catalogue (never downloaded) the names are kept as typed.
    The order is kept and repeats are dropped."""
    catalogue = set().union(*names_by_market().values())
    if not catalogue:
        return list(dict.fromkeys(names))
    by_key: dict[str, set[str]] = {}
    for known in catalogue:
        by_key.setdefault(normalize_name(known), set()).add(known)

    spelled: dict[str, None] = {}
    for name in names:
        matches = [name] if name in catalogue else sorted(by_key.get(normalize_name(name), ()))
        if len(matches) == 1:
            if matches[0] != name:
                print(f"[{name}] está no catálogo como [{matches[0]}].")
            spelled[matches[0]] = None
        elif matches:
            options = ", ".join(f"[{m}]" for m in matches)
            print(f"[{name}] pode ser {options}: escreva o nome exato. Ignorado.")
        else:
            print(f"[{name}] não está no catálogo do jogo: confira o nome. Ignorado.")
    return list(spelled)


def option1(config: Config) -> None:
    """
    (1) Atualizar preços e calcular lucros.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession)

    # Prompt user for option
    input_option = get_integer_input(
        "========== Entrada ==========\n1. Manual\n2. Intervalo de nível\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    levels: tuple[int, int] | None = None
    if input_option == 1:
        # Ask user for item names
        item_names: list[str] = get_names_input('Itens ("[item1] [item2] [item3] ...") para calcular: ')
    else:  # input_option == 2
        # Ask user for level interval
        levels = start_level, end_level = get_level_interval_input()
        item_names, unknown_level = data.recipes_in_levels(start_level, end_level)
        if unknown_level:
            print(f"{unknown_level} receita(s) de {profession} sem nível conhecido não entram no intervalo.")
        if not item_names:
            print(f"Não há itens de {profession} de nível {start_level}-{end_level}.")
            return  # No items in this level range
        print(f"Há {len(item_names)} itens de {profession} de nível {start_level}-{end_level}.")
        if not get_bool_input("Deseja prosseguir? [S/N] "):
            return  # User chose not to procceed

    # Ensure recipes exist
    for item_name in item_names:
        if not data.has_recipe(item_name):
            print(f"A receita de [{item_name}] está faltando. É necessário adicionar sua receita.")
            print(
                f"Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. Neste caso, volte e tente novamente.\n"
            )
            data.add_recipe(item_name, prompt_recipe(item_name))
            print()

    # Keep every selected item listed, even while its price is unknown: it shows what is missing
    for item_name in item_names:
        data.items.ensure_record(item_name)

    # Items, then their ingredients, market by market (app/controllers/updates.py)
    update_profits(
        data,
        item_names,
        thresholds=config.thresholds,
        blacklists=blacklists(config),
        io=update_io(config),
        levels=levels,
    )

    # Display results: derived values are always computed from current prices, never stored
    display_items(render_items(data.rows(item_names)))


def option2(config: Config) -> None:
    """
    (2) Ver equipamentos
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession)

    # Ask for sort option
    back = len(SORTS) + 1
    choices = "".join(f"{sort.number}. {sort.label}\n" for sort in SORTS)
    sort_option = get_integer_input(
        f"========== Ordenar por ==========\n{choices}{back}. Voltar\n\n",
        low=1,
        high=back,
    )
    if sort_option == back:
        return  # User chose to go back to main menu
    sort = sort_by_number(sort_option)

    if sort.uses_xp:
        user_level = get_integer_input(f"Qual é seu nível de {profession}? ", low=1, high=200)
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
        "========== Ordenar por ==========\n1. Ordem alfabética\n2. Preço\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if sort_option == 3:
        return  # User chose to go back to main menu

    resources = PriceBook.resources(get_resources_path(config.current_server))
    for name in resources.listing(by_price=sort_option == 2):  # the window lists them alike
        print(f"[{name}]: {format_price(resources.price(name))}")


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

    data = Profession.load(config.current_server, profession)

    # Ask for the items to update
    item_names = catalogue_spelling(get_names_input('Itens ("[item1] [item2] [item3] ...") a serem atualizados: '))
    if not item_names:
        return

    # Ensure that the item recipe exists; a typed recipe is saved at once. A later API refresh may replace it.
    for item_name in item_names:
        if not data.has_recipe(item_name):
            print(f"A receita de {item_name} está faltando. É necessário adicionar sua receita.\n")
            data.add_recipe(item_name, prompt_recipe(item_name))
        print()

    for name in item_names:
        data.items.ensure_record(name)

    # One market at a time: potions, planks etc. are not sold with the equipment (app/controllers/updates.py)
    update_items(data, item_names, blacklists=blacklists(config), io=update_io(config))

    display_items(render_items(data.rows(item_names)))


def option5(config: Config) -> None:
    """
    (5) Reler preços de compra de recursos.
    """
    resources = PriceBook.resources(get_resources_path(config.current_server))

    resources_to_update: set[str] = set(get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: '))
    resources_to_update = set(catalogue_spelling(sorted(resources_to_update)))
    if not resources_to_update:
        return

    # Rereading resources names no market, since the player is already at the resources market,
    # and its question is about resources, not items
    io = replace(
        update_io(config),
        go_to_market=lambda category: None,
        offer_manual_entry=lambda category: get_bool_input(
            "O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
        ),
    )
    update_resources(resources, resources_to_update, blacklist=config.resources_blacklist, io=io)
    # Items that use these resources are revalued whenever they are displayed: nothing derived is stored.
