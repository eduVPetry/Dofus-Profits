from __future__ import annotations

from datetime import datetime
from sys import exit
from typing import Callable, cast

from pyperclip import copy

from app.auto import fetch_equipment_price, fetch_resource_price
from app.config import Config, Thresholds, load_config, save_config
from app.dofus_types import EquipmentEntry, Recipe, RecipeEntry, ResourceEntry
from app.io_utils import load_json_data, load_json_equipments, load_json_recipes, load_json_resources, save_json_data
from app.logic import (
    ensure_fresh,
    get_multiple_equipments_info_str,
    update_all_equipments_given_resources,
    update_equipment,
)
from app.mailer import SMTPConfig, send_email_in_background
from app.path_utils import (
    get_profession_path,
    get_recipes_path,
    get_resources_path,
)
from app.scraping import scrape
from app.ui import (
    display_equipments,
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

    equipments: dict[str, EquipmentEntry] = load_json_equipments(profession_path)
    recipes: dict[str, RecipeEntry] = load_json_recipes(recipes_path)
    resources: dict[str, ResourceEntry] = load_json_resources(resources_path)

    # Prompt user for option
    input_option = get_integer_input(
        "========== Entrada ==========\n1. Manual\n2. Intervalo de level\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    if input_option == 1:
        # Ask user for equipments
        equipment_names: list[str] = get_names_input('Equipamentos ("[equip1] [equip2] [equip3] ...") para calcular: ')
    else:  # input_option == 2
        # Ask user for level interval
        start_level, end_level = get_level_interval_input()
        equipment_names = [
            equipment_name for equipment_name in recipes if start_level <= recipes[equipment_name]["level"] <= end_level
        ]
        if not equipment_names:
            print(f"Não há equipamentos de {profession} de level {start_level}-{end_level}.")
            return  # No equipments in this level range
        print(f"Há {len(equipment_names)} equipamentos de {profession} de level {start_level}-{end_level}.")
        if not get_bool_input("Deseja prosseguir? [S/N] "):
            return  # User chose not to procceed

    # Ensure recipes exist
    for equipment_name in equipment_names:
        if equipment_name not in recipes:
            print(f"A receita de {equipment_name} está faltando. É necessário adicionar sua receita.")
            print(
                f"Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. Neste caso, volte e tente novamente.\n"
            )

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
            level = get_integer_input(f"Level de [{equipment_name}]: ", low=1, high=200)
            # Update the recipe
            recipes[equipment_name] = {
                "level": level,
                "recipe": {resource: int(qty) for resource, qty in zip(recipe_resources, quantities, strict=False)},
            }
            print()

    # Build equipments data structure
    for equipment_name in equipment_names:
        if equipment_name not in equipments:
            equipments[equipment_name] = {}

    # Update equipment prices
    print(f"Vá para o mercado de equipamentos de {config.current_city}.")
    get_ready_input("Pronto para iniciar a extração de preços dos equipamentos? [Entre com s/S] ")

    equipments_to_update: set[str] = set(equipment_names)
    equipments_blacklisted: set[str] = equipments_to_update & set(config.equipment_blacklist)
    equipments_not_blacklisted: set[str] = equipments_to_update - equipments_blacklisted

    # Ask user to manually input prices of blacklisted equipments
    if equipments_blacklisted:
        print("Alguns equipamentos estão na blacklist e talvez precisem ser atualizados manualmente.")

    counter = 1
    total = len(equipments_blacklisted)
    for equipment_name in equipments_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1

        time_str = equipments.get(equipment_name, {}).get("time_updated", "")
        last_update = datetime.fromisoformat(time_str) if time_str else None

        if ensure_fresh(last_update, thresholds.equipment_update_hours):
            price = equipments[equipment_name]["sell_price"]
            print(f"{price:,}".replace(",", "."))
        else:
            copy(equipment_name)
            price = get_integer_input(end="")
            equipments[equipment_name]["sell_price"] = price
            equipments[equipment_name]["time_updated"] = datetime.now().isoformat()

    if equipments_blacklisted:
        print()

    # Automatically extract equipments that are not blacklisted
    price_not_found_equipments: list[str] = []
    counter = 1
    total = len(equipments_not_blacklisted)
    for equipment_name in equipments_not_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1

        time_str = equipments.get(equipment_name, {}).get("time_updated", "")
        last_update = datetime.fromisoformat(time_str) if time_str else None

        if ensure_fresh(last_update, thresholds.equipment_update_hours):
            price = equipments[equipment_name]["sell_price"]
            print(f"{price:,}".replace(",", "."))
        else:
            copy(equipment_name)
            price = fetch_equipment_price(equipment_name, config.current_city)
            if price == -1:
                price = 0
                price_not_found_equipments.append(equipment_name)
            print(f"{price:,}".replace(",", "."))
            equipments[equipment_name]["sell_price"] = price
            equipments[equipment_name]["time_updated"] = datetime.now().isoformat()

    if equipments_not_blacklisted:
        print()

    # Send mail notifying sucess of equipment extraction
    should_send: bool = len(equipments_not_blacklisted) > 20
    mail_text = f"Os preços dos equipamentos de {profession} foram extraídos com sucesso."
    if input_option == 2:
        mail_text = f"Os preços dos equipamentos de {profession} dos níveis {start_level}-{end_level} foram extraídos com sucesso."

    if should_send:
        send_email_in_background(
            config=SMTPConfig(),
            to=["destinatario@example.com"],
            subject=f"[Dofus Profits] Preços de equipamentos de {profession} extraídos com sucesso",
            text=mail_text,
        )

    if price_not_found_equipments and get_bool_input(
        "O preço de alguns equipamentos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
    ):
        counter = 1
        total = len(price_not_found_equipments)
        for equipment_name in price_not_found_equipments:
            print(
                f"[{counter}/{total}] Preço de compra de [{equipment_name}]: ",
                end="",
                flush=True,
            )
            counter += 1
            copy(equipment_name)
            equipments[equipment_name] = {
                "sell_price": get_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    # Update resource prices
    print(f"Vá para o mercado de recursos de {config.current_city}.")
    get_ready_input("Pronto para iniciar a extração de preços dos recursos? [Entre com s/S] ")

    resources_to_update: set[str] = set(
        resource for equipment_name in equipment_names for resource in recipes[equipment_name]["recipe"]
    )
    resources_blacklisted = resources_to_update & set(config.resource_blacklist)
    resources_not_blacklisted = resources_to_update - resources_blacklisted

    # Ask user to manually input prices of blacklisted resources
    if resources_blacklisted:
        print("Alguns recursos estão na blacklist e talvez precisem ser atualizados manualmente.")

    need_new_line = False
    counter = 1
    total = len(resources_blacklisted)
    for resource in resources_blacklisted:
        print(
            f"[{counter}/{total}] Preço de compra de [{resource}]: ",
            end="",
            flush=True,
        )
        counter += 1

        time_str = resources.get(resource, {}).get("time_updated", "")
        last_update = datetime.fromisoformat(time_str) if time_str else None

        if ensure_fresh(last_update, thresholds.resource_update_hours):
            price = resources[resource]["price"]
            print(f"{price:,}".replace(",", "."))
        else:
            copy(resource)
            resources[resource] = {
                "price": get_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        need_new_line = True

    if need_new_line:
        print()

    # Automatically extract resources that are not blacklisted
    price_not_found_resources: list[str] = []
    need_new_line = False
    counter = 1
    total = len(resources_not_blacklisted)
    for resource in resources_not_blacklisted:
        print(
            f"[{counter}/{total}] Preço de compra de [{resource}]: ",
            end="",
            flush=True,
        )
        counter += 1

        time_str = resources.get(resource, {}).get("time_updated", "")
        last_update = datetime.fromisoformat(time_str) if time_str else None

        if ensure_fresh(last_update, thresholds.resource_update_hours):
            price = resources[resource]["price"]
        else:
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
        need_new_line = True

    if need_new_line:
        print()

    # Send mail notifying sucess of resource extraction
    if should_send:
        send_email_in_background(
            config=SMTPConfig(),
            to=["destinatario@example.com"],
            subject=f"[Dofus Profits] Preços de recursos de {profession} extraídos com sucesso",
            text=mail_text,
        )

    if price_not_found_resources and get_bool_input(
        "O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
    ):
        counter = 1
        total = len(price_not_found_resources)
        for resource in price_not_found_resources:
            print(
                f"[{counter}/{total}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            counter += 1
            copy(resource)
            resources[resource] = {
                "price": get_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    for equipment_name in equipment_names:
        update_equipment(resources, recipes, equipments, equipment_name)

    # Update all equipments that depend on updated resources
    update_all_equipments_given_resources(
        resources,
        resources_to_update,
        config.current_server,
        config.professions,
        load_json_data,
        save_json_data,
    )

    # Save all changes
    save_json_data(equipments, profession_path)
    save_json_data(recipes, recipes_path)
    save_json_data(resources, resources_path)

    # Display results
    info_str = get_multiple_equipments_info_str(equipments, recipes, equipment_names)
    display_equipments(info_str)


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

    equipments: dict[str, EquipmentEntry] = load_json_equipments(profession_path)
    recipes: dict[str, RecipeEntry] = load_json_recipes(recipes_path)

    # Ensure that levels and recipes are available
    for equipment_name in equipments:
        recipe = recipes.get(equipment_name)
        if recipe is None or "level" not in recipe:
            level = get_integer_input(f"Level de [{equipment_name}]: ", low=1, high=200)
            recipes[equipment_name] = {
                "level": level,
                "recipe": recipe.get("recipe", {}) if recipe is not None else {},
            }

    # Ask for sort option
    sort_option = get_integer_input(
        "========== Ordenar por ==========\n"
        "1. Lucro\n"
        "2. Level\n"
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
        user_level = get_integer_input(f"Qual é seu level de {profession}? ", low=1, high=200)

        # Filter equipments to only those within user's level window
        min_level = max(0, user_level - 24)
        filtered_equipments: dict[str, EquipmentEntry] = {}
        for equipment_name, data in equipments.items():
            eq_level = recipes[equipment_name]["level"]
            if min_level <= eq_level <= user_level:
                filtered_equipments[equipment_name] = data
        equipments = filtered_equipments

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
                return equipments[eq_name]["craft_cost"] / xp_factor
            # cost per XP -> descending
            return equipments[eq_name]["profit"] * xp_factor

        # 6 = descending, 7 = ascending
        reverse = sort_option == 6
        sorted_equipment_names = sorted(equipments, key=xp_key, reverse=reverse)

        # Generate and show information
        info_str = get_multiple_equipments_info_str(equipments, recipes, sorted_equipment_names)
        display_equipments(info_str)
        return

    # Normal sorts
    # Filter equipments by level interval
    start_level, end_level = get_level_interval_input()
    filtered_equipments = {}
    for equipment_name, data in equipments.items():
        eq_level = recipes[equipment_name]["level"]
        if start_level <= eq_level <= end_level:
            filtered_equipments[equipment_name] = data
    equipments = filtered_equipments

    # Sort equipments
    def build_sort_key(option: int) -> tuple[Callable[[str], float | int], bool]:
        # returns (key_func, reverse)
        return [
            # 1. profit -> ascending
            (lambda eq_name: equipments[eq_name]["profit"], False),
            # 2. level -> ascending
            (lambda eq_name: recipes[eq_name]["level"], False),
            # 3. roi -> ascending
            (lambda eq_name: float(equipments[eq_name].get("roi", 0.0)), False),
            # 4. craft_cost -> descending
            (lambda eq_name: equipments[eq_name]["craft_cost"], True),
            # 5. min(sell_price, craft_cost) -> descending
            (
                lambda eq_name: min(
                    equipments[eq_name]["sell_price"],
                    equipments[eq_name]["craft_cost"],
                ),
                True,
            ),
        ][option - 1]

    key_func, reverse = build_sort_key(sort_option)
    sorted_equipment_names = sorted(equipments, key=key_func, reverse=reverse)

    # Generate and show information
    info_str = get_multiple_equipments_info_str(equipments, recipes, sorted_equipment_names)
    display_equipments(info_str)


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
    resources: dict[str, ResourceEntry] = load_json_resources(resources_path)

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
    equipments: dict[str, EquipmentEntry] = load_json_equipments(profession_path)
    recipes: dict[str, RecipeEntry] = load_json_recipes(recipes_path)
    resources: dict[str, ResourceEntry] = load_json_resources(resource_path)

    # Ask for equipments to update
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
            level = get_integer_input(f"Level de [{equipment_name}]: ", low=1, high=200)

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

    equipments_to_update: set[str] = set(equipment_names)
    equipments_blacklisted: set[str] = equipments_to_update & set(config.equipment_blacklist)
    equipments_not_blacklisted: set[str] = equipments_to_update - equipments_blacklisted

    # Ask user to manually input prices of blacklisted equipments
    if equipments_blacklisted:
        print("Alguns equipamentos estão na blacklist e precisam ser atualizados manualmente.")

    counter = 1
    total = len(equipments_blacklisted)
    for equipment_name in equipments_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1
        copy(equipment_name)
        price = get_integer_input(end="")
        equipments[equipment_name]["sell_price"] = price
        equipments[equipment_name]["time_updated"] = datetime.now().isoformat()

        # Update equipment profit
        update_equipment(resources, recipes, equipments, equipment_name)
    if equipments_blacklisted:
        print()

    # Automatically extract equipments that are not blacklisted
    counter = 1
    total = len(equipments_not_blacklisted)
    for equipment_name in equipments_not_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1
        copy(equipment_name)
        price = fetch_equipment_price(equipment_name, config.current_city)
        if price == -1:
            price = 0
        print(f"{price:,}".replace(",", "."))
        equipments[equipment_name]["sell_price"] = price
        equipments[equipment_name]["time_updated"] = datetime.now().isoformat()

        # Update equipment profit
        update_equipment(resources, recipes, equipments, equipment_name)
    if equipments_not_blacklisted:
        print()

    save_json_data(equipments, profession_path)

    info_str = get_multiple_equipments_info_str(equipments, recipes, equipment_names)
    display_equipments(info_str)


def option5(config: Config) -> None:
    """
    (5) Atualizar recursos
    """
    resources_path = get_resources_path(config.current_server)
    resources: dict[str, ResourceEntry] = load_json_resources(resources_path)

    resources_to_update: set[str] = set(get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: '))
    resources_blacklisted: set[str] = resources_to_update & set(config.resource_blacklist)
    resources_not_blacklisted: set[str] = resources_to_update - resources_blacklisted

    # Ask user to manually input prices of blacklisted resources
    if resources_blacklisted:
        print("Alguns recursos estão na blacklist e precisam ser atualizados manualmente.")

    counter = 1
    total = len(resources_blacklisted)
    for resource in resources_blacklisted:
        print(f"[{counter}/{total}] Preço de compra de [{resource}]: ", end="", flush=True)
        counter += 1
        copy(resource)
        resources[resource] = {
            "price": get_integer_input(end=""),
            "time_updated": datetime.now().isoformat(),
        }
    if resources_blacklisted:
        print()

    # Automatically extract resources that are not blacklisted
    price_not_found_resources: list[str] = []
    counter = 1
    total = len(resources_not_blacklisted)
    for resource in resources_not_blacklisted:
        print(f"[{counter}/{total}] Preço de compra de [{resource}]: ", end="", flush=True)
        counter += 1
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
        counter = 1
        total = len(price_not_found_resources)
        for resource in price_not_found_resources:
            print(
                f"[{counter}/{total}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            counter += 1
            copy(resource)
            resources[resource] = {
                "price": get_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    update_all_equipments_given_resources(
        resources,
        resources_to_update,
        config.current_server,
        config.professions,
        load_json_data,
        save_json_data,
    )
    save_json_data(resources, resources_path)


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
        "2. Ver equipamentos\n"
        "3. Ver recursos\n"
        "4. Atualizar equipamentos\n"
        "5. Atualizar recursos\n"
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
