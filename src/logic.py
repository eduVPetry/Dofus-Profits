from src.color_utils import colorize
from src.path_utils import get_profession_filename, get_recipes_filename

from colorama import Fore, Style
from datetime import datetime, timedelta
from typing import Callable, Dict, Set, Tuple


def is_earlier_than_threshold(timestamp_string: str, threshold_hours: int, now=None) -> bool:
    '''
    Check if a given timestamp is within a certain threshold of the current time.
    '''
    now = now or datetime.now()
    if not timestamp_string:
        return False
    last_updated_time = datetime.fromisoformat(timestamp_string)
    return (now - last_updated_time) <= timedelta(hours=threshold_hours)


def update_equipment(resources: Dict[str, Dict[str, int]],
                     recipes: Dict[str, Dict[str, int]],
                     equipments: Dict[str, Dict[str, int]],
                     equipment_name: str) -> None:
    '''
    Update the craft cost and profit of a single equipment based on its recipe and resource prices.
    '''
    if equipment_name not in equipments:
        equipments[equipment_name] = {}
    equipment = equipments[equipment_name]

    craft_cost = sum(resources.get(res, {}).get('price', 0) * qty for res, qty in recipes[equipment_name]['recipe'].items())

    if 'sell_price' not in equipment:
        equipment['sell_price'] = 0

    profit = calculate_profit(equipment['sell_price'], craft_cost)

    equipment['craft_cost'] = craft_cost
    equipment['profit'] = profit
    equipment['roi'] = calculate_roi(profit, craft_cost)


def update_all_equipments_given_resources(resources: Dict[str, Dict[str, int]],
                                          updated_resources: Set[str],
                                          server: str,
                                          PROFESSIONS: Tuple[str, ...],
                                          load_data_func: Callable[[str], dict],
                                          dump_data_func: Callable[[dict, str], None]) -> None:
    '''
    Update equipments across all professions that depend on the given updated_resources.
    This function uses injected load_data_func and dump_data_func to avoid direct file I/O.
    '''
    for profession in PROFESSIONS:
        profession_filename = get_profession_filename(server, profession)
        recipes_filename = get_recipes_filename(profession)
        equipments = load_data_func(profession_filename)
        recipes = load_data_func(recipes_filename)

        updated = False
        for equipment_name in equipments:
            needed_resources = recipes.get(equipment_name, {}).get('recipe', {})
            if any(r in updated_resources for r in needed_resources):
                update_equipment(resources, recipes, equipments, equipment_name)
                updated = True

        if updated:
            dump_data_func(equipments, profession_filename)


def calculate_profit(sell_price: int, craft_cost: int) -> int:
    return sell_price - craft_cost


def calculate_roi(profit: int, craft_cost: int) -> float:
    return 100 * profit / craft_cost if craft_cost > 0 else 0


def get_equipment_info_str(equipments: Dict[str, Dict[str, int]],
                           recipes: Dict[str, Dict[str, int]],
                           equipment_name: str) -> str:
    """
    Retorna uma string formatada com as informações do equipamento, com o nome destacado.

    Parâmetros:
        equipments (dict): Dicionário contendo os dados dos equipamentos.
        equipment_name (str): Nome do equipamento.

    Retorna:
        str: String formatada com informações do equipamento.
    """
    equipment = equipments[equipment_name]
    equipment_name_colored = colorize(
        f"[{equipment_name}]", Fore.BLUE, Style.BRIGHT)
    level = recipes[equipment_name]["level"]
    profit = equipment["profit"]
    profit_color = Fore.GREEN if profit > 0 else Fore.RED
    profit_colored = colorize(f"{profit:,}".replace(",", "."), profit_color, Style.BRIGHT)
    roi = equipment.get("roi")
    roi_str = f'(ROI: {roi:.2f}%)' if roi else ''

    return (
        f"{equipment_name_colored} (Level {level})\n"
        f"Preço de Venda: {equipment['sell_price']:,}".replace(",", ".") + "\n"
        f"Custo de Craft: {equipment['craft_cost']:,}".replace(",", ".") + "\n"
        f"Lucro: {profit_colored} Kamas {roi_str}"
    )


def get_multiple_equipments_info_str(equipments: Dict[str, Dict[str, int]],
                                     recipes: Dict[str, Dict[str, int]],
                                     equipment_names: list) -> str:
    '''
    Return a formatted string containing info for multiple equipments.

    Parameters:
        equipments (dict): Dictionary of equipments.
        equipment_names (list[str]): List of equipment names to include.

    Returns:
        str: Formatted string containing info for each equipment separated by a blank line.
    '''
    info_strings = [get_equipment_info_str(equipments, recipes, name) for name in equipment_names]
    return '\n\n'.join(info_strings)
