"""What makes a server's name, and how it is shown. Adding and removing servers is tested with each
interface (``test_flows.py``, ``test_window.py``)."""

from __future__ import annotations

import pytest

from app.models.servers import MAX_NAME_LENGTH, ServerRefused, server_label, server_name


@pytest.mark.parametrize(
    "typed, kept",
    [
        ("Draco", "draco"),
        ("  Hell Mina ", "hell mina"),
        ("Tal-Kasha", "tal-kasha"),
        ("Ombre2", "ombre2"),
        ("Éphédrya", "éphédrya"),
        ("x" * MAX_NAME_LENGTH, "x" * MAX_NAME_LENGTH),
    ],
)
def test_a_name_is_kept_in_lower_case_without_the_spaces_around_it(typed: str, kept: str) -> None:
    assert server_name(typed) == kept


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "   ",
        "a/b",
        "a\\b",
        "..",
        "../draco",
        "dr.aco",
        "a  b",
        "a_b",
        "-a",
        "a-",
        "a:b",
        "x" * (MAX_NAME_LENGTH + 1),
    ],
)
def test_a_name_that_cannot_name_a_folder_is_refused(typed: str) -> None:
    with pytest.raises(ServerRefused, match="Nome de servidor inválido"):
        server_name(typed)


@pytest.mark.parametrize("typed", ["CON", "nul", "Com1", "LPT9", "aux"])
def test_a_name_windows_reserves_is_refused(typed: str) -> None:
    with pytest.raises(ServerRefused, match="o Windows o reserva"):
        server_name(typed)


@pytest.mark.parametrize(
    "kept, shown", [("draco", "Draco"), ("hell mina", "Hell Mina"), ("tal-kasha", "Tal-Kasha"), ("ombre2", "Ombre2")]
)
def test_a_server_is_shown_with_each_word_capitalized(kept: str, shown: str) -> None:
    assert server_label(kept) == shown
