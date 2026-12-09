"""The steps of the three price updates (app/controllers/updates.py), driven without the terminal, as
the window calls them. The terminal's wording of the same steps is tested through main.py in test_flows.py."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from flow_harness import FakeDesktop

from app.controllers import updates
from app.controllers.refresh import OPTION5_POLICY, Event, PriceRequest, RefreshIO, StepEnded
from app.controllers.updates import (
    Notification,
    Stage,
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
from app.services.market_reading import NOT_FOUND, Reading, price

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
        self, market: dict[str, int | Reading], *, accept_manual: bool = True, typed: Iterable[int | None] = ()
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
def test_the_e_mail_goes_after_more_than_20_readings(data: Profession, count: int, sent: bool) -> None:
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
        notification=NOTE,
    )

    assert (NOTE in fake.steps) is sent


def test_no_e_mail_when_nothing_was_really_read(data: Profession) -> None:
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
        notification=NOTE,
    )

    assert NOTE not in fake.steps and "unavailable" in fake.steps


def test_no_e_mail_without_a_notification(data: Profession) -> None:
    market = _many(updates.NOTIFY_AFTER_READS + 1)
    fake = FakeUpdateIO(market)
    update_market(data.resources, "recursos", market, label="L", policy=OPTION5_POLICY, blacklist=[], io=fake.io())
    assert not [step for step in fake.steps if isinstance(step, Notification)]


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


def test_option1_e_mails_name_the_profession_and_the_levels(data: Profession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)
    fake = FakeUpdateIO({"Machado": 700, "Madeira": 60})

    update_profits(data, ["Machado"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), levels=(1, 50))

    assert [step for step in fake.steps if isinstance(step, Notification)] == [
        Notification(
            subject="[Dofus Profits] Preços de equipamentos craftáveis de ferreiro extraídos com sucesso",
            text="Os preços dos equipamentos craftáveis de ferreiro dos níveis 1-50 foram extraídos com sucesso.",
        ),
        Notification(
            subject="[Dofus Profits] Preços de recursos de ferreiro extraídos com sucesso",
            text="Os preços dos recursos de ferreiro dos níveis 1-50 foram extraídos com sucesso.",
        ),
    ]


def test_option1_items_chosen_by_name_have_no_levels_in_the_e_mail(
    data: Profession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "NOTIFY_AFTER_READS", 0)
    fake = FakeUpdateIO({"Machado": 700, "Madeira": 60})

    update_profits(data, ["Machado"], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    first = next(step for step in fake.steps if isinstance(step, Notification))
    assert first.text == "Os preços dos equipamentos craftáveis de ferreiro foram extraídos com sucesso."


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
