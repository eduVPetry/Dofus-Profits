from re import findall
from sys import maxsize
from typing import Any

from rich.console import Console

# Rich print
console = Console(highlight=False)


def rprint(*args: Any, **kwargs: Any) -> None:
    console.print(*args, **kwargs)


def get_integer_input(prompt: str = "", low: int = 0, high: int = maxsize, end: str = "\n") -> int:
    while True:
        _input = input(prompt).strip().replace(".", "")
        if _input.isdigit():
            value = int(_input)
            if low <= value <= high:
                print(end=end)
                return value


def get_bool_input(prompt: str = "", end: str = "\n") -> bool:
    """
    Prompt the user for a boolean input ('s' for yes, 'n' for no).
    """
    while True:
        _input = input(prompt).strip().lower()
        if _input in {"s", "n"}:
            print(end=end)
            return _input == "s"


def get_names_input(prompt: str = "", end: str = "\n") -> list[str]:
    """
    Prompt the user to enter names enclosed in square brackets.
    """
    pattern = r"\[(.+?)\]"
    while True:
        names = findall(pattern, input(prompt))
        if names:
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
) -> tuple[int, int]:
    error_color = "#FF8C00"

    while True:
        _input = input(prompt).strip()
        if "-" not in _input:
            rprint(
                f"[{error_color}]Entrada inválida. Por favor, informe dois números separados por um traço (ex.: {min_level}-{max_level}).[/{error_color}]"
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
                rprint(
                    f"[{error_color}]Por favor, informe um intervalo válido entre {min_level}-{max_level}, onde começo ≤ fim.[/{error_color}]"
                )
        except ValueError:
            rprint(
                f"[{error_color}]Entrada inválida. Por favor, informe dois números separados por um traço (ex.: {min_level}-{max_level}).[/{error_color}]"
            )


def get_profession_input(professions: list[str]) -> str | None:
    """
    Prompt the user to choose a profession, or go back.
    Returns:
        str: The chosen profession name.
        None: If the user chooses to go back.
    """
    print("========== Escolha uma profissão ==========")
    for i, profession in enumerate(professions, start=1):
        print(f"{i}. {profession.capitalize()}")
    # Add back option
    back_option = len(professions) + 1
    print(f"{back_option}. Voltar\n")

    prof_option = get_integer_input("", 1, back_option)
    if prof_option == back_option:
        return None  # User chose to go back
    return professions[prof_option - 1]


def display_equipments(info: str) -> None:
    rprint(info)
