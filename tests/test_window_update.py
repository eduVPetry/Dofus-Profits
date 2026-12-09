"""Updating prices from the window: the terminal's price update on the profession and level range
shown, in a background thread, with typed prices as one form per list."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from flow_harness import App, pseudo_language, ts, untranslated
from pyperclip import PyperclipException
from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QWidget,
)

from app.controllers import updates, window_update
from app.controllers.refresh import PriceRequest
from app.controllers.window_update import Bridge, Prompts
from app.models.config import Blacklists
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_state_path
from app.models.price_book import AnyPriceBook, PriceBook
from app.models.ranking import SORTS
from app.services import auto, clipboard
from app.services.market_reading import SUSPICIOUS, Reading
from app.views.price_dialogs import PriceListDialog, ResourcePriceDialog
from app.views.resource_table import RESOURCE_PRICE
from app.views.window import RankingWindow

RECIPES = {
    "Espada": {"level": 10, "recipe": {"Ferro": 3, "Madeira": 2}},
    "Machado": {"level": 20, "recipe": {"Ferro": 5}},
    "Arco": {"level": 50, "recipe": {"Madeira": 1}},
}
DONE = "Atualização concluída."
STOPPED = "Atualização interrompida. Os preços obtidos até aqui foram salvos."


@pytest.fixture(scope="module")
def qt() -> Iterator[QApplication]:
    """The Qt application, made once for the module."""
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with a profession's recipes, catalogue and prices, and fake game and desktop."""
    app = App(monkeypatch)
    app.write_catalogue(["Espada", "Machado", "Arco"], ["Ferro", "Madeira"])
    app.write_recipes("ferreiro", RECIPES)
    app.write_items("ferreiro", {})
    app.write_resources({})
    return app


@pytest.fixture(autouse=True)
def copied(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names put on the clipboard. The real clipboard is never touched."""
    names: list[str] = []
    monkeypatch.setattr(clipboard, "copy", names.append)
    return names


@pytest.fixture(autouse=True)
def notifications(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The notifications the update would send, recorded instead."""
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(window_update, "send_notification_in_background", lambda **kw: sent.append(kw))
    return sent


class FakePrompts:
    """Answers the update's questions, and notes each one with the thread it was asked in."""

    def __init__(
        self,
        *,
        open_markets: bool = True,
        type_unread: bool = True,
        typed: dict[str, int | None] | None = None,
        on_question: Callable[[], None] = lambda: None,
        confirm: Callable[[str], bool] = lambda text: True,
    ) -> None:
        self.confirm = confirm
        self.open_markets = open_markets
        self.type_unread = type_unread
        self.typed = typed or {}
        self.on_question = on_question
        self.asked: list[tuple[Any, ...]] = []
        self.threads: set[int] = set()

    def _note(self, *question: Any) -> None:
        """Record a question and the thread it was asked in."""
        self.asked.append(question)
        self.threads.add(threading.get_ident())
        self.on_question()

    def go_to_market(self, category: str) -> bool:
        """Answer the market question."""
        self._note("market", category)
        return self.open_markets

    def offer(self, category: str) -> bool:
        """Answer whether to type the prices not read."""
        self._note("offer", category)
        return self.type_unread

    def ask_prices(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Answer a price list from ``typed``."""
        self._note("list", label, category, [(r.shown, r.current) for r in requests])  # as the form shows them
        return [self.typed.get(r.name) for r in requests]

    def confirm_unverifiable(self) -> bool:
        """Confirm the focus that cannot be checked."""
        self._note("unverifiable")
        return True

    def prompts(self) -> Prompts:
        """These answers as the window's ``Prompts``."""
        return Prompts(
            confirm_update=self.confirm,
            go_to_market=self.go_to_market,
            offer_manual_entry=self.offer,
            ask_prices=self.ask_prices,
            confirm_unverifiable=self.confirm_unverifiable,
        )


def _readers(app: App) -> dict[str, Callable[[str], Reading]]:
    """The fake market's readers, one per category."""
    return {c: partial(app.market._fetch, c) for c in ("equipamentos", "recursos", "consumíveis")}


def _window(
    app: App,
    prompts: FakePrompts,
    readers: dict[str, Callable[[str], Reading]] | None = None,
    *,
    background: bool = False,
    levels: tuple[int, int] = (1, 30),
) -> RankingWindow:
    """A window on the test server's ferreiro, its update run inline unless ``background``."""
    chosen = readers if readers is not None else _readers(app)
    kwargs: dict[str, Any] = {} if background else {"start": lambda work: work()}  # inline: one thread

    def game_readers(language: str) -> dict[str, Callable[[str], Reading]]:
        app.market.languages.add(language)
        return chosen

    window = RankingWindow(
        app.config, prompts=prompts.prompts(), backend=lambda: app.desktop, readers=game_readers, **kwargs
    )
    window.profession.setCurrentIndex(0)
    window.first_level.setValue(levels[0])
    window.last_level.setValue(levels[1])
    return window


def _noting(questions: list[str]) -> Callable[[str], bool]:
    """Confirms the update, noting the question."""

    def confirm(text: str) -> bool:
        questions.append(text)
        return True

    return confirm


def _log(window: RankingWindow) -> list[str]:
    """The update log's lines."""
    return window.log.toPlainText().splitlines()


# ---------------------------------------------------------------- the update
def test_the_update_reads_the_items_in_the_levels_shown_then_their_ingredients(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts)
    progress: list[tuple[int, int, str]] = []
    shown = window._show_progress

    def noting(count: int, total: int, text: str) -> None:
        progress.append((count, total, text))
        shown(count, total, text)

    window._show_progress = noting  # type: ignore[method-assign]

    window.update_prices.click()

    assert progress == [  # the bar follows each name
        (1, 2, "Preço de venda de [Espada]"),
        (2, 2, "Preço de venda de [Machado]"),
        (1, 2, "Preço de compra de [Ferro]"),
        (2, 2, "Preço de compra de [Madeira]"),
    ]
    assert questions[0].startswith(
        "Atualizar os preços de 2 itens de Ferreiro de nível 1-30 e dos seus ingredientes?\n\n"
        "Os preços recentes são mantidos. O programa diz qual mercado abrir no jogo. "
        "Os preços são lidos do jogo quando você clica na janela do Dofus."
    )
    assert app.market.calls == [
        ("equipamentos", "Espada"),
        ("equipamentos", "Machado"),  # Arco (level 50) is outside the range
        ("recursos", "Ferro"),
        ("recursos", "Madeira"),
    ]
    assert prompts.asked == [("market", "equipamentos"), ("market", "recursos")]
    assert app.items("ferreiro")["Espada"]["sell_price"] == 1000
    assert app.resources()["Madeira"]["price"] == 50
    assert window.resources.shown() == [("Ferro", "100"), ("Madeira", "50")]  # the resources tab too
    log = _log(window)
    assert log[:3] == [
        "Iniciando a extração de preços de itens craftáveis.",
        "Mercado de equipamentos.",
        "Clique na janela do Dofus para começar (aguardando até 0.3 s). "
        "Para interromper: tecla F8, mouse no canto superior esquerdo da tela ou tirar o foco do jogo.",
    ]
    assert "[1/2] Preço de venda de [Espada]: 1.000" in log
    assert "[2/2] Preço de compra de [Madeira]: 50" in log
    assert log[-1] == DONE
    # Ranked again with the new prices; the window is unlocked
    assert window.table.shown()["Classificação"] == ["Machado", "Espada"]
    assert window.running is None and window.update_prices.isEnabled() and window.server.isEnabled()
    assert not window.stop.isEnabled() and window.progress.isHidden()
    assert app.desktop.closed == app.desktop.sessions == 2  # each market's session ended cleanly


def test_recent_prices_are_kept(app: App, qt: QApplication) -> None:
    app.write_items("ferreiro", {"Espada": {"sell_price": 900, "time_updated": ts(1)}})
    app.market.prices = {"Machado": 2000, "Ferro": 100, "Madeira": 50}
    window = _window(app, FakePrompts())

    window.update_prices.click()

    assert ("equipamentos", "Espada") not in app.market.calls
    assert "[1/2] Preço de venda de [Espada]: 900" in _log(window)


def test_the_game_is_read_in_its_language(app: App, qt: QApplication) -> None:
    app.name_in("es", {"Espada": "Espada", "Machado": "Hacha", "Ferro": "Hierro", "Madeira": "Madera"})
    app.config.game_language = "es"
    app.market.prices = {"Espada": 1000, "Hacha": 2000, "Hierro": 100, "Madera": 50}
    window = _window(app, FakePrompts())

    window.update_prices.click()

    assert app.market.languages == {"es"}  # the titles and notices read in Spanish
    assert app.market.names("recursos") == {"Hierro", "Madera"}


def test_with_reading_off_each_market_is_one_list_to_type(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_resources({"Ferro": {"price": 80, "time_updated": ts(30)}})
    prompts = FakePrompts(typed={"Espada": 1500, "Machado": None, "Ferro": 90, "Madeira": 40})
    window = _window(app, prompts)
    assert not window.reading.isChecked()

    window.update_prices.click()

    assert prompts.asked == [
        ("market", "equipamentos"),
        ("list", "Preço de venda", "equipamentos", [("Espada", None), ("Machado", None)]),
        ("market", "recursos"),
        ("list", "Preço de compra", "recursos", [("Ferro", 80), ("Madeira", None)]),
    ]
    assert app.market.calls == [] and app.desktop.sessions == 0  # nothing sent to the game
    assert app.items("ferreiro")["Espada"]["sell_price"] == 1500
    assert "sell_price" not in app.items("ferreiro")["Machado"]  # empty: kept unknown, still listed
    assert app.resources()["Ferro"]["price"] == 90
    log = _log(window)
    assert "Leitura automática de preços desligada: digite os preços dos equipamentos." in log
    assert "Preço de venda: 1 de 2 preços digitados." in log
    assert log[-1] == DONE


def test_prices_not_read_are_offered_as_a_list_after_the_market(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts(typed={"Machado": 2500})
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked[:3] == [
        ("market", "equipamentos"),
        ("offer", "equipamentos"),
        ("list", "Preço de venda", "equipamentos", [("Machado", None)]),
    ]
    assert app.items("ferreiro")["Machado"]["sell_price"] == 2500
    assert "[2/2] Preço de venda de [Machado]: não encontrado" in _log(window)


def test_blacklisted_names_are_typed_before_the_reading(app: App, qt: QApplication) -> None:
    app.config.blacklists = {"pt": Blacklists(equipment=["Machado"])}
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts(typed={"Machado": 2500})
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked[:2] == [
        ("market", "equipamentos"),
        ("list", "Preço de venda", "equipamentos", [("Machado", None)]),
    ]
    assert ("equipamentos", "Machado") not in app.market.calls
    assert "Alguns equipamentos estão na blacklist: seus preços são digitados." in _log(window)


def test_without_automation_the_problems_are_shown_and_the_prices_can_be_typed(app: App, qt: QApplication) -> None:
    app.desktop.problem_list = ["Tesseract não encontrado"]
    prompts = FakePrompts(typed={"Espada": 1200})
    window = _window(app, prompts)

    window.update_prices.click()

    log = _log(window)
    assert log[2:5] == [
        "A leitura automática de preços não está disponível:",
        "  - Tesseract não encontrado",
        "Nenhum clique ou tecla foi enviado. Os preços podem ser digitados.",
    ]
    assert ("offer", "equipamentos") in prompts.asked
    assert app.items("ferreiro")["Espada"]["sell_price"] == 1200


def test_an_unverifiable_focus_is_confirmed_in_the_window(app: App, qt: QApplication) -> None:
    app.desktop.focus_script = [None]
    app.desktop.focused = None  # nothing can be checked: the start waits, then reads
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts()
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked[:2] == [("market", "equipamentos"), ("unverifiable",)]
    assert _log(window)[-1] == DONE


def test_a_notification_is_sent_after_many_readings(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch, notifications: list[dict[str, Any]]
) -> None:
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 1)
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}

    window = _window(app, FakePrompts())
    window.update_prices.click()

    assert [(n["title"], n["urgent"]) for n in notifications] == [
        ("Ferreiro: equipamentos craftáveis lidos, aguardando você", True),  # the next market waits for the player
        ("Ferreiro: atualização concluída", False),
    ]
    assert notifications[0]["settings"].topic == "dofus-profits-teste"
    assert "dos níveis 1-30" in notifications[0]["message"]

    app.config.notifications = None
    app.clock.advance(hours=13)  # every price old again
    window.update_prices.click()
    assert len(notifications) == 2
    assert "(Notificação não enviada: nenhum tópico do ntfy configurado em config/local.yaml.)" in _log(window)


def test_with_reading_off_a_market_of_recent_prices_opens_no_form(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_items("ferreiro", {n: {"sell_price": 900, "time_updated": ts(1)} for n in ("Espada", "Machado")})
    prompts = FakePrompts(typed={"Ferro": 90, "Madeira": 40})
    window = _window(app, prompts)

    window.update_prices.click()

    assert [q for q in prompts.asked if q[0] == "list"] == [
        ("list", "Preço de compra", "recursos", [("Ferro", None), ("Madeira", None)])
    ]
    assert "[1/2] Preço de venda de [Espada]: 900" in _log(window)


def test_a_suspicious_reading_is_said_and_not_stored(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": SUSPICIOUS, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    window = _window(app, FakePrompts())

    window.update_prices.click()

    assert (
        "[1/2] Preço de venda de [Espada]: leitura suspeita (preço de um dígito sem confirmação de outro lote)"
        in _log(window)
    )
    assert "sell_price" not in app.items("ferreiro")["Espada"]


def test_an_items_file_that_cannot_be_written_starts_nothing(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(self: AnyPriceBook, name: str) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    monkeypatch.setattr(PriceBook, "ensure_record", full_disk)
    prompts = FakePrompts()
    window = _window(app, prompts)

    window.update_prices.click()

    assert window.statusBar().currentMessage().startswith("Erro em um arquivo de dados")
    assert window.log.toPlainText().splitlines() == [
        "Erro em um arquivo de dados. A atualização não começou e o arquivo abaixo não foi alterado.",
        f"Arquivo: {Path('itens.json')}",
        "Problema: disco cheio",
        "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py).",
    ]
    assert prompts.asked == [] and window.running is None and window.update_prices.isEnabled()


# ---------------------------------------------------------------- stopping
def test_a_market_not_opened_stops_the_update(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts(open_markets=False))

    window.update_prices.click()

    assert app.market.calls == []
    assert _log(window)[-1] == STOPPED
    assert window.running is None and window.update_prices.isEnabled()


def test_parar_stops_at_the_next_name_and_keeps_the_prices_read(
    app: App, qt: QApplication, notifications: list[dict[str, Any]]
) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000}
    readers = _readers(app)
    window = _window(app, FakePrompts(), readers)
    read = readers["equipamentos"]

    def read_then_stop(name: str) -> Reading:
        reading = read(name)
        window.stop.click()  # as if pressed while the price was read
        return reading

    readers["equipamentos"] = read_then_stop

    window.update_prices.click()

    assert app.market.calls == [("equipamentos", "Espada")]
    assert app.items("ferreiro")["Espada"]["sell_price"] == 1000  # saved before stopping: a stop loses nothing
    assert _log(window)[-1] == STOPPED
    assert app.desktop.closed == app.desktop.sessions == 1  # the session ended cleanly
    assert notifications == []  # the player stopped it: nobody to call back


def test_the_game_losing_the_focus_stops_the_reading(
    app: App, qt: QApplication, notifications: list[dict[str, Any]]
) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000}
    readers = _readers(app)
    read = readers["equipamentos"]

    def read_then_click_elsewhere(name: str) -> Reading:
        reading = read(name)
        app.desktop.focused = None  # the player clicked the window
        return reading

    readers["equipamentos"] = read_then_click_elsewhere
    window = _window(app, FakePrompts(), readers)

    window.update_prices.click()

    assert app.items("ferreiro")["Espada"]["sell_price"] == 1000
    assert _log(window)[-1] == (
        "Automação interrompida: a janela do Dofus perdeu o foco. Os preços obtidos até aqui foram salvos."
    )
    assert app.desktop.clipboard_writes == ["texto do usuário"]  # the clipboard restored
    # The player may be away: the phone is told the reading stopped
    (stopped,) = notifications
    assert stopped["title"] == "Leitura de preços interrompida" and stopped["urgent"] is True


def test_closing_the_window_during_an_update_stops_it_first(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000}
    window: RankingWindow | None = None

    def close_now() -> None:
        assert window is not None
        if window.isVisible():
            assert not window.close()  # not yet: the update stops first

    window = _window(app, FakePrompts(on_question=close_now))
    window.show()

    window.update_prices.click()

    assert app.market.calls == []
    assert _log(window)[-1] == STOPPED
    assert not window.isVisible()  # closed once the update stopped


def test_a_data_file_error_stops_the_update_and_says_which_file(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.market.prices = {"Espada": 1000}

    def full_disk(self: AnyPriceBook, name: str, price: int) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    monkeypatch.setattr(PriceBook, "set_price", full_disk)
    window = _window(app, FakePrompts())

    window.update_prices.click()

    log = _log(window)
    assert "Erro em um arquivo de dados. A atualização foi interrompida e o arquivo abaixo não foi alterado." in log
    assert "Problema: disco cheio" in log
    assert window.update_prices.isEnabled()


def test_an_unexpected_error_still_unlocks_the_window(app: App, qt: QApplication) -> None:
    readers = _readers(app)
    readers["equipamentos"] = lambda name: 1 / 0  # type: ignore[assignment,return-value]
    window = _window(app, FakePrompts(), readers)

    window.update_prices.click()

    assert _log(window)[-1] == "Atualização interrompida por um erro. Os preços obtidos até aqui foram salvos."
    assert window.running is None and window.update_prices.isEnabled()


# ---------------------------------------------------------------- the window while it runs
def test_with_reading_on_the_market_message_says_to_click_the_game(app: App, qt: QApplication) -> None:
    texts: list[str] = []
    window: RankingWindow | None = None

    def ask_with_the_real_dialog() -> None:
        assert window is not None

        def read_then_click(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            texts.append(modal.text())
            _click("Parar")(modal)

        _answer_next_dialog(read_then_click)
        window.ask_market_open("equipamentos")

    window = _window(app, FakePrompts(on_question=ask_with_the_real_dialog))
    window.update_prices.click()

    assert texts[0] == (
        "Abra o mercado de equipamentos no jogo e clique em Pronto. Depois clique na janela do Dofus: a leitura começa."
    )


def test_the_window_is_locked_while_an_update_runs(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    states: list[dict[str, bool]] = []
    window: RankingWindow | None = None

    def note() -> None:
        assert window is not None
        first = window.table.topLevelItem(0)
        if first is not None:
            window.table.setCurrentItem(first)
        window.open_price_dialog()  # does nothing while the update writes the prices
        controls = (
            "server",
            "add_server_button",
            "remove_server_button",
            "profession",
            "sort",
            "first_level",
            "reload",
            "update_prices",
            "reading",
            "every_item",
            "every_resource",
            "update_selected",
            "edit_prices",
        )
        states.append({name: getattr(window, name).isEnabled() for name in controls})
        states[-1]["stop"] = window.stop.isEnabled()

    window = _window(app, FakePrompts(on_question=note))
    window.update_prices.click()

    assert states and all(not any(v for k, v in s.items() if k != "stop") for s in states)
    assert all(s["stop"] for s in states)


def test_no_items_in_the_range_starts_nothing(app: App, qt: QApplication) -> None:
    prompts = FakePrompts(confirm=lambda text: pytest.fail("not asked"))
    window = _window(app, prompts, levels=(100, 120))

    window.update_prices.click()

    assert window.statusBar().currentMessage() == "Não há itens de Ferreiro de nível 100-120."
    assert prompts.asked == [] and window.running is None


def test_declining_the_confirmation_starts_nothing(app: App, qt: QApplication) -> None:
    prompts = FakePrompts(confirm=lambda text: False)
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked == [] and "Espada" not in app.items("ferreiro")


def test_with_an_xp_sort_the_update_covers_the_items_within_reach(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts())
    window.sort.setCurrentIndex(window.sort.findData(next(sort.number for sort in SORTS if sort.uses_xp)))

    window.user_level.setValue(30)
    assert window.update_levels() == (6, 30)
    window.user_level.setValue(10)
    assert window.update_levels() == (1, 10)


def test_a_backwards_range_starts_nothing(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts(), levels=(30, 10))
    assert window.update_levels() is None
    window.update_prices.click()
    assert window.running is None


def test_the_question_mentions_reading_off_and_recipes_without_a_level(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_recipes("ferreiro", {**RECIPES, "Escudo": {"recipe": {"Ferro": 1}}})
    questions: list[str] = []
    window = _window(app, FakePrompts(confirm=_noting(questions)))

    window.update_prices.click()

    assert "A leitura automática está desligada: você digita os preços." in questions[0]
    assert questions[0].endswith("1 receita(s) de Ferreiro sem nível conhecido não entram no intervalo.")


# ---------------------------------------------------------------- rereading what is selected
def _select(tree: QTreeWidget, names: set[str]) -> None:
    """Select the rows of ``names`` in a table."""
    rows = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    for row in rows:  # the ranking's rows are under group headers; the resources' at the top
        assert row is not None
        children = [row.child(j) for j in range(row.childCount())] or [row]
        for child in children:
            assert child is not None
            child.setSelected(child.text(0)[1:-1] in names)  # shown in brackets


def _recent_prices(app: App) -> None:
    """Store recent prices for every item and resource of the fixture."""
    app.write_items("ferreiro", {n: {"sell_price": 900, "time_updated": ts(1)} for n in ("Espada", "Machado", "Arco")})
    app.write_resources({n: {"price": 10, "time_updated": ts(1)} for n in ("Ferro", "Madeira", "Couro")})


def test_rereading_the_selected_items_reads_them_even_when_recent(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.market.prices = {"Espada": 1000, "Arco": 3000}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts, levels=(1, 200))
    assert not window.reread_items.isEnabled()  # nothing selected

    _select(window.table, {"Espada", "Arco"})
    assert set(window.table.selected_items()) == {app.id("Arco"), app.id("Espada")}
    window.reread_items.click()

    assert questions[0].startswith("Reler o preço de venda de 2 item(ns) selecionado(s), mesmo os recentes?")
    assert app.market.calls == [("equipamentos", "Arco"), ("equipamentos", "Espada")]  # no ingredients
    assert prompts.asked == [("market", "equipamentos")]
    assert (app.items("ferreiro")["Espada"]["sell_price"], app.items("ferreiro")["Machado"]["sell_price"]) == (
        1000,
        900,
    )
    assert _log(window)[-1] == DONE
    assert window.reread_items.isEnabled()  # the selection is kept after the update


def test_rereading_the_selected_resources_reads_them_even_when_recent(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.market.prices = {"Ferro": 120}
    prompts = FakePrompts(typed={"Couro": 15})
    window = _window(app, prompts)
    window.tabs.setCurrentIndex(1)
    assert not window.reread_resources.isEnabled()

    _select(window.resources, {"Ferro", "Couro"})
    window.reread_resources.click()

    assert app.market.calls == [("recursos", "Couro"), ("recursos", "Ferro")]
    assert prompts.asked == [
        ("market", "recursos"),
        ("offer", "recursos"),
        ("list", "Preço de compra", "recursos", [("Couro", 10)]),  # not read: typed at the end
    ]
    assert window.resources.shown() == [("Couro", "15"), ("Ferro", "120"), ("Madeira", "10")]
    assert _log(window)[-1] == DONE


def test_on_the_resources_tab_the_update_reads_the_listed_resources_keeping_recent_ones(
    app: App, qt: QApplication
) -> None:
    app.write_resources(
        {"Ferro": {"price": 10, "time_updated": ts(1)}, "Madeira": {"price": 10}, "Couro": {"price": 10}}
    )
    app.market.prices = {"Madeira": 50, "Couro": 30}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts)
    tip = window.update_prices.toolTip()
    window.tabs.setCurrentIndex(1)
    assert window.update_prices.toolTip() != tip  # says what it does in this tab
    window.resource_search.setText("Mad")  # the search does not change what is updated

    window.update_prices.click()

    assert questions[0].startswith(
        "Atualizar os preços de compra de 3 recurso(s) listado(s)?\n\nOs preços recentes são mantidos."
    )
    assert app.market.calls == [("recursos", "Couro"), ("recursos", "Madeira")]  # Ferro is recent
    assert prompts.asked == [("market", "recursos")]
    assert (app.resources()["Couro"]["price"], app.resources()["Ferro"]["price"]) == (30, 10)
    assert _log(window)[-1] == DONE
    window.tabs.setCurrentIndex(0)
    assert window.update_prices.toolTip() == tip


def test_on_the_resources_tab_the_update_needs_resources_listed(app: App, qt: QApplication) -> None:
    prompts = FakePrompts()
    window = _window(app, prompts)
    window.tabs.setCurrentIndex(1)

    window.update_prices.click()

    assert prompts.asked == [] and window.running is None
    assert window.statusBar().currentMessage() == "Não há recursos listados."


def test_declining_the_resources_update_reads_nothing(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    questions: list[str] = []

    def decline(text: str) -> bool:
        questions.append(text)
        return False

    prompts = FakePrompts(confirm=decline)
    window = _window(app, prompts)
    window.tabs.setCurrentIndex(1)

    window.update_prices.click()
    assert len(questions) == 1
    window.running = window_update.PriceUpdate.__new__(window_update.PriceUpdate)  # another update runs
    window.start_resources_update()  # not even asked

    assert len(questions) == 1 and prompts.asked == [] and app.market.calls == []


def test_blacklisted_resources_are_typed_when_reread(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.config.blacklists = {"pt": Blacklists(resources=["Madeira"])}
    prompts = FakePrompts(typed={"Madeira": 12})
    window = _window(app, prompts)

    _select(window.resources, {"Madeira"})
    window.reread_resources.click()

    assert app.market.calls == []
    assert ("list", "Preço de compra", "recursos", [("Madeira", 10)]) in prompts.asked
    assert app.resources()["Madeira"]["price"] == 12


def test_with_reading_off_the_selected_items_come_as_one_list(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.config.automation = False
    questions: list[str] = []
    prompts = FakePrompts(typed={"Espada": 1100}, confirm=_noting(questions))
    window = _window(app, prompts, levels=(1, 200))

    _select(window.table, {"Espada", "Machado"})
    window.reread_items.click()

    assert "A leitura automática está desligada: você digita os preços." in questions[0]
    assert prompts.asked[1] == ("list", "Preço de venda", "equipamentos", [("Espada", 900), ("Machado", 900)])
    assert app.items("ferreiro")["Espada"]["sell_price"] == 1100


def test_the_selection_stays_when_the_tables_are_shown_again(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    window = _window(app, FakePrompts(), levels=(1, 200))
    _select(window.table, {"Espada", "Arco"})
    window.table.setCurrentItem(window.table.selectedItems()[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    current = window.table.selected_item()
    _select(window.resources, {"Couro"})

    window.sort.setCurrentIndex(window.sort.findData(5))  # min(sell, cost): ranked in another order
    window.sort_resources_by_column(RESOURCE_PRICE)
    window.reload.click()

    assert set(window.table.selected_items()) == {app.id("Espada"), app.id("Arco")}
    assert window.table.selected_item() == current and current is not None  # Editar preços still acts on it
    assert window.resources.selected() == [app.id("Couro")]


def test_declining_a_reread_reads_nothing(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    prompts = FakePrompts(confirm=lambda text: False)
    window = _window(app, prompts)
    window.start_items_reread()  # nothing selected: not even asked
    window.start_selected_update()
    window.start_resources_reread()

    _select(window.resources, {"Ferro"})
    window.reread_resources.click()
    _select(window.table, {"Espada"})
    window.reread_items.click()

    assert prompts.asked == [] and window.running is None


def test_the_reread_buttons_are_locked_during_an_update(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    _recent_prices(app)
    states: list[tuple[bool, bool, bool]] = []
    window: RankingWindow | None = None
    opened: list[str] = []

    def record(dialog: ResourcePriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0

    monkeypatch.setattr(ResourcePriceDialog, "exec", record)

    def note() -> None:
        assert window is not None
        states.append(
            (window.reread_items.isEnabled(), window.reread_resources.isEnabled(), window.edit_resources.isEnabled())
        )
        window.open_resource_dialog()  # a double-click: does nothing while the update writes the prices

    window = _window(app, FakePrompts(on_question=note))
    _select(window.table, {"Espada"})
    _select(window.resources, {"Ferro"})
    assert window.reread_items.isEnabled() and window.reread_resources.isEnabled() and window.edit_resources.isEnabled()

    window.reread_items.click()

    assert states and all(state == (False, False, False) for state in states)
    assert opened == []  # the update's error handling would hide a failure raised in the dialog
    assert window.reread_items.isEnabled() and window.reread_resources.isEnabled() and window.edit_resources.isEnabled()


# ---------------------------------------------------------------- every item of the profession (step c)
INCOMPLETE = "Cálculo incompleto (fora da classificação)"
UNKNOWN_LEVEL = "Nível desconhecido (fora da classificação e do filtro de nível)"


def test_every_item_lists_the_recipes_without_a_price_too(app: App, qt: QApplication) -> None:
    app.write_recipes("ferreiro", {**RECIPES, "Escudo": {"recipe": {"Ferro": 1}}})  # no level
    app.write_items("ferreiro", {"Machado": {"sell_price": 900, "time_updated": ts(1)}})
    window = _window(app, FakePrompts(), levels=(1, 30))
    assert window.every_item.isChecked()  # by default
    assert window.table.shown() == {INCOMPLETE: ["Espada", "Machado"], UNKNOWN_LEVEL: ["Escudo"]}  # Arco: level 50
    window.last_level.setValue(200)
    assert window.table.shown()[INCOMPLETE] == ["Arco", "Espada", "Machado"]  # each listed once, from A

    window.every_item.setChecked(False)
    assert window.table.shown() == {INCOMPLETE: ["Machado"]}  # no ingredient prices: incomplete


def test_updating_selected_items_reads_them_and_their_ingredients(app: App, qt: QApplication) -> None:
    app.write_resources({"Madeira": {"price": 40, "time_updated": ts(1)}})  # recent: kept
    app.market.prices = {"Arco": 3000}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts, levels=(1, 200))
    window.every_item.setChecked(True)
    assert not window.update_selected.isEnabled()

    window.item_search.setText("arco")
    _select(window.table, {"Arco"})
    window.update_selected.click()

    assert questions[0].startswith(
        "Atualizar os preços de 1 item(ns) selecionado(s) e dos seus ingredientes?\n\nOs preços recentes são mantidos."
    )
    assert app.market.calls == [("equipamentos", "Arco")]  # Madeira, its only ingredient, is recent
    assert app.items("ferreiro")["Arco"]["sell_price"] == 3000
    window.every_item.setChecked(False)
    window.item_search.setText("")
    assert window.table.shown() == {"Classificação": ["Arco"]}  # listed now, ranked with its prices


def test_an_item_reread_without_a_price_stays_listed(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts(type_unread=False), levels=(1, 200))
    window.every_item.setChecked(True)

    _select(window.table, {"Arco"})
    window.reread_items.click()

    assert app.market.calls == [("equipamentos", "Arco")]  # not found
    window.every_item.setChecked(False)
    assert window.table.shown() == {INCOMPLETE: ["Arco"]}  # kept listed, as the terminal does


def test_selected_items_that_cannot_be_kept_listed_start_nothing(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(self: AnyPriceBook, name: str) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    prompts = FakePrompts()
    window = _window(app, prompts, levels=(1, 200))
    window.every_item.setChecked(True)
    _select(window.table, {"Arco"})
    monkeypatch.setattr(PriceBook, "ensure_record", full_disk)

    window.update_selected.click()
    window.reread_items.click()

    assert window.statusBar().currentMessage().startswith("Erro em um arquivo de dados")
    assert prompts.asked == [] and window.running is None


# ---------------------------------------------------------------- the switch Ler preços do jogo automaticamente
def test_the_switch_is_the_terminals_setting_and_is_saved(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts())
    assert window.reading.isChecked()
    assert window.reading.toolTip().startswith("Ligado:")  # the tooltip says the state it is in

    window.reading.setChecked(False)

    assert window.reading.toolTip().startswith("Desligado:")
    assert app.config.automation is False
    assert "automation: false\n" in get_state_path().read_text(encoding="utf-8")
    assert window.statusBar().currentMessage().startswith("Leitura automática de preços desligada")

    window.reading.setChecked(True)
    assert "automation: true\n" in get_state_path().read_text(encoding="utf-8")


def test_a_switch_that_cannot_be_saved_says_so(app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(config: object) -> None:
        raise DataFileWriteError(Path("state.yaml"), "disco cheio")

    monkeypatch.setattr("app.views.window.save_state", fail)
    window = _window(app, FakePrompts())

    window.reading.setChecked(False)

    assert window.statusBar().currentMessage().startswith("A escolha não foi salva para as próximas vezes")


# ---------------------------------------------------------------- a real background thread
def _wait_until(qt: QApplication, done: Callable[[], bool]) -> None:
    """Process Qt's events until ``done`` (at most 10 s)."""
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, "timed out"
        qt.processEvents()
        time.sleep(0.005)


def test_in_a_background_thread_questions_are_asked_in_the_windows_thread(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    readers = _readers(app)
    reading_threads: set[int] = set()
    read = readers["equipamentos"]

    def read_noting_the_thread(name: str) -> Reading:
        reading_threads.add(threading.get_ident())
        return read(name)

    readers["equipamentos"] = read_noting_the_thread
    prompts = FakePrompts(typed={"Machado": 2500})
    window = _window(app, prompts, readers, background=True)

    window.update_prices.click()
    assert window.running is not None and not window.update_prices.isEnabled()
    _wait_until(qt, lambda: window.running is None)

    assert prompts.threads == {threading.get_ident()}
    assert reading_threads and threading.get_ident() not in reading_threads
    assert app.items("ferreiro")["Machado"]["sell_price"] == 2500
    assert _log(window)[-1] == DONE
    assert window.update_prices.isEnabled()


def test_the_bridge_returns_results_and_errors_across_threads(qt: QApplication) -> None:
    bridge = Bridge()
    outcome: dict[str, object] = {}

    def worker() -> None:
        outcome["result"] = bridge.call(lambda a, b: (a + b, threading.get_ident()), 2, 3)
        try:
            bridge.call(lambda: 1 / 0)
        except ZeroDivisionError:
            outcome["error"] = True
        bridge.post(lambda: 1 / 0)  # a failure to show is logged, not raised
        bridge.post(lambda: outcome.__setitem__("posted", threading.get_ident()))  # run in the window's thread

    thread = threading.Thread(target=worker)
    thread.start()
    _wait_until(qt, lambda: "posted" in outcome)
    thread.join()

    assert outcome == {"result": (5, threading.get_ident()), "error": True, "posted": threading.get_ident()}


def test_the_game_is_read_with_the_market_readers_in_the_game_language() -> None:
    readers = window_update.game_readers("fr")
    assert {category: (reader.func, reader.keywords) for category, reader in readers.items()} == {  # type: ignore[attr-defined]
        "equipamentos": (auto.fetch_equipment_price, {"language": "fr"}),
        "recursos": (auto.fetch_resource_price, {"language": "fr"}),
        "consumíveis": (auto.fetch_consumable_price, {"language": "fr"}),
    }


# ---------------------------------------------------------------- the list form
def _list(qt: QApplication) -> PriceListDialog:
    """A price list dialog for two resources, one with a price and one without; another item is
    named Madeira too, so it is shown with its level."""
    return PriceListDialog(
        "Preço de compra",
        "recursos",
        [PriceRequest("Ferro", "Ferro", 1500), PriceRequest("Madeira", "Madeira (nível 20)", None)],
        game_language="pt",
    )


def test_the_list_shows_each_item_with_its_current_price(qt: QApplication) -> None:
    dialog = _list(qt)
    assert dialog.windowTitle() == "Preço de compra — recursos"
    form = dialog.findChild(QFormLayout)
    assert form is not None
    labels = [form.labelForField(edit) for edit in dialog.edits]
    assert [label.text() for label in labels if isinstance(label, QLabel)] == ["[Ferro]", "[Madeira (nível 20)]"]
    assert [edit.placeholderText() for edit in dialog.edits] == ["atual: 1.500", "atual: desconhecido"]


def test_the_list_answers_in_order_and_empty_keeps_the_price(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.edits[0].setText("1.600")

    dialog.save.click()

    assert dialog.answers == [1600, None]
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_closing_the_list_keeps_what_was_typed(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.edits[1].setText("70")
    dialog.reject()  # Esc or the window's button
    assert dialog.answers == [None, 70]


def test_an_invalid_price_keeps_the_list_open(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.show()
    dialog.edits[1].setText("abc")

    dialog.save.click()

    assert dialog.isVisible() and dialog.answers == [None, None]
    assert dialog.error.text().startswith("Preço inválido para [Madeira (nível 20)]:")
    dialog.edits[1].setText("")
    dialog.save.click()
    assert not dialog.isVisible()


def test_a_field_copies_its_name_once_per_turn(qt: QApplication, copied: list[str]) -> None:
    dialog = _list(qt)
    focus_in = QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)

    for edit in (dialog.edits[0], dialog.edits[0], dialog.edits[1]):
        QApplication.sendEvent(edit, focus_in)

    assert copied == ["Ferro", "Madeira"]  # the name the market's search knows
    assert dialog.copied.text() == "[Madeira] copiado para a área de transferência"


def test_enter_goes_to_the_next_price_and_in_the_last_one_saves(qt: QApplication, copied: list[str]) -> None:
    dialog = _list(qt)
    dialog.show()
    dialog.edits[0].setFocus()
    qt.processEvents()

    QTest.keyClicks(dialog.edits[0], "1600")
    QTest.keyClick(dialog.edits[0], Qt.Key.Key_Return)
    qt.processEvents()
    assert dialog.isVisible() and dialog.edits[1].hasFocus()
    QTest.keyClicks(dialog.edits[1], "70")
    QTest.keyClick(dialog.edits[1], Qt.Key.Key_Return)
    qt.processEvents()

    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.answers == [1600, 70]


def test_a_long_list_scrolls(qt: QApplication, copied: list[str]) -> None:
    requests = [PriceRequest(f"Recurso {i:02}", f"Recurso {i:02}", None) for i in range(60)]
    dialog = PriceListDialog("Preço de compra", "recursos", requests, game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll = dialog._scroll
    prices = scroll.widget()
    assert prices is not None
    assert dialog.height() < prices.sizeHint().height()  # not as tall as every price: they scroll
    assert scroll.minimumWidth() >= prices.sizeHint().width()  # only the height scrolls

    dialog.edits[-1].setFocus()
    qt.processEvents()

    assert scroll.verticalScrollBar().value() > 0  # scrolled down to it
    dialog.close()


def test_a_name_that_cannot_be_copied_is_said(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(name: str) -> None:
        raise PyperclipException("sem área de transferência")

    monkeypatch.setattr(clipboard, "copy", fail)
    dialog = _list(qt)

    QApplication.sendEvent(dialog.edits[0], QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))

    assert (
        dialog.error.text() == "Não foi possível copiar o nome para a área de transferência: sem área de transferência"
    )


# ---------------------------------------------------------------- the window's own dialogs
def _answer_next_dialog(act: Callable[[QWidget], None]) -> None:
    """Act on the next modal dialog as soon as it opens."""

    def answer() -> None:
        modal = QApplication.activeModalWidget()
        if modal is None:
            QTimer.singleShot(10, answer)
            return
        act(modal)

    QTimer.singleShot(0, answer)


def _click(text: str) -> Callable[[QWidget], None]:
    """Click the dialog's button labelled ``text``."""

    def click(modal: QWidget) -> None:
        for button in modal.findChildren(QPushButton):
            if button.text().replace("&", "") == text:
                button.click()
                return
        pytest.fail(f"no button {text!r}")

    return click


def _standard(which: QMessageBox.StandardButton) -> Callable[[QWidget], None]:
    """Click one of a message box's standard buttons."""

    def click(modal: QWidget) -> None:
        assert isinstance(modal, QMessageBox)
        button = modal.button(which)
        assert button is not None
        button.click()

    return click


def test_the_default_questions_are_dialogs(app: App, qt: QApplication) -> None:
    window = RankingWindow(app.config)

    texts: list[str] = []

    def read_then_click(modal: QWidget) -> None:
        assert isinstance(modal, QMessageBox)
        texts.append(modal.text())
        _click("Pronto")(modal)

    _answer_next_dialog(read_then_click)
    assert window.ask_market_open("recursos") is True
    assert texts == ["Abra o mercado de recursos no jogo e clique em Pronto."]
    _answer_next_dialog(_click("Parar"))
    assert window.ask_market_open("recursos") is False

    _answer_next_dialog(_standard(QMessageBox.StandardButton.Yes))
    assert window.offer_typing("recursos") is True
    _answer_next_dialog(_standard(QMessageBox.StandardButton.Yes))
    assert window.confirm_unverifiable_focus() is True
    _answer_next_dialog(_standard(QMessageBox.StandardButton.No))
    assert window.confirm_update("Atualizar?") is False

    def fill(modal: QWidget) -> None:
        assert isinstance(modal, PriceListDialog)
        modal.edits[0].setText("42")
        modal.save.click()

    _answer_next_dialog(fill)
    assert window.ask_price_list("Preço de compra", "recursos", [PriceRequest("Ferro", "Ferro", None)]) == [42]


def test_the_start_asks_and_says_in_dialogs(app: App, qt: QApplication) -> None:
    window = RankingWindow(app.config)
    texts: list[str] = []

    def read_then(which: QMessageBox.StandardButton) -> Callable[[QWidget], None]:
        def act(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            texts.append(modal.text())
            _standard(which)(modal)

        return act

    _answer_next_dialog(read_then(QMessageBox.StandardButton.Yes))
    assert window.confirm_conversion("Os preços agora são guardados pelo código.") is True
    _answer_next_dialog(read_then(QMessageBox.StandardButton.No))
    assert window.confirm_conversion("Os preços agora são guardados pelo código.") is False
    _answer_next_dialog(read_then(QMessageBox.StandardButton.Ok))
    window.conversion_failed("Nenhum preço foi convertido.")

    assert texts == [
        "Os preços agora são guardados pelo código.\n\nConverter os preços agora?",
        "Os preços agora são guardados pelo código.\n\nConverter os preços agora?",
        "Nenhum preço foi convertido.",
    ]


def test_every_text_of_an_update_is_translated(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch, notifications: list[dict[str, Any]]
) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)  # every notification, too
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100}  # Madeira not read: offered to type
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions), typed={"Madeira": 50})
    window = _window(app, prompts)

    window.update_prices.click()
    app.market.prices["Madeira"] = 40
    app.clock.advance(hours=13)  # every price old again, and every one read: the update's end is notified
    window.update_prices.click()

    # The label of each price list (the window's questions get the market as the files name it)
    asked = [str(question[1]) for question in prompts.asked if question[0] == "list"]
    texts = [
        *questions,
        *_log(window),
        window.statusBar().currentMessage(),
        *asked,
        *(f"{n['title']}\n{n['message']}" for n in notifications),
    ]
    assert len(notifications) == 4  # after each market: the next one, prices to type, the end
    # Item names come from the game: not marked
    assert untranslated("\n".join(texts), "Espada", "Machado") == []
