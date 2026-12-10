"""Terminal input and output: prompts that ask again until the answer is valid, and Rich printing."""

from re import findall
from sys import maxsize
from typing import Any

from rich.console import Console
from rich.markup import escape

from ..models.i18n import _, pgettext
from ..models.numbers import format_kamas, parse_price
from ..models.professions import ALL_PROFESSIONS, profession_label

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
    if high != maxsize:
        expected = _("a whole number between {low} and {high}").format(low=low, high=high)
    else:
        expected = _("a whole number from {low} up").format(low=low)
    while True:
        _input = input(prompt).strip()
        if _input.isdigit() and low <= int(_input) <= high:
            print(end=end)
            return int(_input)
        show_error(_("Invalid input: enter {expected}.").format(expected=expected))


def price_example() -> str:
    """The examples of a valid price an invalid one's message gives: "1500 ou 1.500" in Portuguese."""
    return _("{plain} or {grouped}").format(plain=1500, grouped=format_kamas(1500))


def get_price_input(game_language: str, prompt: str = "", end: str = "\n") -> int | None:
    """
    Prompt for a price in kamas (``parse_price``), written as the interface's language or the game's
    (``game_language``) writes it. An empty answer skips and returns None.
    An invalid one is rejected with a message and asked again.
    """
    while True:
        raw = input(prompt).strip()
        if not raw:
            print(end=end)
            return None
        try:
            value = parse_price(raw, game_language)
        except ValueError:
            show_error(
                _("Invalid price: enter a positive whole number (e.g. {example}) or leave it empty to skip.").format(
                    example=price_example()
                )
            )
            prompt = _("Price (empty to skip): ")
            continue
        print(end=end)
        return value


def yes_letter() -> str:
    """The letter that answers yes, in the interface's language ("s" in Portuguese)."""
    # TRANSLATORS: the one letter typed to answer yes, in lower case ("y" in English)
    return pgettext("yes", "y").lower()


def no_letter() -> str:
    """The letter that answers no, in the interface's language ("n" in Portuguese)."""
    # TRANSLATORS: the one letter typed to answer no, in lower case
    return pgettext("no", "n").lower()


def get_bool_input(prompt: str = "", end: str = "\n") -> bool:
    """
    Prompt the user for a boolean input: the interface language's letters for yes and no ('s' and 'n' in Portuguese).
    """
    yes, no = yes_letter(), no_letter()
    while True:
        _input = input(prompt).strip().lower()
        if _input in {yes, no}:
            print(end=end)
            return _input == yes
        show_error(_("Answer Y (yes) or N (no)."))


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
        show_error(_("Write each name in square brackets, for example: [Sword] [Axe]."))


def get_quantities_input(prompt: str, count: int) -> list[int]:
    """Exactly ``count`` positive whole numbers separated by spaces; anything else is asked again."""
    while True:
        tokens = input(prompt).split()  # any amount of whitespace
        if len(tokens) != count:
            show_error(_("Enter {count} quantity(ies), one per resource, separated by spaces.").format(count=count))
        elif not all(t.isdigit() and int(t) > 0 for t in tokens):
            show_error(_("The quantities must be whole numbers greater than zero."))
        else:
            return [int(t) for t in tokens]


def get_ready_input(prompt: str = "", end: str = "\n") -> None:
    """
    Prompt the user until they enter the letter for yes ("s" or "S" in Portuguese).
    """
    while input(prompt).strip().lower() != yes_letter():
        pass
    print(end=end)


def get_level_interval_input(
    prompt: str | None = None,
    min_level: int = 1,
    max_level: int = 200,
    end: str = "\n",
) -> tuple[int, int]:
    """A level range typed as ``start-end`` within the allowed levels; asked again until valid."""
    if prompt is None:
        prompt = _("Enter the level range (e.g. 1-200): ")
    not_a_range = _("Invalid input. Please enter two numbers separated by a dash (e.g. {low}-{high}).").format(
        low=min_level, high=max_level
    )

    while True:
        _input = input(prompt).strip()
        if "-" not in _input:
            show_error(not_a_range)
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
                show_error(
                    _("Please enter a valid range within {low}-{high}, where start ≤ end.").format(
                        low=min_level, high=max_level
                    )
                )
        except ValueError:
            show_error(not_a_range)


def get_profession_input(professions: list[str]) -> str | None:
    """
    Prompt the user to choose a profession, or every one at once (``ALL_PROFESSIONS``, offered with
    more than one, as in the window), or go back.
    Returns:
        str: The chosen profession name, or ``ALL_PROFESSIONS``.
        None: If the user chooses to go back.
    """
    choices = [*professions, ALL_PROFESSIONS] if len(professions) > 1 else list(professions)
    print(_("========== Choose a profession =========="))
    for i, profession in enumerate(choices, start=1):
        label = profession_label(profession)
        # The first letter only: capitalize() would lower German nouns ("alle Berufe")
        print(f"{i}. {label[:1].upper() + label[1:]}")
    # Add back option
    back_option = len(choices) + 1
    print(f"{back_option}. {_('Back')}\n")

    prof_option = get_integer_input("", 1, back_option)
    if prof_option == back_option:
        return None  # User chose to go back
    return choices[prof_option - 1]


def display_items(info: str) -> None:
    """Print the rendered items."""
    rprint(info)
