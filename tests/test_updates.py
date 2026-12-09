"""The steps of the three price updates (app/controllers/updates.py), driven without the terminal, as
the window calls them. The terminal's wording of the same steps is tested through main.py in test_flows.py."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from flow_harness import FakeDesktop

from app.controllers import updates
from app.controllers.refresh import OPTION5_POLICY, Event, PriceRequest, RefreshIO, StepEnded
from app.controllers.updates import (
    Notification,
    Stage,
    StoppedByPlayer,
    UpdateIO,
    update_items,
    update_market,
    update_profits,
    update_resources,
)
from app.models import catalogue, clock
from app.models.config import Thresholds
from app.models.io_utils import save_data
from app.models.price_book import PriceBook
from app.models.profession import Profession
from app.services import automation
from app.services.automation import AutomationAborted, StopCause
from app.services.market_reading import NOT_FOUND, SUSPICIOUS, Reading, price

NOW = datetime(2026, 12, 8, 12, 0, 0)
THRESHOLDS = Thresholds(item_update_hours=2, resource_update_hours=2, api_update_hours=24)
NO_BLACKLISTS: dict[str, list[str]] = {"equipamentos": [], "recursos": [], "consumíveis": []}
CATALOGUE = {"equipamentos": {"Espada", "Machado"}, "recursos": {"Ferro", "Madeira"}, "consumíveis": {"Pão"}}


@pytest.fixture(autouse=True)
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs at the same instant, with a fixed catalogue."""
    monkeypatch.setattr(clock, "now", lambda: NOW)
    monkeypatch.setattr(catalogue, "names_by_market", lambda: {m: set(n) for m, n in CATALOGUE.items()})


def _ago(hours: float) -> str:
    """The ISO time ``hours`` before the tests' instant."""
    return (NOW - timedelta(hours=hours)).isoformat()


@pytest.fixture
def data(tmp_path: Path) -> Profession:
    """ferreiro with one recent item price and one recent resource price."""
    save_data({"Espada": {"sell_price": 900, "time_updated": _ago(1)}}, tmp_path / "ferreiro.json")
    save_data({"Ferro": {"price": 100, "time_updated": _ago(1)}}, tmp_path / "recursos.json")
    recipes = {name: {"recipe": {"Ferro": 2, "Madeira": 1}} for name in ("Espada", "Machado", "Pão")}
    return Profession(
        name="ferreiro",
        items=PriceBook.items(tmp_path / "ferreiro.json"),
        recipes=recipes,  # type: ignore[arg-type]  # RecipeEntry is a TypedDict; this is its shape
        resources=PriceBook.resources(tmp_path / "recursos.json"),
        recipes_path=tmp_path / "recipes.json",
    )


class FakeUpdateIO:
    """An interface that answers from lists and records every step, in order."""

    def __init__(
        self,
        market: Mapping[str, int | Reading | Exception],
        *,
        accept_manual: bool = True,
        typed: Iterable[int | None] = (),
    ) -> None:
        self.market = market
        self.accept_manual = accept_manual
        self.typed: Iterator[int | None] = iter(typed)
        self.desktop = FakeDesktop()
        self.steps: list[object] = []  # ("market", c), ("read", c, name), ("offer", c), ("typed", name), Stage...
        self.events: list[Event] = []

    def _reader(self, category: str) -> object:
        """A reader for ``category`` that records each name read."""

        def read(name: str) -> Reading:
            automation.checkpoint()  # like app/services/auto.py: only inside a checked session
            self.steps.append(("read", category, name))
            value = self.market.get(name, NOT_FOUND)
            if isinstance(value, Exception):
                raise value  # the reading stops at this name
            return value if isinstance(value, Reading) else price(value)

        return read

    def _ask(self, label: str, requests: Sequence[PriceRequest]) -> Iterator[int | None]:
        """Answer a price list from the typed answers, recording each name."""
        for request in requests:
            self.steps.append(("typed", request.name))
            yield next(self.typed)

    def _refresh(self, category: str) -> RefreshIO:
        """The reading loop's side of these fakes for one market."""
        return RefreshIO(
            copy=lambda name: None,
            ask_prices=self._ask,
            progress=self.events.append,
            read_price=self._reader(category),  # type: ignore[arg-type]
            session=lambda: automation.session(self.desktop, lambda: True),
            report_unavailable=lambda error: self.steps.append("unavailable"),
        )

    def _offer(self, category: str) -> bool:
        """Record the offer to type the prices not read, and answer it."""
        self.steps.append(("offer", category))
        return self.accept_manual

    def io(self) -> UpdateIO:
        """These fakes as the update's ``UpdateIO``."""
        return UpdateIO(
            refresh=self._refresh,
            go_to_market=lambda category: self.steps.append(("market", category)),
            offer_manual_entry=self._offer,
            notify=self.steps.append,
            stage=self.steps.append,
        )


# ---------------------------------------------------------------- one market
def test_a_market_is_opened_read_and_then_offered_for_typing(data: Profession) -> None:
    fake = FakeUpdateIO({"Ferro": 110}, typed=[40])  # Madeira cannot be read

    report = update_market(
        data.resources,
        "recursos",
        ["Madeira", "Ferro"],
        label="Preço de compra",
        policy=OPTION5_POLICY,
        blacklist=[],
        io=fake.io(),
    )

    assert fake.steps == [
        ("market", "recursos"),
        ("read", "recursos", "Ferro"),
        ("read", "recursos", "Madeira"),
        ("offer", "recursos"),  # only once the whole market is read
        ("typed", "Madeira"),
    ]
    assert (data.resources.price("Ferro"), data.resources.price("Madeira")) == (110, 40)
    assert report.not_found == ["Madeira"] and report.manual == ["Madeira"]
    assert fake.events[-1] == StepEnded()  # the typing step ends like a reading step


def test_declining_to_type_keeps_the_stored_price(data: Profession) -> None:
    fake = FakeUpdateIO({}, accept_manual=False)  # nothing can be read; any typing would fail

    update_market(data.resources, "recursos", ["Ferro"], label="L", policy=OPTION5_POLICY, blacklist=[], io=fake.io())

    assert fake.steps[-1] == ("offer", "recursos")
    assert data.resources.price("Ferro") == 100


def test_nothing_is_offered_when_every_price_was_read(data: Profession) -> None:
    fake = FakeUpdateIO({"Ferro": 110})
    update_market(data.resources, "recursos", ["Ferro"], label="L", policy=OPTION5_POLICY, blacklist=[], io=fake.io())
    assert ("offer", "recursos") not in fake.steps


# ---------------------------------------------------------------- the notification after a long run
NOTE = Notification(subject="assunto", text="texto")


def _many(count: int) -> dict[str, int | Reading]:
    """``count`` resources with prices, to pass the notification threshold."""
    return {f"Recurso {i:02}": 10 + i for i in range(count)}


@pytest.mark.parametrize("count, sent", [(updates.NOTIFY_AFTER_READS, False), (updates.NOTIFY_AFTER_READS + 1, True)])
def test_the_notification_goes_after_more_than_20_readings(data: Profession, count: int, sent: bool) -> None:
    market = _many(count)
    fake = FakeUpdateIO(market)

    update_market(
        data.resources,
        "recursos",
        market,
        label="L",
        policy=OPTION5_POLICY,
        blacklist=[],
        io=fake.io(),
        notification=lambda report: NOTE,
    )

    assert (NOTE in fake.steps) is sent


def test_no_notification_when_nothing_was_really_read(data: Profession) -> None:
    market = _many(updates.NOTIFY_AFTER_READS + 1)
    fake = FakeUpdateIO(market, accept_manual=False)
    fake.desktop.problem_list = ["sem Tesseract"]  # automation unavailable: every name goes to typing

    update_market(
        data.resources,
        "recursos",
        market,
        label="L",
        policy=OPTION5_POLICY,
        blacklist=[],
        io=fake.io(),
        notification=lambda report: NOTE,
    )

    assert NOTE not in fake.steps and "unavailable" in fake.steps


def test_no_notification_without_a_builder(data: Profession) -> None:
    market = _many(updates.NOTIFY_AFTER_READS + 1)
    fake = FakeUpdateIO(market)
    update_market(data.resources, "recursos", market, label="L", policy=OPTION5_POLICY, blacklist=[], io=fake.io())
    assert not [step for step in fake.steps if isinstance(step, Notification)]


@pytest.fixture
def notify_every_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    """A notification after every market where something was read, to see what each one says."""
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)


def _notifications(fake: FakeUpdateIO) -> list[Notification]:
    """The notifications sent, in order."""
    return [step for step in fake.steps if isinstance(step, Notification)]


@pytest.mark.usefixtures("notify_every_reading")
def test_the_notification_says_when_the_next_market_waits_for_the_player(data: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 5000, "Madeira": 50})

    update_profits(
        data, ["Espada", "Machado"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), levels=(1, 50)
    )

    first = _notifications(fake)[0]
    assert first == Notification(
        subject="Ferreiro: equipamentos craftáveis lidos, aguardando você",
        text="Equipamentos craftáveis de ferreiro dos níveis 1-50: 1 preço lido, 1 recente mantido.\n"
        "Aguardando você para abrir o mercado de recursos no jogo.",
        waiting=True,
    )


@pytest.mark.usefixtures("notify_every_reading")
def test_the_last_notification_names_the_most_profitable_items(data: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 5000, "Madeira": 50})

    update_profits(data, ["Espada", "Machado"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    # Espada: 900 - 18 tax - 250 cost = 632 (ROI 253 %); Machado: 5000 - 100 - 250 = 4650 (ROI 1860 %)
    assert _notifications(fake)[-1] == Notification(
        subject="Ferreiro: atualização concluída",
        text="Recursos de ferreiro: 1 preço lido, 1 recente mantido.\n"
        "Mais lucrativos:\n"
        "• Machado: 4.650 de lucro (ROI 1860 %)\n"
        "• Espada: 632 de lucro (ROI 253 %)",
    )


@pytest.mark.usefixtures("notify_every_reading")
def test_the_notification_says_when_prices_wait_to_be_typed(data: Profession) -> None:
    fake = FakeUpdateIO({"Espada": 950, "Madeira": 50}, accept_manual=False)  # Machado cannot be read
    stale = Thresholds(item_update_hours=0, resource_update_hours=2, api_update_hours=24)

    update_profits(data, ["Espada", "Machado"], thresholds=stale, blacklists=NO_BLACKLISTS, io=fake.io())

    first = _notifications(fake)[0]
    assert first.text == (
        "Equipamentos craftáveis de ferreiro: 1 preço lido, 1 não lido.\nAguardando você para digitar 1 preço."
    )
    assert first.waiting


@pytest.mark.usefixtures("notify_every_reading")
def test_the_notification_counts_suspicious_readings(data: Profession) -> None:
    fake = FakeUpdateIO({"Espada": 950, "Machado": SUSPICIOUS, "Madeira": 50})
    stale = Thresholds(item_update_hours=0, resource_update_hours=2, api_update_hours=24)

    update_profits(data, ["Espada", "Machado"], thresholds=stale, blacklists=NO_BLACKLISTS, io=fake.io())

    first, last = _notifications(fake)
    assert first.text.splitlines()[0] == "Equipamentos craftáveis de ferreiro: 1 preço lido, 1 suspeito."
    assert last.text.splitlines()[-1] == "1 item com cálculo incompleto."  # Machado's price is not trusted


@pytest.mark.usefixtures("notify_every_reading")
def test_the_last_notification_says_when_nothing_is_profitable(data: Profession) -> None:
    fake = FakeUpdateIO({"Espada": 100, "Madeira": 50}, accept_manual=False)  # Machado cannot be read
    stale = Thresholds(item_update_hours=0, resource_update_hours=2, api_update_hours=24)

    update_profits(data, ["Espada", "Machado"], thresholds=stale, blacklists=NO_BLACKLISTS, io=fake.io())

    last = _notifications(fake)[-1]
    assert last.text.splitlines()[1:] == [
        "Nenhum item dá lucro com os preços atuais.",
        "1 item com cálculo incompleto.",
    ]
    assert not last.waiting


# ---------------------------------------------------------------- the price update
def test_option1_reads_the_items_then_their_ingredients_keeping_recent_prices(data: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 700, "Pão": 15, "Madeira": 60})

    update_profits(data, ["Espada", "Machado", "Pão"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert fake.steps == [
        Stage.ITEMS,
        ("market", "equipamentos"),
        ("read", "equipamentos", "Machado"),  # Espada and Ferro are recent: kept
        ("market", "consumíveis"),  # no resource is an item here: that market is skipped
        ("read", "consumíveis", "Pão"),
        Stage.INGREDIENTS,
        ("market", "recursos"),
        ("read", "recursos", "Madeira"),
    ]
    assert (data.items.price("Espada"), data.items.price("Machado"), data.resources.price("Madeira")) == (900, 700, 60)


def test_option1_notifications_name_the_profession_and_the_levels(
    data: Profession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)
    fake = FakeUpdateIO({"Machado": 700, "Madeira": 60})

    update_profits(data, ["Machado"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), levels=(1, 50))

    assert [step for step in fake.steps if isinstance(step, Notification)] == [
        Notification(
            subject="Ferreiro: equipamentos craftáveis lidos, aguardando você",
            text="Equipamentos craftáveis de ferreiro dos níveis 1-50: 1 preço lido.\n"
            "Aguardando você para abrir o mercado de recursos no jogo.",
            waiting=True,
        ),
        # Machado: 700 - 14 tax - 260 cost = 426 (ROI 164 %)
        Notification(
            subject="Ferreiro: atualização concluída",
            text="Recursos de ferreiro dos níveis 1-50: 1 preço lido, 1 recente mantido.\n"
            "Mais lucrativos:\n"
            "• Machado: 426 de lucro (ROI 164 %)",
        ),
    ]


def test_option1_items_chosen_by_name_have_no_levels_in_the_notification(
    data: Profession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)
    fake = FakeUpdateIO({"Machado": 700, "Madeira": 60})

    update_profits(data, ["Machado"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    first = next(step for step in fake.steps if isinstance(step, Notification))
    assert first.text.splitlines()[0] == "Equipamentos craftáveis de ferreiro: 1 preço lido."


# ---------------------------------------------------------------- rereading items and resources
def test_option4_reads_each_item_again_in_one_market_and_never_e_mails(
    data: Profession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)
    fake = FakeUpdateIO({"Espada": 950, "Pão": 15})

    update_items(data, ["Pão", "Espada"], blacklists=NO_BLACKLISTS, io=fake.io())

    assert fake.steps == [
        ("market", "consumíveis"),  # in the order the names were given
        ("read", "consumíveis", "Pão"),
        ("market", "equipamentos"),
        ("read", "equipamentos", "Espada"),  # recent, read again
    ]
    assert data.items.price("Espada") == 950


def test_option5_reads_the_resources_again_in_the_resources_market(data: Profession) -> None:
    fake = FakeUpdateIO({"Ferro": 130})

    update_resources(data.resources, ["Ferro"], blacklist=[], io=fake.io())

    assert fake.steps == [("market", "recursos"), ("read", "recursos", "Ferro")]  # recent, read again
    assert data.resources.price("Ferro") == 130


# ---------------------------------------------------------------- a reading that stops while the player may be away
FOCUS_LOST = AutomationAborted("a janela do Dofus perdeu o foco", StopCause.FOCUS_LOST)


def _read_ferro_then(stop: Exception) -> FakeUpdateIO:
    """An update whose reading saves Ferro's price, then stops at Madeira with ``stop``."""
    return FakeUpdateIO({"Ferro": 110, "Madeira": stop})


def _reread(fake: FakeUpdateIO, data: Profession) -> None:
    """Read Ferro and Madeira again, in that order."""
    update_resources(data.resources, ["Ferro", "Madeira"], blacklist=[], io=fake.io())


def test_a_reading_that_loses_the_focus_is_notified_and_still_stops(data: Profession) -> None:
    fake = _read_ferro_then(FOCUS_LOST)

    with pytest.raises(AutomationAborted):
        _reread(fake, data)

    assert _notifications(fake) == [
        Notification(
            subject="Leitura de preços interrompida",
            text="A leitura do mercado de recursos parou: a janela do Dofus perdeu o foco. "
            "Outra janela pode ter ficado na frente do jogo.\n"
            "Preços lidos e salvos antes da parada: 1.\n"
            "Volte ao computador para continuar.",
            waiting=True,
        )
    ]
    assert data.resources.price("Ferro") == 110  # saved before the stop


@pytest.mark.parametrize(
    "stop",
    [
        AutomationAborted("tecla F8 pressionada", StopCause.ABORT_KEY),
        AutomationAborted("mouse no canto superior esquerdo da tela", StopCause.CORNER),
        StoppedByPlayer(),
    ],
    ids=["abort-key", "corner", "parar"],
)
def test_a_stop_of_the_players_own_is_not_notified(data: Profession, stop: Exception) -> None:
    fake = _read_ferro_then(stop)

    with pytest.raises(type(stop)):
        _reread(fake, data)

    assert _notifications(fake) == []


def test_a_reading_stopped_by_an_error_is_notified_without_the_errors_text(data: Profession) -> None:
    fake = _read_ferro_then(OSError("/home/jogador/.config: permissão negada"))

    with pytest.raises(OSError, match="permissão negada"):
        _reread(fake, data)

    (stopped,) = _notifications(fake)
    assert "um erro inesperado (veja a mensagem no computador)" in stopped.text
    assert "/home/jogador" not in stopped.text and "permissão" not in stopped.text  # paths stay on the computer
    assert stopped.waiting


def test_a_failed_notification_does_not_hide_why_the_reading_stopped(data: Profession) -> None:
    fake = _read_ferro_then(FOCUS_LOST)
    io = fake.io()

    def broken(notification: Notification) -> None:
        raise RuntimeError("the notifier broke")

    with pytest.raises(AutomationAborted, match="perdeu o foco"):
        update_resources(data.resources, ["Ferro", "Madeira"], blacklist=[], io=replace(io, notify=broken))
