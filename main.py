import yaml
from src.auto import fetch_equipment_price, fetch_resource_price
from src.config import load_config, dump_config
from src.data_manager import load_data, dump_data
from src.scraping import scrape
from src.mailer import SMTPConfig, send_email_in_background
from src.logic import (
    is_earlier_than_threshold,
    update_equipment,
    update_all_equipments_given_resources,
    get_multiple_equipments_info_str,
)
from src.ui import (
    display_equipments_info,
    get_bool_input,
    get_level_interval_input,
    get_names_input,
    get_non_negative_integer_input,
    get_profession_input,
    get_ready_input,
)
from src.path_utils import (
    get_profession_filename,
    get_recipes_filename,
    get_resources_filename,
)

from datetime import datetime
from pyperclip import copy
from sys import exit


def option1(
    server: str,
    city: str,
    PROFESSIONS: tuple,
    EQUIPMENT_UPDATE_THRESHOLD_HOURS: int,
    RESOURCE_UPDATE_THRESHOLD_HOURS: int,
    RESOURCE_BLACKLIST: set,
    EQUIPMENT_BLACKLIST: set,
) -> None:
    """
    (1) Calcular lucros de equipamentos selecionados.
    """
    profession = get_profession_input(PROFESSIONS)
    if profession is None:
        return  # User chose Voltar, go back to main menu

    # Load data
    profession_filename = get_profession_filename(server, profession)
    recipes_filename = get_recipes_filename(profession)
    resources_filename = get_resources_filename(server)

    equipments = load_data(profession_filename)
    recipes = load_data(recipes_filename)
    resources = load_data(resources_filename)

    # Ask for sort option
    calc_option = get_non_negative_integer_input(
        "========== Entrada ==========\n1. Manual\n2. Intervalo de level\n3. Voltar\n\n",
        1,
        3,
    )
    if calc_option == 3:
        return  # User chose to go back to main menu

    if calc_option == 1:
        # Ask user for equipments
        equipment_names = get_names_input(
            'Equipamentos ("[equip1] [equip2] [equip3] ...") para calcular: '
        )
    elif calc_option == 2:
        # Ask user for level interval
        start_level, end_level = get_level_interval_input()
        equipment_names = [
            equipment_name
            for equipment_name in recipes
            if start_level <= recipes[equipment_name]["level"] <= end_level
        ]
        if equipment_names == []:
            print(
                f"Não há equipamentos de {profession} de level {start_level}-{end_level}."
            )
            return  # No equipments in this level range
        print(
            f"Há {len(equipment_names)} equipamentos de {profession} de level {start_level}-{end_level}."
        )
        if not get_bool_input("Deseja prosseguir? [S/N] "):
            return  # User chose not to procceed

    # Ensure recipes exist
    verify_recipes = get_bool_input(
        "Deseja verificar se as receitas estão corretas? [S/N] "
    )

    for equipment_name in equipment_names:
        if equipment_name not in recipes:
            print(
                f"A receita de {equipment_name} está faltando. É necessário adicionar sua receita."
            )
            print(
                f"Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. Neste caso, volte e tente novamente.\n"
            )

            # Get the recipe from the user
            recipe_resources = get_names_input(
                f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{equipment_name}]: '
            )

            while True:
                quantities = (
                    input(
                        f"Quantidades (separadas por espaço) de recursos da receita de [{equipment_name}]: "
                    )
                    .strip()
                    .split(" ")
                )
                if len(quantities) == len(recipe_resources):
                    break
                print(
                    "O número de quantidades não corresponde ao número de recursos. Tente novamente."
                )
            # Get the level of the equipment
            level = get_non_negative_integer_input(
                f"Level de [{equipment_name}]: ", 1, 200
            )
            # Update the recipe
            recipes[equipment_name] = {
                "level": level,
                "recipe": {
                    resource: int(qty)
                    for resource, qty in zip(recipe_resources, quantities)
                },
            }
            print()
        elif verify_recipes:  # Confirm or update recipes for existing equipments
            # Check if level is present
            if "level" not in recipes[equipment_name]:
                level = get_non_negative_integer_input(
                    f"Level de [{equipment_name}]: ", 1, 200
                )
                recipes[equipment_name]["level"] = level

            prompt = (
                f"A receita de [{equipment_name}] ainda é essa? [S/N]\n"
                + "\n".join(
                    f"{quantity}x [{resource}]"
                    for resource, quantity in recipes[equipment_name]["recipe"].items()
                )
                + "\n"
            )
            if get_bool_input(prompt, end="\n"):
                continue
            # If not confirmed, ask for a new recipe
            recipe_resources = get_names_input(
                f'Recursos ("[rec1] [rec2] [rec3] ...") da receita de [{equipment_name}]: ',
                "",
            )

            while True:
                quantities = (
                    input(
                        f"Quantidades (separadas por espaço) de recursos da receita de [{equipment_name}]: "
                    )
                    .strip()
                    .split(" ")
                )
                if len(quantities) == len(recipe_resources):
                    break
                print(
                    "Número de quantidades não corresponde ao número de recursos. Tente novamente."
                )
            recipes[equipment_name]["recipe"] = {
                resource: int(q) for resource, q in zip(recipe_resources, quantities)
            }
            print()

    # Build equipments data structure
    for equipment_name in equipment_names:
        if equipment_name not in equipments:
            equipments[equipment_name] = {}

    # Update equipment prices
    print(f"Vá para o mercado de equipamentos de {city}.")
    get_ready_input(
        "Pronto para iniciar a extração de preços dos equipamentos? [Entre com s/S] "
    )

    equipments_to_update = set(equipment_names)
    equipments_blacklisted = equipments_to_update & EQUIPMENT_BLACKLIST
    equipments_not_blacklisted = equipments_to_update - equipments_blacklisted

    # Ask user to manually input prices of blacklisted equipments
    if equipments_blacklisted:
        print(
            "Alguns equipamentos estão na blacklist e talvez precisem ser atualizados manualmente."
        )

    counter, total = 1, len(equipments_blacklisted)
    for equipment_name in equipments_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1
        last_update_str = equipments[equipment_name].get("time_updated", "")
        if is_earlier_than_threshold(last_update_str, EQUIPMENT_UPDATE_THRESHOLD_HOURS):
            price = equipments[equipment_name]["sell_price"]
            print(f"{price:,}".replace(",", "."))
        else:
            copy(equipment_name)
            price = get_non_negative_integer_input(end="")
            equipments[equipment_name]["sell_price"] = price
            equipments[equipment_name]["time_updated"] = datetime.now().isoformat()
    if equipments_blacklisted:
        print()

    # Automatically extract equipments that are not blacklisted
    price_not_found_equipments = []
    counter, total = 1, len(equipments_not_blacklisted)
    for equipment_name in equipments_not_blacklisted:
        last_update_str = equipments[equipment_name].get("time_updated", "")
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1
        last_update_str = equipments[equipment_name].get("time_updated", "")
        if is_earlier_than_threshold(last_update_str, EQUIPMENT_UPDATE_THRESHOLD_HOURS):
            price = equipments[equipment_name]["sell_price"]
            print(f"{price:,}".replace(",", "."))
        else:
            copy(equipment_name)
            price = fetch_equipment_price(equipment_name, city)
            if price == -1:
                price = 0
                price_not_found_equipments.append(equipment_name)
            print(f"{price:,}".replace(",", "."))
            equipments[equipment_name]["sell_price"] = price
            equipments[equipment_name]["time_updated"] = datetime.now().isoformat()
    if equipments_not_blacklisted:
        print()

    # Send mail notifying sucess of equipment extraction
    if calc_option == 1:
        text = f"Os preços dos equipamentos de {profession} foram extraídos com sucesso."
    else:
        text = f"Os preços dos equipamentos de {profession} dos níveis {start_level}-{end_level} foram extraídos com sucesso."

    send_email_in_background(
        config=SMTPConfig(),
        to=["destinatario@example.com"],
        subject=f"[Dofus Profits] Preços de equipamentos de {profession} extraídos com sucesso",
        text=text,
    )

    if price_not_found_equipments and get_bool_input(
        "O preço de alguns equipamentos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
    ):
        counter, total = 1, len(price_not_found_equipments)
        for equipment_name in price_not_found_equipments:
            print(
                f"[{counter}/{total}] Preço de compra de [{equipment_name}]: ",
                end="",
                flush=True,
            )
            counter += 1
            copy(equipment_name)
            equipments[equipment_name] = {
                "sell_price": get_non_negative_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    # Ask if user wants to extract resource prices
    update_resources = get_bool_input("Deseja atualizar os preços dos recursos? [S/N] ")

    # Update resource prices
    print(f"Vá para o mercado de recursos de {city}.")
    get_ready_input("Pronto para iniciar a extração de preços dos recursos? [Entre com s/S] ")

    resources_to_update = set(
        resource
        for equipment_name in equipment_names
        for resource in recipes[equipment_name]["recipe"]
    )
    resources_blacklisted = resources_to_update & RESOURCE_BLACKLIST
    resources_not_blacklisted = resources_to_update - resources_blacklisted

    # Ask user to manually input prices of blacklisted resources
    if resources_blacklisted:
        print("Alguns recursos estão na blacklist e talvez precisem ser atualizados manualmente.")

    need_new_line = False
    counter, total = 1, len(resources_blacklisted)
    for resource in resources_blacklisted:
        if update_resources or resource not in resources:
            print(
                f"[{counter}/{total}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            counter += 1
            last_update_str = resources.get(resource, {}).get("time_updated", "")
            if is_earlier_than_threshold(
                last_update_str, RESOURCE_UPDATE_THRESHOLD_HOURS
            ):
                price = resources[resource]["price"]
                print(f"{price:,}".replace(",", "."))
            else:
                copy(resource)
                resources[resource] = {
                    "price": get_non_negative_integer_input(end=""),
                    "time_updated": datetime.now().isoformat(),
                }
            need_new_line = True
    if need_new_line:
        print()

    # Automatically extract resources that are not blacklisted
    price_not_found_resources = []
    need_new_line = False
    counter, total = 1, len(resources_not_blacklisted)
    for resource in resources_not_blacklisted:
        if update_resources or resource not in resources:
            print(
                f"[{counter}/{total}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            counter += 1
            last_update_str = resources.get(resource, {}).get("time_updated", "")
            if is_earlier_than_threshold(
                last_update_str, RESOURCE_UPDATE_THRESHOLD_HOURS
            ):
                price = resources[resource]["price"]
            else:
                copy(resource)
                price = fetch_resource_price(resource, city)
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
    if calc_option == 1:
        text = f"Os preços dos recursos de {profession} foram extraídos com sucesso."
    else:
        text = f"Os preços dos recursos de {profession} dos níveis {start_level}-{end_level} foram extraídos com sucesso."

    send_email_in_background(
        config=SMTPConfig(),
        to=["destinatario@example.com"],
        subject=f"[Dofus Profits] Preços de recursos de {profession} extraídos com sucesso",
        text=text,
    )

    if price_not_found_resources and get_bool_input(
        "O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
    ):
        counter, total = 1, len(price_not_found_resources)
        for resource in price_not_found_resources:
            print(
                f"[{counter}/{total}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            counter += 1
            copy(resource)
            resources[resource] = {
                "price": get_non_negative_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    for equipment_name in equipment_names:
        update_equipment(resources, recipes, equipments, equipment_name)

    # Update all equipments that depend on updated resources
    update_all_equipments_given_resources(
        resources, resources_to_update, server, PROFESSIONS, load_data, dump_data
    )

    # Save all changes
    dump_data(equipments, profession_filename)
    dump_data(recipes, recipes_filename)
    dump_data(resources, resources_filename)

    # Display results
    info_str = get_multiple_equipments_info_str(equipments, recipes, equipment_names)
    display_equipments_info(info_str)


def option2(server: str, PROFESSIONS: tuple) -> None:
    """
    (2) Ver equipamentos
    """
    profession = get_profession_input(PROFESSIONS)
    if profession is None:
        return  # User chose to go back to main menu

    # Load data
    profession_filename = get_profession_filename(server, profession)
    recipes_filename = get_recipes_filename(profession)

    equipments = load_data(profession_filename)
    recipes = load_data(recipes_filename)

    # Ensure that levels and recipes are available
    for equipment_name in equipments:
        if "level" not in recipes.get(equipment_name, {}):
            recipes[equipment_name] = {
                "level": get_non_negative_integer_input(
                    f"Level de [{equipment_name}]: ", 1, 200
                ),
                "recipe": recipes.get(equipment_name, {}).get("recipe", {}),
            }

    # Ask for sort option
    sort_option = get_non_negative_integer_input(
        "========== Ordenar por ==========\n1. Lucro\n2. Level\n3. Retorno sobre investimento (ROI)\n4. Custo de Craft\n5. min(Preço de Venda, Custo de Craft)\n6. Custo de Craft/XP\n7. Lucro*XP\n8. Voltar\n\n",
        1,
        8,
    )
    if sort_option == 8:
        return  # User chose to go back to main menu

    if sort_option == 6 or sort_option == 7:
        user_level = get_non_negative_integer_input(
            f"Qual é seu level de {profession}? ", 1, 200
        )
        equipments = equipments = {
            equipment_name: data
            for equipment_name, data in equipments.items()
            if max(0, user_level - 24) <= recipes[equipment_name]["level"] <= user_level
        }

        xp = [
            [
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
            ],  # ~lvl 50
            [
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
            ],  # ~lvl 100
            [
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
            ],  # ~lvl 150
        ]

        _abs = [abs(user_level - 50), abs(user_level - 100), abs(user_level - 150)]
        idx = _abs.index(min(_abs))

        def _key(eq_name):
            eq_level = recipes[eq_name]["level"]
            eq_xp = xp[idx][user_level - eq_level] * (user_level * 20)
            if sort_option == 6:
                return equipments[eq_name]["craft_cost"] / eq_xp
            return equipments[eq_name]["profit"] * eq_xp

        _reverse = sort_option == 6
        sorted_equipment_names = sorted(equipments, key=_key, reverse=_reverse)

        # Generate and show information
        info_str = get_multiple_equipments_info_str(
            equipments, recipes, sorted_equipment_names
        )
        display_equipments_info(info_str)
        return

    # Filter equipments by level interval
    start_level, end_level = get_level_interval_input()
    equipments = {
        equipment_name: data
        for equipment_name, data in equipments.items()
        if start_level <= recipes[equipment_name]["level"] <= end_level
    }

    # Sort equipments
    def sort_by():
        return [
            (lambda eq_name: equipments[eq_name]["profit"], False),
            (lambda eq_name: recipes[eq_name]["level"], False),
            (lambda eq_name: equipments[eq_name].get("roi"), False),
            (lambda eq_name: equipments[eq_name]["craft_cost"], True),
            (
                lambda eq_name: min(
                    equipments[eq_name]["sell_price"], equipments[eq_name]["craft_cost"]
                ),
                True,
            ),
        ][sort_option - 1]

    _key, _reverse = sort_by()
    sorted_equipment_names = sorted(equipments, key=_key, reverse=_reverse)

    # Generate and show information
    info_str = get_multiple_equipments_info_str(
        equipments, recipes, sorted_equipment_names
    )
    display_equipments_info(info_str)


def option3(server: str) -> None:
    """
    (3) Ver recursos
    """
    sort_option = get_non_negative_integer_input(
        "========== Ordenar por ==========\n1. Ordem alfabética\n2. Preço\n3. Voltar\n\n",
        1,
        3,
    )
    if sort_option == 3:
        return  # User chose to go back to main menu

    resources_filename = get_resources_filename(server)
    resources = load_data(resources_filename)

    # Sort by name or price
    sort_by = (
        None if sort_option == 1 else lambda resource: resources[resource]["price"]
    )
    sorted_resource_names = sorted(resources, key=sort_by)

    # Show sorted resources
    for resource_name in sorted_resource_names:
        price = resources[resource_name]["price"]
        formatted_price = f"{price:,}".replace(",", ".")
        print(f"[{resource_name}]: {formatted_price}")


def option4(
    server: str, city: str, PROFESSIONS: tuple, EQUIPMENT_BLACKLIST: set
) -> None:
    """
    (4) Atualizar equipamentos
    """
    profession = get_profession_input(PROFESSIONS)
    if profession is None:
        return  # User chose to go back to main menu

    profession_filename = get_profession_filename(server, profession)
    recipes_filename = get_recipes_filename(profession)
    resource_filename = get_resources_filename(server)

    # Load data
    equipments = load_data(profession_filename)
    recipes = load_data(recipes_filename)
    resources = load_data(resource_filename)

    # Ask for equipments to update
    equipment_names = get_names_input(
        'Equipamentos ("[equip1] [equip2] [equip3] ...") a serem atualizados: '
    )

    # Ensure that equipment data exists
    for equipment_name in equipment_names:
        if equipment_name not in recipes:
            print(
                f"A receita de {equipment_name} está faltando. É necessário adicionar sua receita.\n"
            )
            # Get the recipe from the user
            recipe_resources = get_names_input(
                f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{equipment_name}]: '
            )

            while True:
                quantities = (
                    input(
                        f"Quantidades (separadas por espaço) de recursos da receita de [{equipment_name}]: "
                    )
                    .strip()
                    .split(" ")
                )
                if len(quantities) == len(recipe_resources):
                    break
                print(
                    "O número de quantidades não corresponde ao número de recursos. Tente novamente."
                )
            # Get the level of the equipment
            level = get_non_negative_integer_input(
                f"Level de [{equipment_name}]: ", 1, 200
            )
            # Update the recipe
            recipes[equipment_name] = {
                "level": level,
                "recipe": {
                    resource: int(qty)
                    for resource, qty in zip(recipe_resources, quantities)
                },
            }
        else:  # Confirm or update recipes for existing equipments
            # Check if level is present
            if "level" not in recipes[equipment_name]:
                level = get_non_negative_integer_input(
                    f"Level de [{equipment_name}]: ", 1, 200
                )
                recipes[equipment_name]["level"] = level

            prompt = (
                f"A receita de [{equipment_name}] ainda é essa? [S/N]\n"
                + "\n".join(
                    f"{quantity}x [{resource}]"
                    for resource, quantity in recipes[equipment_name]["recipe"].items()
                )
                + "\n"
            )
            if get_bool_input(prompt, end="\n"):
                continue
            # If not confirmed, ask for a new recipe
            recipe_resources = get_names_input(
                f'Recursos ("[rec1] [rec2] [rec3] ...") da receita de [{equipment_name}]: ',
                "",
            )

            while True:
                quantities = (
                    input(
                        f"Quantidades (separadas por espaço) de recursos da receita de [{equipment_name}]: "
                    )
                    .strip()
                    .split(" ")
                )
                if len(quantities) == len(recipe_resources):
                    break
                print(
                    "Número de quantidades não corresponde ao número de recursos. Tente novamente."
                )
            recipes[equipment_name]["recipe"] = {
                resource: int(q) for resource, q in zip(recipe_resources, quantities)
            }
        print()

    # Update equipment prices
    print(f"Vá para o mercado de equipamentos de {city}.")
    get_ready_input(
        "Pronto para iniciar a extração de preços dos equipamentos? [Entre com s/S] "
    )

    equipments_to_update = set(equipment_names)
    equipments_blacklisted = equipments_to_update & EQUIPMENT_BLACKLIST
    equipments_not_blacklisted = equipments_to_update - equipments_blacklisted

    # Ask user to manually input prices of blacklisted equipments
    if equipments_blacklisted:
        print(
            "Alguns equipamentos estão na blacklist e precisam ser atualizados manualmente."
        )

    counter, total = 1, len(equipments_blacklisted)
    for equipment_name in equipments_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1
        copy(equipment_name)
        price = get_non_negative_integer_input(end="")
        equipments[equipment_name]["sell_price"] = price
        equipments[equipment_name]["time_updated"] = datetime.now().isoformat()

        # Update equipment profit
        update_equipment(resources, recipes, equipments, equipment_name)
    if equipments_blacklisted:
        print()

    # Automatically extract equipments that are not blacklisted
    counter, total = 1, len(equipments_not_blacklisted)
    for equipment_name in equipments_not_blacklisted:
        print(
            f"[{counter}/{total}] Preço de venda de [{equipment_name}]: ",
            end="",
            flush=True,
        )
        counter += 1
        copy(equipment_name)
        price = fetch_equipment_price(equipment_name, city)
        if price == -1:
            price = 0
        print(f"{price:,}".replace(",", "."))
        equipments[equipment_name]["sell_price"] = price
        equipments[equipment_name]["time_updated"] = datetime.now().isoformat()

        # Update equipment profit
        update_equipment(resources, recipes, equipments, equipment_name)
    if equipments_not_blacklisted:
        print()

    dump_data(equipments, profession_filename)

    info_str = get_multiple_equipments_info_str(equipments, recipes, equipment_names)
    display_equipments_info(info_str)


def option5(
    server: str, city: str, PROFESSIONS: tuple, RESOURCE_BLACKLIST: set
) -> None:
    """
    (5) Atualizar recursos
    """
    resources_filename = get_resources_filename(server)
    resources = load_data(resources_filename)

    resources_to_update = set(
        get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: ')
    )
    resources_blacklisted = resources_to_update & RESOURCE_BLACKLIST
    resources_not_blacklisted = resources_to_update - resources_blacklisted

    # Ask user to manually input prices of blacklisted resources
    if resources_blacklisted:
        print(
            "Alguns recursos estão na blacklist e precisam ser atualizados manualmente."
        )

    counter, total = 1, len(resources_blacklisted)
    for resource in resources_blacklisted:
        print(
            f"[{counter}/{total}] Preço de compra de [{resource}]: ", end="", flush=True
        )
        counter += 1
        copy(resource)
        resources[resource] = {
            "price": get_non_negative_integer_input(end=""),
            "time_updated": datetime.now().isoformat(),
        }
    if resources_blacklisted:
        print()

    # Automatically extract resources that are not blacklisted
    price_not_found_resources = []
    counter, total = 1, len(resources_not_blacklisted)
    for resource in resources_not_blacklisted:
        print(
            f"[{counter}/{total}] Preço de compra de [{resource}]: ", end="", flush=True
        )
        counter += 1
        copy(resource)
        price = fetch_resource_price(resource, city)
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
        counter, total = 1, len(price_not_found_resources)
        for resource in price_not_found_resources:
            print(
                f"[{counter}/{total}] Preço de compra de [{resource}]: ",
                end="",
                flush=True,
            )
            counter += 1
            copy(resource)
            resources[resource] = {
                "price": get_non_negative_integer_input(end=""),
                "time_updated": datetime.now().isoformat(),
            }
        print()

    update_all_equipments_given_resources(
        resources, resources_to_update, server, PROFESSIONS, load_data, dump_data
    )
    dump_data(resources, resources_filename)


def quit() -> None:
    print("Encerrando...")
    exit(0)


def main():
    config = load_config()
    SERVERS = config["servers"]
    CITIES = config["cities"]
    PROFESSIONS = tuple(config["professions"])
    EQUIPMENT_UPDATE_THRESHOLD_HOURS = config["thresholds"]["equipment_update_hours"]
    RESOURCE_UPDATE_THRESHOLD_HOURS = config["thresholds"]["resource_update_hours"]
    SCRAPING_UPDATE_THRESHOLD_HOURS = config["thresholds"]["scraping_update_hours"]
    LAST_SCRAPED = config["last_scraped"]
    RESOURCE_BLACKLIST = set(config["resource_blacklist"])
    EQUIPMENT_BLACKLIST = set(config["equipment_blacklist"])

    print("======================== Dofus Profits ========================\n")

    # Perform scraping if threshold is reached
    if not is_earlier_than_threshold(LAST_SCRAPED, SCRAPING_UPDATE_THRESHOLD_HOURS):
        scrape()
        config["last_scraped"] = datetime.now().isoformat()
        dump_config(config)

    def choose_city(current_city):
        print("========== Cidade ==========")
        for i, city in enumerate(CITIES, start=1):
            print(f"{i}. {city}")
        print(f"{i+1}. Voltar\n")
        city_option = get_non_negative_integer_input("", 1, len(CITIES) + 1)
        if city_option == len(CITIES) + 1:
            return current_city  # Go back
        return CITIES[city_option - 1]

    def choose_server():
        print("========== Servidor ==========")
        for i, srv in enumerate(SERVERS, start=1):
            print(f"{i}. {srv.capitalize()}")
        print(f"{i+1}. Encerrar\n")
        server_option = get_non_negative_integer_input("", 1, len(SERVERS) + 1)
        if server_option == len(SERVERS) + 1:
            quit()
        return SERVERS[server_option - 1]

    city = config["default_city"]
    server = choose_server()

    def menu(city) -> int:
        """
        Exibe o menu principal e retorna a escolha do usuário.
        """
        print(f"\n<Servidor: {server.capitalize()} | Cidade: {city}>")
        print("========== Menu ==========")
        print("1. Calcular lucros")
        print("2. Ver equipamentos")
        print("3. Ver recursos")
        print("4. Atualizar equipamentos")
        print("5. Atualizar recursos")
        print("6. Escolher cidade")
        print("7. Escolher servidor")
        print("8. Encerrar\n")
        return get_non_negative_integer_input("", 1, 8)

    while True:
        choice = menu(city)
        if choice == 1:
            option1(
                server,
                city,
                PROFESSIONS,
                EQUIPMENT_UPDATE_THRESHOLD_HOURS,
                RESOURCE_UPDATE_THRESHOLD_HOURS,
                RESOURCE_BLACKLIST,
                EQUIPMENT_BLACKLIST,
            )
        elif choice == 2:
            option2(server, PROFESSIONS)
        elif choice == 3:
            option3(server)
        elif choice == 4:
            option4(server, city, PROFESSIONS, EQUIPMENT_BLACKLIST)
        elif choice == 5:
            option5(server, city, PROFESSIONS, RESOURCE_BLACKLIST)
        elif choice == 6:
            city = choose_city(city)
        elif choice == 7:
            server = choose_server()
        elif choice == 8:
            quit()


if __name__ == "__main__":
    main()
