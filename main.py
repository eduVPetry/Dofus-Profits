from __future__ import annotations

from datetime import datetime
from sys import exit
from typing import Callable, cast

from pyperclip import copy

from app.auto import fetch_consumable_price, fetch_equipment_price, fetch_resource_price
from app.config import Config, Thresholds, load_config, save_config
from app.dofus_types import ItemEntry, Recipe, RecipeEntry, ResourceEntry
from app.io_utils import load_csv_data, load_data, load_items, load_recipes, load_resources, save_data
from app.logic import (
    ensure_fresh,
    get_multiple_items_info_str,
    update_all_items_given_resources,
    update_item,
)
from app.mailer import SMTPConfig, send_email_in_background
from app.path_utils import (
    get_game_data_consumables_path,
    get_game_data_equipment_path,
    get_game_data_resources_path,
    get_profession_path,
    get_recipes_path,
    get_resources_path,
)
from app.scraping import scrape
from app.ui import (
    display_items,
    get_bool_input,
    get_integer_input,
    get_level_interval_input,
    get_names_input,
    get_profession_input,
    get_ready_input,
)


def option1(config: Config) -> None:
    """
    (1) Calculate profits.
    """
    thresholds = cast(Thresholds, config.thresholds)

    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    # Load data
    profession_path = get_profession_path(config.current_server, profession)
    recipes_path = get_recipes_path(profession)
    resources_path = get_resources_path(config.current_server)

    items: dict[str, ItemEntry] = load_items(profession_path)
    recipes: dict[str, RecipeEntry] = load_recipes(recipes_path)
    resources: dict[str, ResourceEntry] = load_resources(resources_path)

    # Prompt user for option
    input_option = get_integer_input(
        "========== Entrada ==========\n1. Manual\n2. Intervalo de nível\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    if input_option == 1:
        # Ask user for item names
        item_names: list[str] = get_names_input('Itens ("[item1] [item2] [item3] ...") para calcular: ')
    else:  # input_option == 2
        # Ask user for level interval
        start_level, end_level = get_level_interval_input()
        item_names = [item_name for item_name in recipes if start_level <= recipes[item_name]["level"] <= end_level]
        if not item_names:
            print(f"Não há itens de {profession} de nível {start_level}-{end_level}.")
            return  # No items in this level range
        print(f"Há {len(item_names)} itens de {profession} de nível {start_level}-{end_level}.")
        if not get_bool_input("Deseja prosseguir? [S/N] "):
            return  # User chose not to procceed

    # Ensure recipes exist
    for item_name in item_names:
        if item_name not in recipes:
            print(f"A receita de [{item_name}] está faltando. É necessário adicionar sua receita.")
            print(
                f"Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. Neste caso, volte e tente novamente.\n"
            )

            # Get the recipe from the user
            recipe_resources: list[str] = get_names_input(
                f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{item_name}]: '
            )

            # Get the quantity of each resource
            while True:
                quantities = (
                    input(f"Quantidades (separadas por espaço) de recursos da receita de [{item_name}]: ")
                    .strip()
                    .split(" ")
                )
                if len(quantities) == len(recipe_resources):
                    break
                print("O número de quantidades não corresponde ao número de recursos. Tente novamente.")
            # Get the level of the item
            level = get_integer_input(f"Nível de [{item_name}]: ", low=1, high=200)
            # Update the recipe
            recipes[item_name] = {
                "level": level,
                "recipe": {resource: int(qty) for resource, qty in zip(recipe_resources, quantities, strict=False)},
            }
            print()

    # Build items data structure
    for item_name in item_names:
        if item_name not in items:
            items[item_name] = {}

    # Load game data
    all_equipment_names = load_csv_data(get_game_data_equipment_path())
    all_consumable_names = load_csv_data(get_game_data_consumables_path())
    all_resource_names = load_csv_data(get_game_data_resources_path())

    # Items to be extracted by category
    items_to_extract: dict[str, set[str]] = {
        "equipamentos": set(item_names) & set(all_equipment_names),
        "recursos": set(item_names) & set(all_resource_names),
        "consumíveis": set(item_names) & set(all_consumable_names),
    }

    # Blacklisted items by category
    blacklisted_items: dict[str, set[str]] = {
        "equipamentos": set(config.equipment_blacklist),
        "recursos": set(config.resources_blacklist),
        "consumíveis": set(config.consumables_blacklist),
    }

    # Price fetching function by category
    fetch_funcs: dict[str, Callable[[str, str], int]] = {
        "equipamentos": fetch_equipment_price,
        "recursos": fetch_resource_price,
        "consumíveis": fetch_consumable_price,
    }

    # Extract item prices
    print("Iniciando a extração de preços de itens craftáveis.", end="\n\n")
    for category in items_to_extract.keys():
        to_extract: set[str] = items_to_extract.get(category, set())
        if not to_extract:
            continue

        print(f"Vá para o mercado de {category} de {config.current_city}.")
        get_ready_input(f"Pronto para iniciar a extração de preços dos {category}? [Entre com s/S] ")

        blacklisted: set[str] = to_extract & blacklisted_items.get(category, set())
        not_blacklisted: set[str] = to_extract - blacklisted

        # Ask user to manually input prices of blacklisted items
        if blacklisted:
            print(f"Alguns {category} estão na blacklist e precisam ser atualizados manualmente.")

        for count, item_name in enumerate(blacklisted, start=1):
            print(
                f"[{count}/{len(blacklisted)}] Preço de venda de [{item_name}]: ",
                end="",
                flush=True,
            )

            time_str = items.get(item_name, {}).get("time_updated", "")
            last_update = datetime.fromisoformat(time_str) if time_str else None

            if ensure_fresh(last_update, thresholds.item_update_hours):
                price = items[item_name]["sell_price"]
                print(f"{price:,}".replace(",", "."))
            else:
                copy(item_name)
                price = get_integer_input(end="")
                items[item_name]["sell_price"] = price
                items[item_name]["time_updated"] = datetime.now().isoformat()

        if blacklisted:
            print()

        # Automatically extract items that are not blacklisted
        fetch_price: Callable[[str, str], int] = fetch_funcs[category]
        price_not_found_items: list[str] = []

        for count, item_name in enumerate(not_blacklisted, start=1):
            print(
                f"[{count}/{len(not_blacklisted)}] Preço de venda de [{item_name}]: ",
                end="",
                flush=True,
            )

            time_str = items.get(item_name, {}).get("time_updated", "")
            last_update = datetime.fromisoformat(time_str) if time_str else None

            if ensure_fresh(last_update, thresholds.item_update_hours):
                price = items[item_name]["sell_price"]
                print(f"{price:,}".replace(",", "."))
            else:
                copy(item_name)
                price = fetch_price(item_name, config.current_city)
                if price == -1:
                    price = 0
                    price_not_found_items.append(item_name)
                print(f"{price:,}".replace(",", "."))
                items[item_name]["sell_price"] = price
                items[item_name]["time_updated"] = datetime.now().isoformat()

        if not_blacklisted:
            print()

        # Send mail notifying success of item extraction
        mail_text = f"Os preços dos {category} craftáveis de {profession} foram extraídos com sucesso."
        if input_option == 2:
            mail_text = f"Os preços dos {category} craftáveis de {profession} dos níveis {start_level}-{end_level} foram extraídos com sucesso."

        if len(not_blacklisted) > 20:
            send_email_in_background(
                config=SMTPConfig(),
                to=["destinatario@example.com"],
                subject=f"[Dofus Profits] Preços de {category} craftáveis de {profession} extraídos com sucesso",
                text=mail_text,
            )

        # Ask user to manually input the prices of missing items
        if price_not_found_items and get_bool_input(
            f"Os preços de alguns {category} não foram encontrados. Deseja atualizá-los manualmente? [S/N] "
        ):
            for count, item_name in enumerate(price_not_found_items, start=1):
                print(
                    f"[{count}/{len(price_not_found_items)}] Preço de compra de [{item_name}]: ",
                    end="",
                    flush=True,
                )
                copy(item_name)
                items[item_name] = {
                    "sell_price": get_integer_input(end=""),
                    "time_updated": datetime.now().isoformat(),
                }
            print()

    # Resources to be extracted by category
    target_resources = set(resource for item_name in item_names for resource in recipes[item_name]["recipe"])

    resources_to_extract: dict[str, set[str]] = {
        "equipamentos": target_resources & set(all_equipment_names),
        "recursos": target_resources & set(all_resource_names),
        "consumíveis": target_resources & set(all_consumable_names),
    }

    # Update resource prices
    print("Iniciando a extração de preços de recursos para o craft.", end="\n\n")
    for category in resources_to_extract.keys():
        to_extract = resources_to_extract.get(category, set())
        if not to_extract:
            continue

        print(f"Vá para o mercado de {category} de {config.current_city}.")
        get_ready_input(f"Pronto para iniciar a extração de preços dos {category}? [Entre com s/S] ")

        blacklisted = to_extract & blacklisted_items.get(category, set())
        not_blacklisted = to_extract - blacklisted

        # Ask user to manually input prices of blacklisted resources
        if blacklisted:
            print(f"Alguns {category} estão na blacklist e precisam ser atualizados manualmente.")

        for count, resource_name in enumerate(blacklisted, start=1):
            print(
                f"[{count}/{len(blacklisted)}] Preço de compra de [{resource_name}]: ",
                end="",
                flush=True,
            )

            time_str = resources.get(resource_name, {}).get("time_updated", "")
            last_update = datetime.fromisoformat(time_str) if time_str else None

            if ensure_fresh(last_update, thresholds.resource_update_hours):
                price = resources[resource_name]["price"]
                print(f"{price:,}".replace(",", "."))
            else:
                copy(resource_name)
                price = get_integer_input(end="")
                resources[resource_name] = {
                    "price": price,
                    "time_updated": datetime.now().isoformat(),
                }

        if blacklisted:
            print()

        # Automatically extract resources that are not blacklisted
        fetch_price = fetch_funcs[category]
        price_not_found_resources: list[str] = []

        for count, resource_name in enumerate(not_blacklisted, start=1):
            print(
                f"[{count}/{len(not_blacklisted)}] Preço de compra de [{resource_name}]: ",
                end="",
                flush=True,
            )

            time_str = resources.get(resource_name, {}).get("time_updated", "")
            last_update = datetime.fromisoformat(time_str) if time_str else None

            if ensure_fresh(last_update, thresholds.resource_update_hours):
                price = resources[resource_name]["price"]
            else:
                copy(resource_name)
                price = fetch_price(resource_name, config.current_city)
                if price == -1:
                    price = 0
                    price_not_found_resources.append(resource_name)
                resources[resource_name] = {
                    "price": price,
                    "time_updated": datetime.now().isoformat(),
                }
            print(f"{price:,}".replace(",", "."))

        if not_blacklisted:
            print()

        # Send mail notifying sucess of resource extraction
        mail_text = f"Os preços dos {category} de {profession} foram extraídos com sucesso."
        if input_option == 2:
            mail_text = f"Os preços dos {category} de {profession} dos níveis {start_level}-{end_level} foram extraídos com sucesso."

        if len(not_blacklisted) > 20:
            send_email_in_background(
                config=SMTPConfig(),
                to=["destinatario@example.com"],
                subject=f"[Dofus Profits] Preços de {category} de {profession} extraídos com sucesso",
                text=mail_text,
            )

        if price_not_found_resources and get_bool_input(
            f"Os preços de alguns {category} não foram encontrados. Deseja atualizá-los manualmente? [S/N] "
        ):
            for count, resource_name in enumerate(price_not_found_resources, start=1):
                print(
                    f"[{count}/{len(price_not_found_resources)}] Preço de compra de [{resource_name}]: ",
                    end="",
                    flush=True,
                )
                copy(resource_name)
                resources[resource_name] = {
                    "price": get_integer_input(end=""),
                    "time_updated": datetime.now().isoformat(),
                }
            print()

    # Update item prices
    for item_name in item_names:
        update_item(resources, recipes, items, item_name)

    # Update all items that depend on updated resources
    update_all_items_given_resources(
        resources,
        target_resources,
        config.current_server,
        config.professions,
        load_data,
        save_data,
    )

    # Save all changes
    save_data(items, profession_path)
    save_data(recipes, recipes_path)
    save_data(resources, resources_path)

    # Display results
    info_str = get_multiple_items_info_str(items, recipes, item_names)
    display_items(info_str)


def option2(config: Config) -> None:
    """
    (2) Ver equipamentos
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    # Load data
    profession_path = get_profession_path(config.current_server, profession)
    recipes_path = get_recipes_path(profession)

    equipment: dict[str, ItemEntry] = load_items(profession_path)
    recipes: dict[str, RecipeEntry] = load_recipes(recipes_path)

    # Ensure that levels and recipes are available
    for equipment_name in equipment:
        recipe = recipes.get(equipment_name)
        if recipe is None or "level" not in recipe:
            level = get_integer_input(f"Nível de [{equipment_name}]: ", low=1, high=200)
            recipes[equipment_name] = {
                "level": level,
                "recipe": recipe.get("recipe", {}) if recipe is not None else {},
            }

    # Ask for sort option
    sort_option = get_integer_input(
        "========== Ordenar por ==========\n"
        "1. Lucro\n"
        "2. Nível\n"
        "3. Retorno sobre investimento (ROI)\n"
        "4. Custo de Craft\n"
        "5. min(Preço de Venda, Custo de Craft)\n"
        "6. Custo de Craft/XP\n"
        "7. Lucro*XP\n"
        "8. Voltar\n\n",
        low=1,
        high=8,
    )
    if sort_option == 8:
        return  # User chose to go back to main menu

    # XP-based sorts
    if sort_option == 6 or sort_option == 7:
        user_level = get_integer_input(f"Qual é seu nível de {profession}? ", low=1, high=200)

        # Filter equipment to only those within user's level window
        min_level = max(0, user_level - 24)
        filtered_equipment: dict[str, ItemEntry] = {}
        for equipment_name, data in equipment.items():
            eq_level = recipes[equipment_name]["level"]
            if min_level <= eq_level <= user_level:
                filtered_equipment[equipment_name] = data
        equipment = filtered_equipment

        # XP tables (index by ~50, ~100, ~150) -> each has 25 entries
        xp: list[list[float]] = [
            [  # ~lvl 50
                1.0,
                0.89,
                0.79,
                0.704,
                0.63,
                0.566,
                0.512,
                0.464,
                0.423,
                0.386,
                0.354,
                0.325,
                0.299,
                0.276,
                0.255,
                0.235,
                0.218,
                0.202,
                0.188,
                0.174,
                0.162,
                0.15,
                0.14,
                0.13,
                0.12,
            ],
            [  # ~lvl 100
                1.0,
                0.901,
                0.809,
                0.73,
                0.661,
                0.607,
                0.552,
                0.51,
                0.469,
                0.434,
                0.404,
                0.377,
                0.353,
                0.331,
                0.311,
                0.293,
                0.277,
                0.261,
                0.248,
                0.235,
                0.223,
                0.212,
                0.202,
                0.193,
                0.185,
            ],
            [  # ~lvl 150
                1.0,
                0.903,
                0.819,
                0.734,
                0.666,
                0.612,
                0.558,
                0.515,
                0.476,
                0.443,
                0.412,
                0.386,
                0.362,
                0.34,
                0.32,
                0.302,
                0.286,
                0.271,
                0.258,
                0.245,
                0.233,
                0.222,
                0.213,
                0.203,
                0.195,
            ],
        ]

        # choose nearest XP curve
        diffs: list[int] = [
            abs(user_level - 50),
            abs(user_level - 100),
            abs(user_level - 150),
        ]
        xp_idx = diffs.index(min(diffs))

        def xp_key(eq_name: str) -> float:
            eq_level = recipes[eq_name]["level"]
            # avoid negative index: we filtered by level above, so this should be safe
            xp_factor = xp[xp_idx][user_level - eq_level] * (user_level * 20)
            if sort_option == 6:
                # cost per XP -> ascending
                return equipment[eq_name]["craft_cost"] / xp_factor
            # cost per XP -> descending
            return equipment[eq_name]["profit"] * xp_factor

        # 6 = descending, 7 = ascending
        reverse = sort_option == 6
        sorted_equipment_names = sorted(equipment, key=xp_key, reverse=reverse)

        # Generate and show information
        info_str = get_multiple_items_info_str(equipment, recipes, sorted_equipment_names)
        display_items(info_str)
        return

    # Normal sorts
    # Filter equipment by level interval
    start_level, end_level = get_level_interval_input()
    filtered_equipment = {}
    for equipment_name, data in equipment.items():
        eq_level = recipes[equipment_name]["level"]
        if start_level <= eq_level <= end_level:
            filtered_equipment[equipment_name] = data
    equipment = filtered_equipment

    # Sort equipment
    def build_sort_key(option: int) -> tuple[Callable[[str], float | int], bool]:
        # returns (key_func, reverse)
        return [
            # 1. profit -> ascending
            (lambda eq_name: equipment[eq_name]["profit"], False),
            # 2. level -> ascending
            (lambda eq_name: recipes[eq_name]["level"], False),
            # 3. roi -> ascending
            (lambda eq_name: float(equipment[eq_name].get("roi", 0.0)), False),
            # 4. craft_cost -> descending
            (lambda eq_name: equipment[eq_name]["craft_cost"], True),
            # 5. min(sell_price, craft_cost) -> descending
            (
                lambda eq_name: min(
                    equipment[eq_name]["sell_price"],
                    equipment[eq_name]["craft_cost"],
                ),
                True,
            ),
        ][option - 1]

    key_func, reverse = build_sort_key(sort_option)
    sorted_equipment_names = sorted(equipment, key=key_func, reverse=reverse)

    # Generate and show information
    info_str = get_multiple_items_info_str(equipment, recipes, sorted_equipment_names)
    display_items(info_str)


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

    resources_path = get_resources_path(config.current_server)
    resources: dict[str, ResourceEntry] = load_resources(resources_path)

    # Sort by name or price
    resource_items: list[tuple[str, ResourceEntry]] = list(resources.items())
    if sort_option == 1:
        resource_items.sort(key=lambda pair: pair[0])
    else:  # sort_option == 2
        resource_items.sort(key=lambda pair: pair[1]["price"])

    # Show sorted resources
    for resource_name, entry in resource_items:
        price = entry["price"]
        formatted_price = f"{price:,}".replace(",", ".")
        print(f"[{resource_name}]: {formatted_price}")


def option4(config: Config) -> None:
    """
    (4) Atualizar equipamentos
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    profession_path = get_profession_path(config.current_server, profession)
    recipes_path = get_recipes_path(profession)
    resource_path = get_resources_path(config.current_server)

    # Load data
    equipment: dict[str, ItemEntry] = load_items(profession_path)
    recipes: dict[str, RecipeEntry] = load_recipes(recipes_path)
    resources: dict[str, ResourceEntry] = load_resources(resource_path)

    # Ask for equipment to update
    equipment_names: list[str] = get_names_input(
        'Equipamentos ("[equip1] [equip2] [equip3] ...") a serem atualizados: '
    )

    # Ensure that equipment recipe exists
    for equipment_name in equipment_names:
        if equipment_name not in recipes:
            print(f"A receita de {equipment_name} está faltando. É necessário adicionar sua receita.\n")
            # Get the recipe from the user
            recipe_resources: list[str] = get_names_input(
                f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{equipment_name}]: '
            )

            # Get the quantity of each resource
            while True:
                quantities = (
                    input(f"Quantidades (separadas por espaço) de recursos da receita de [{equipment_name}]: ")
                    .strip()
                    .split(" ")
                )
                if len(quantities) == len(recipe_resources):
                    break
                print("O número de quantidades não corresponde ao número de recursos. Tente novamente.")

            # Get the level of the equipment
            level = get_integer_input(f"Nível de [{equipment_name}]: ", low=1, high=200)

            # Update the recipe
            recipe: Recipe = {resource: int(qty) for resource, qty in zip(recipe_resources, quantities, strict=False)}

            recipes[equipment_name] = {
                "level": level,
                "recipe": recipe,
            }
        print()

    # Update equipment prices
    print(f"Vá para o mercado de equipamentos de {config.current_city}.")
    get_ready_input("Pronto para iniciar a extração de preços dos equipamentos? [Entre com s/S] ")

    equipment_to_extract: set[str] = set(equipment_names)
    equipment_blacklisted: set[str] = equipment_to_extract & set(config.equipment_blacklist)
    equipment_not_blacklisted: set[str] = equipment_to_extract - equipment_blacklisted

    # Ask user to manually input prices of blacklisted equipment
    if equipment_blacklisted:
        print("Alguns equipamentos estão na blacklist e precisam ser atualizados manualmente.")

    for count, equipment_name in enumerate(equipment_blacklisted, start=1):
        print(
            f"[{count}/{len(equipment_blacklisted)}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        copy(equipment_name)
        price = get_integer_input(end="")
        equipment[equipment_name]["sell_price"] = price
        equipment[equipment_name]["time_updated"] = datetime.now().isoformat()

        # Update equipment profit
        update_item(resources, recipes, equipment, equipment_name)
    if equipment_blacklisted:
        print()

    # Automatically extract equipment that are not blacklisted
    for count, equipment_name in enumerate(equipment_not_blacklisted, start=1):
        print(
            f"[{count}/{len(equipment_not_blacklisted)}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        copy(equipment_name)
        price = fetch_equipment_price(equipment_name, config.current_city)
        if price == -1:
            price = 0
        print(f"{price:,}".replace(",", "."))
        equipment[equipment_name]["sell_price"] = price
        equipment[equipment_name]["time_updated"] = datetime.now().isoformat()

        # Update equipment profit
        update_item(resources, recipes, equipment, equipment_name)
    if equipment_not_blacklisted:
        print()

    save_data(equipment, profession_path)

    info_str = get_multiple_items_info_str(equipment, recipes, equipment_names)
    display_items(info_str)


def option5(config: Config) -> None:
    """
    (5) Atualizar recursos
    """
    resources_path = get_resources_path(config.current_server)
    resources: dict[str, ResourceEntry] = load_resources(resources_path)

    resources_to_update: set[str] = set(get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: '))
    resources_blacklisted: set[str] = resources_to_update & set(config.resources_blacklist)
    resources_not_blacklisted: set[str] = resources_to_update - resources_blacklisted

    # Ask user to manually input prices of blacklisted resources
    if resources_blacklisted:
        print("Alguns recursos estão na blacklist e precisam ser atualizados manualmente.")

    for count, resource in enumerate(resources_blacklisted, start=1):
        print(f"[{count}/{len(resources_blacklisted)}] Preço de compra de [{resource}]: ", end="", flush=True)
        copy(resource)
        resources[resource] = {
            "price": get_integer_input(end=""),
            "time_updated": datetime.now().isoformat(),
        }
    if resources_blacklisted:
        print()

    # Automatically extract resources that are not blacklisted
    price_not_found_resources: list[str] = []

    for count, resource in enumerate(resources_not_blacklisted, start=1):
        print(f"[{count}/{len(resources_not_blacklisted)}] Preço de compra de [{resource}]: ", end="", flush=True)
        copy(resource)
        price = fetch_resource_price(resource, config.current_city)
        if price == -1:
            price = 0
            price_not_found_resources.append(resource)
        resources[resource] = {
            "price": price,
            "time_updated": datetime.now().isoformat(),
        }
        print(f"{price:,}".replace(",", "."))
    if resources_not_blacklisted:
        print()

    if price_not_found_resources and get_bool_input(
        "O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
    ):
        for count, resource in enumerate(price_not_found_resources, start=1):
            print(
                f"[{count}/{len(price_not_found_resources)}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            copy(resource)
            resources[resource] = {
                "price": get_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    update_all_items_given_resources(
        resources,
        resources_to_update,
        config.current_server,
        config.professions,
        load_data,
        save_data,
    )
    save_data(resources, resources_path)


def quit(config: Config) -> None:
    print("Encerrando...")
    exit(0)


def choose_server(config: Config) -> None:
    print("========== Servidor ==========")
    for i, server in enumerate(config.servers, start=1):
        print(f"{i}. {server.capitalize()}")
    print(f"{len(config.servers) + 1}. Encerrar\n")
    server_option = get_integer_input("", low=1, high=len(config.servers) + 1)
    if server_option == len(config.servers) + 1:
        quit(config)
    config.current_server = config.servers[server_option - 1]


def choose_city(config: Config) -> None:
    print("========== Cidade ==========")
    for i, city in enumerate(config.cities, start=1):
        print(f"{i}. {city}")
    print(f"{len(config.cities) + 1}. Voltar\n")
    city_option = get_integer_input("", low=1, high=len(config.cities) + 1)
    if city_option <= len(config.cities):
        config.current_city = config.cities[city_option - 1]


def menu(config: Config) -> int:
    print(f"\n<Servidor: {config.current_server.capitalize()} | Cidade: {config.current_city}>")
    print(
        "========== Menu ==========\n"
        "1. Calcular lucros\n"
        "2. Ver preços de itens\n"
        "3. Ver preços de recursos\n"
        "4. Atualizar preços de itens\n"
        "5. Atualizar preços de recursos\n"
        "6. Escolher cidade\n"
        "7. Escolher servidor\n"
        "8. Encerrar\n"
    )
    return get_integer_input("", low=1, high=8)


# Type alias
MenuFunc = Callable[[Config], None]


def main() -> None:
    print("======================== Dofus Profits ========================\n")
    config: Config = load_config()

    # Perform scraping if threshold is reached
    thresholds = cast(Thresholds, config.thresholds)
    if not ensure_fresh(config.last_scraped, thresholds.scraping_update_hours):
        scrape()
        config.last_scraped = datetime.now()
        save_config(config)

    choose_server(config)

    options: list[MenuFunc] = [
        option1,
        option2,
        option3,
        option4,
        option5,
        choose_city,
        choose_server,
        quit,
    ]

    while True:
        choice: int = menu(config)
        handler: MenuFunc = options[choice - 1]
        handler(config)


if __name__ == "__main__":
    main()
