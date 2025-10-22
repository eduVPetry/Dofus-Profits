from sys import maxsize
from re import findall
from typing import List, Tuple

from rich import print
from rich.console import Console

print = Console(highlight=False).print


def get_non_negative_integer_input(
    prompt: str = "", low: int = 0, high: int = maxsize, end: str = "\n"
) -> int:
    """
    Prompt the user for an integer input within a specified range.
    """
    _input = input(prompt).strip().replace(".", "")
    while not (_input.isdigit() and low <= int(_input) <= high):
        _input = input(prompt).strip().replace(".", "")
    print(end=end)
    return int(_input)


def get_bool_input(prompt: str = "", end: str = "\n") -> bool:
    """
    Prompt the user for a boolean input ('s' for yes, 'n' for no).
    """
    _input = input(prompt).strip().lower()
    while _input not in {"s", "n"}:
        _input = input(prompt).strip().lower()
    print(end=end)
    return _input == "s"


def get_names_input(prompt: str = "", end: str = "\n") -> List[str]:
    """
    Prompt the user to enter names enclosed in square brackets.
    """
    pattern = r"\[(.+?)\]"
    names = findall(pattern, input(prompt))
    while not names:
        names = findall(pattern, input(prompt))
    print(end=end)
    return names


def get_ready_input(prompt: str = "", end: str = "\n") -> None:
    """
    Prompt the user until they enter "s" or "S".
    """
    while input(prompt).strip().lower() != "s":
        pass
    print(end=end)


def get_level_interval_input(
    prompt: str = "Informe o intervalo de níveis (ex.: 1-200): ",
    min_level: int = 1,
    max_level: int = 200,
    end: str = "\n",
) -> Tuple[int, int]:
    while True:
        _input = input(prompt).strip()
        if "-" not in _input:
            print(
                f"[#FF8C00]Entrada inválida. Por favor, informe dois números separados por um traço (ex.: {min_level}-{max_level}).[/#FF8C00]"
            )
            continue
        try:
            start_level, end_level = map(int, _input.split("-"))
            if (
                min_level <= start_level <= max_level
                and min_level <= end_level <= max_level
                and start_level <= end_level
            ):
                print(end=end)
                return start_level, end_level
            else:
                print(
                    f"[#FF8C00]Por favor, informe um intervalo válido entre {min_level}-{max_level}, onde começo ≤ fim.[/#FF8C00]"
                )
        except ValueError:
            print(
                f"[#FF8C00]Entrada inválida. Por favor, informe dois números separados por um traço (ex.: {min_level}-{max_level}).[/#FF8C00]"
            )


def display_equipments_info(info_str: str) -> None:
    """
    Display the given equipment information string to the user.
    """
    print(info_str)


def get_profession_input(PROFESSIONS):
    """
    Prompt the user to choose a profession, or go back.
    Returns:
        str: The chosen profession name.
        None: If the user chooses to go back.
    """
    print("========== Escolha uma profissão ==========")
    for i, profession in enumerate(PROFESSIONS, start=1):
        print(f"{i}. {profession.capitalize()}")
    # Add back option
    back_option = len(PROFESSIONS) + 1
    print(f"{back_option}. Voltar\n")

    prof_option = get_non_negative_integer_input("", 1, back_option)
    if prof_option == back_option:
        return None  # User chose to go back
    return PROFESSIONS[prof_option - 1]
