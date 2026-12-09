"""The window's log of a price update: each step worded as the terminal prints it."""

from __future__ import annotations

import pytest
from flow_harness import pseudo_language, untranslated

from app.controllers.refresh import (
    BlacklistNotice,
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    ReadingSuspicious,
    StepEnded,
    TypingNotice,
)
from app.models import i18n
from app.views.update_log import UpdateLog


def _shown(events: list[Event]) -> tuple[list[str], list[tuple[int, int, str]]]:
    """The log lines and progress steps the window shows for ``events``."""
    lines: list[str] = []
    progress: list[tuple[int, int, str]] = []
    log = UpdateLog(lines.append, lambda *step: progress.append(step))
    for event in events:
        log.show(event)
    return lines, progress


def test_each_name_is_one_line_and_moves_the_bar() -> None:
    lines, progress = _shown(
        [
            ItemStarted(1, 4, "Preço de venda", "Espada"),
            PriceRead("Espada", 1500),
            ItemStarted(2, 4, "Preço de venda", "Arco"),
            PriceKept("Arco", None),
            ItemStarted(3, 4, "Preço de venda", "Machado"),
            ReadingSuspicious("Machado"),
            ItemStarted(4, 4, "Preço de venda", "Escudo"),
            PriceNotFound("Escudo", "nenhuma oferta"),
            StepEnded(),
        ]
    )

    assert lines == [
        "[1/4] Preço de venda de [Espada]: 1.500",
        "[2/4] Preço de venda de [Arco]: desconhecido",
        "[3/4] Preço de venda de [Machado]: leitura suspeita (preço de um dígito sem confirmação de outro lote)",
        "[4/4] Preço de venda de [Escudo]: não encontrado (nenhuma oferta)",
    ]
    assert progress == [
        (1, 4, "Preço de venda de [Espada]"),  # as the log names it
        (2, 4, "Preço de venda de [Arco]"),
        (3, 4, "Preço de venda de [Machado]"),
        (4, 4, "Preço de venda de [Escudo]"),
    ]


def test_notices_are_lines_of_their_own() -> None:
    lines, progress = _shown([BlacklistNotice("recursos"), TypingNotice("equipamentos")])

    assert lines == [
        "Alguns recursos estão na blacklist: seus preços são digitados.",
        "Leitura automática de preços desligada: digite os preços dos equipamentos.",
    ]
    assert progress == []


def test_a_step_ended_starts_the_next_line_afresh() -> None:
    lines, _ = _shown([ItemStarted(1, 1, "Preço de compra", "Ferro"), StepEnded(), PriceNotFound("Ferro", None)])

    assert lines == ["não encontrado"]  # no name left over from the step before


def test_every_line_of_the_log_is_translated(monkeypatch: pytest.MonkeyPatch) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    label, note = i18n._("Preço de venda"), i18n._("nenhuma oferta")  # as the update and the reader give them

    lines, progress = _shown(
        [
            BlacklistNotice("equipamentos"),
            TypingNotice("recursos"),
            ItemStarted(1, 3, label, "Espada"),
            PriceRead("Espada", 1500),
            ItemStarted(2, 3, label, "Arco"),
            PriceKept("Arco", None),
            ItemStarted(3, 3, label, "Machado"),
            ReadingSuspicious("Machado"),
            PriceNotFound("Machado", note),
            PriceNotFound("Machado", None),
        ]
    )

    assert untranslated("\n".join([*lines, *(text for *_, text in progress)])) == []
