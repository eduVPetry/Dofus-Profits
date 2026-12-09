"""Terminal input and output: prompts that ask again until the answer is valid, and Rich printing."""

from re import findall, fullmatch
from sys import maxsize
from typing import Any

from rich.console import Console
from rich.markup import escape

# Rich print
console = Console(highlight=False)


def rprint(*args: Any, **kwargs: Any) -> None:
    """Print with Rich markup, without its automatic highlighting."""
    console.print(*args, **kwargs)


ERROR_COLOR = "#FF8C00"


def show_error(message: str) -> None:
    """Print ``message`` as an error, its text shown as typed (no markup)."""
    rprint(f"[{ERROR_COLOR}]{escape(message)}[/{ERROR_COLOR}]")


def get_integer_input(prompt: str = "", low: int = 0, high: int = maxsize, end: str = "\n") -> int:
    """A whole number in [low, high]. Dots are not stripped, so "1.5" is rejected instead of becoming 15."""
    expected = f"um número inteiro entre {low} e {high}" if high != maxsize else f"um número inteiro a partir de {low}"
    while True:
        _input = input(prompt).strip()
        if _input.isdigit() and low <= int(_input) <= high:
            print(end=end)
            return int(_input)
        show_error(f"Entrada inválida: informe {expected}.")


PRICE_RETRY_PROMPT = "Preço (vazio para pular): "


def parse_price(raw: str) -> int:
    """A typed price in kamas: a positive integer, optionally with "." as the thousands separator
    ("1500" or "1.500"). Zero, decimals ("1.5") and anything else raise ValueError: only a positive
    whole number is a price.
    Shared by the terminal and the window."""
    text = raw.strip()
    if fullmatch(r"\d+|\d{1,3}(?:\.\d{3})+", text):
        value = int(text.replace(".", ""))
        if value > 0:
            return value
    raise ValueError(f"not a price: {raw!r}")


def get_price_input(prompt: str = "", end: str = "\n") -> int | None:
    """
    Prompt for a price in kamas (``parse_price``). An empty answer skips and returns None.
    An invalid one is rejected with a message and asked again.
    """
    while True:
        raw = input(prompt).strip()
        if not raw:
            print(end=end)
            return None
        try:
            value = parse_price(raw)
        except ValueError:
            show_error("Preço inválido: informe um inteiro positivo (ex.: 1500 ou 1.500) ou deixe vazio para pular.")
            prompt = PRICE_RETRY_PROMPT
            continue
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
        show_error("Responda S (sim) ou N (não).")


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
        show_error("Escreva cada nome entre colchetes, por exemplo: [Espada] [Machado].")


def get_quantities_input(prompt: str, count: int) -> list[int]:
    """Exactly ``count`` positive whole numbers separated by spaces; anything else is asked again."""
    while True:
        tokens = input(prompt).split()  # any amount of whitespace
        if len(tokens) != count:
            show_error(f"Informe {count} quantidade(s), uma por recurso, separadas por espaço.")
        elif not all(t.isdigit() and int(t) > 0 for t in tokens):
            show_error("As quantidades devem ser números inteiros maiores que zero.")
        else:
            return [int(t) for t in tokens]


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
    """A level range typed as ``start-end`` within the allowed levels; asked again until valid."""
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


def display_items(info: str) -> None:
    """Print the rendered items."""
    rprint(info)
