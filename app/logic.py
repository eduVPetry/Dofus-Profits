from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, cast

from .dofus_types import EquipmentEntry, RecipeEntry, ResourceEntry
from .path_utils import get_profession_path, get_recipes_path

# Type alias for JSON data
JSONDict = dict[str, Any]


def ensure_fresh(timestamp: datetime | None, threshold_hours: int) -> bool:
    """
    Check if a given timestamp is within a certain threshold of the current time.
    """
    if timestamp is None:
        return False
    return (datetime.now() - timestamp) < timedelta(hours=threshold_hours)


def update_equipment(
    resources: dict[str, ResourceEntry],
    recipes: dict[str, RecipeEntry],
    equipments: dict[str, EquipmentEntry],
    equipment_name: str,
) -> None:
    """
    Update the craft cost and profit of a single equipment based on its recipe and resource prices.
    """
    if equipment_name not in equipments:
        equipments[equipment_name] = {}
    equipment = equipments[equipment_name]

    craft_cost = sum(
        resources.get(res, {}).get("price", 0) * qty for res, qty in recipes[equipment_name]["recipe"].items()
    )

    if "sell_price" not in equipment:
        equipment["sell_price"] = 0

    profit = calculate_profit(equipment["sell_price"], craft_cost)

    equipment["craft_cost"] = craft_cost
    equipment["profit"] = profit
    equipment["roi"] = calculate_roi(profit, craft_cost)


def update_all_equipments_given_resources(
    resources: dict[str, ResourceEntry],
    updated_resources: set[str],
    server: str,
    PROFESSIONS: list[str],
    load_data_func: Callable[[Path], JSONDict],
    save_data_func: Callable[[JSONDict, Path], None],
) -> None:
    """
    Update equipments across all professions that depend on the given updated_resources.
    This function uses injected load_data_func and dump_data_func to avoid direct file I/O.
    """
    for profession in PROFESSIONS:
        profession_filename = get_profession_path(server, profession)
        recipes_filename = get_recipes_path(profession)
        equipments = cast(dict[str, EquipmentEntry], load_data_func(profession_filename))
        recipes = cast(dict[str, RecipeEntry], load_data_func(recipes_filename))

        updated = False
        for equipment_name in equipments:
            recipe_entry = recipes.get(equipment_name)
            if isinstance(recipe_entry, dict):
                needed_resources = recipe_entry.get("recipe", {})
            else:
                needed_resources = {}

            if any(r in updated_resources for r in needed_resources):
                update_equipment(resources, recipes, equipments, equipment_name)
                updated = True

        if updated:
            save_data_func(equipments, profession_filename)


def calculate_profit(sell_price: int, craft_cost: int) -> int:
    return sell_price - craft_cost


def calculate_roi(profit: int, craft_cost: int) -> float:
    return 100 * profit / craft_cost if craft_cost > 0 else 0


def get_equipment_info_str(
    equipments: dict[str, EquipmentEntry],
    recipes: dict[str, RecipeEntry],
    equipment_name: str,
) -> str:
    """
    Retorna uma string formatada com as informações do equipamento, com o nome destacado.

    Parâmetros:
        equipments (dict): Dicionário contendo os dados dos equipamentos.
        equipment_name (str): Nome do equipamento.

    Retorna:
        str: String formatada com informações do equipamento.
    """
    equipment = equipments[equipment_name]
    level = recipes[equipment_name]["level"]
    profit = equipment["profit"]
    profit_color = "#00FF00" if profit > 0 else "#FF0000"
    profit_str = f"{profit:,}".replace(",", ".")
    roi = equipment.get("roi")
    roi_str = f"(ROI: {roi:.2f}%)" if roi is not None else ""

    eq_color = "#00AAFF"
    return (
        f"[{eq_color}][{equipment_name}][/{eq_color}] (Level {level})\n"
        f"Preço de Venda: {equipment['sell_price']:,}".replace(",", ".")
        + "\n" f"Custo de Craft: {equipment['craft_cost']:,}".replace(",", ".")
        + "\n"
        f"Lucro: [{profit_color}]{profit_str}[/{profit_color}] Kamas {roi_str}"
    )


def get_multiple_equipments_info_str(
    equipments: dict[str, EquipmentEntry],
    recipes: dict[str, RecipeEntry],
    equipment_names: list[str],
) -> str:
    """
    Return a formatted string containing info for multiple equipments.

    Parameters:
        equipments (dict): Dictionary of equipments.
        equipment_names (list[str]): List of equipment names to include.

    Returns:
        str: Formatted string containing info for each equipment separated by a blank line.
    """
    info_strings = [get_equipment_info_str(equipments, recipes, name) for name in equipment_names]
    return "\n\n".join(info_strings)
