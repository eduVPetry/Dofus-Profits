"""The steps of the three price updates (app/controllers/updates.py), driven without Qt, as the
window calls them."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeDesktop

from app.controllers import updates
from app.controllers.refresh import Event, PriceRequest, RefreshIO, RefreshReport
from app.controllers.updates import (
    Notification,
    Stage,
    StoppedByPlayer,
    UpdateIO,
    typed_by_hand,
    update_market,
    update_profits,
    update_resources,
)
from app.models import clock
from app.models.config import NotificationOptions, ReadingOptions, Thresholds
from app.models.dofus_types import MARKETS, GameItem, IdRecipeEntry, ItemId
from app.models.game_items import GameItems
from app.models.io_utils import save_by_id
from app.models.path_utils import get_game_recipes_path
from app.models.price_book import PriceBook
from app.models.profession import AllProfessions, Profession
from app.services import auto, automation
from app.services.automation import AutomationAborted, StopCause
from app.services.market_reading import NOT_FOUND, SUSPICIOUS, Outcome, Reading, price

NOW = datetime(2026, 12, 8, 12, 0, 0)
THRESHOLDS = Thresholds(item_update_hours=2, resource_update_hours=2, api_update_hours=24)
NO_BLACKLISTS: dict[str, list[str]] = {market: [] for market in MARKETS}
OLDER_THAN_FERRO = 1  # hours: the fixture's Ferro, saved an hour ago, is read again

# The items' ids in the game
ESPADA, MACHADO, PAO, ARCO, FERRO, MADEIRA, RUNA = 1, 2, 3, 4, 11, 12, 13
MANY = 100  # the first of many resources, "Recurso 00" onwards
ITEMS: dict[ItemId, GameItem] = {
    ESPADA: {"name": "Espada", "market": "equipment", "level": 10},
    MACHADO: {"name": "Machado", "market": "equipment", "level": 20},
    PAO: {"name": "Pão", "market": "consumables", "level": 1},
    ARCO: {"name": "Arco", "market": "equipment", "level": 30},
    FERRO: {"name": "Ferro", "market": "resources", "level": 1},
    MADEIRA: {"name": "Madeira", "market": "resources", "level": 1},
    RUNA: {"name": "Runa Pa", "market": "runes", "level": 1},
    **{MANY + i: {"name": f"Recurso {i:02}", "market": "resources"} for i in range(50)},
}
CATALOGUE = GameItems(ITEMS)


@pytest.fixture(autouse=True)
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs at the same instant."""
    monkeypatch.setattr(clock, "now", lambda: NOW)


def _ago(hours: float) -> str:
    """The ISO time ``hours`` before the tests' instant."""
    return (NOW - timedelta(hours=hours)).isoformat()


@pytest.fixture
def data(tmp_path: Path) -> Profession:
    """The smith, with one recent item price and one recent resource price."""
    save_by_id({ESPADA: {"sell_price": 900, "time_updated": _ago(1)}}, tmp_path / "smith.json")
    save_by_id({FERRO: {"price": 100, "time_updated": _ago(1)}}, tmp_path / "resources.json")
    recipes: dict[ItemId, IdRecipeEntry] = {item: {"recipe": {FERRO: 2, MADEIRA: 1}} for item in (ESPADA, MACHADO, PAO)}
    return Profession(
        name="smith",
        items=PriceBook.items(tmp_path / "smith.json"),
        recipes=recipes,
        resources=PriceBook.resources(tmp_path / "resources.json"),
        catalogue=CATALOGUE,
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

    def _ask(self, label: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Answer a price list from the typed answers, recording each name."""
        answers = []
        for request in requests:
            self.steps.append(("typed", request.name))
            answers.append(next(self.typed))
        return answers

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
        "resources",
        [MADEIRA, FERRO],
        catalogue=CATALOGUE,
        label="Buy price",
        max_age_hours=OLDER_THAN_FERRO,
        blacklist=[],
        io=fake.io(),
    )

    assert fake.steps == [
        ("market", "resources"),
        ("read", "resources", "Ferro"),
        ("read", "resources", "Madeira"),
        ("offer", "resources"),  # only once the whole market is read
        ("typed", "Madeira"),
    ]
    assert (data.resources.price(FERRO), data.resources.price(MADEIRA)) == (110, 40)
    assert report.not_found == [MADEIRA] and report.manual == [MADEIRA]


def test_declining_to_type_keeps_the_stored_price(data: Profession) -> None:
    fake = FakeUpdateIO({}, accept_manual=False)  # nothing can be read; any typing would fail

    _read_resources(data, [FERRO], fake)

    assert fake.steps[-1] == ("offer", "resources")
    assert data.resources.price(FERRO) == 100


def test_nothing_is_offered_when_every_price_was_read(data: Profession) -> None:
    fake = FakeUpdateIO({"Ferro": 110})
    _read_resources(data, [FERRO], fake)
    assert ("offer", "resources") not in fake.steps


# ---------------------------------------------------------------- prices typed by hand
def test_items_of_a_blacklisted_name_or_of_a_name_shared_in_their_market_are_typed() -> None:
    catalogue = GameItems(
        {
            1: {"name": "Gultar", "market": "equipment", "level": 30},
            2: {"name": "Gultar", "market": "equipment", "level": 60},  # the market's search shows either
            3: {"name": "Pá", "market": "equipment"},
            4: {"name": "Pá", "market": "resources"},  # each market's search shows its own
            5: {"name": "Espada", "market": "equipment"},
            6: {"name": "Machado", "market": "equipment"},
        }
    )

    assert typed_by_hand(catalogue, [1, 2, 3, 4, 5, 6], ["Machado"]) == {1, 2, 6}
    assert typed_by_hand(catalogue, [1, 3], []) == {1}  # only the items given


def test_a_shared_name_is_typed_without_reading_the_market(data: Profession) -> None:
    catalogue = GameItems({**ITEMS, 13: {"name": "Ferro", "market": "resources", "level": 50}})
    fake = FakeUpdateIO({"Ferro": 110, "Madeira": 60}, typed=[120])

    update_resources(
        data.resources,
        [FERRO, MADEIRA],
        catalogue=catalogue,
        blacklists=NO_BLACKLISTS,
        io=fake.io(),
        max_age_hours=OLDER_THAN_FERRO,
    )

    assert fake.steps == [("market", "resources"), ("typed", "Ferro"), ("read", "resources", "Madeira")]
    assert (data.resources.price(FERRO), data.resources.price(MADEIRA)) == (120, 60)


# ---------------------------------------------------------------- the notification after a long run
NOTE = Notification(subject="assunto", text="text")


def _many(count: int) -> dict[str, int | Reading]:
    """``count`` resources with prices in the market, to pass the notification threshold."""
    return {f"Recurso {i:02}": 10 + i for i in range(count)}


def _ids(market: Mapping[str, object]) -> list[ItemId]:
    """The resources of the market, by id."""
    return [item for name in market for item in CATALOGUE.ids_named(name)]


def _read_resources(
    data: Profession, items: list[ItemId], fake: FakeUpdateIO, notification: updates.NotificationFor | None = None
) -> RefreshReport:
    """Read the resources' prices in their market, Ferro's too."""
    return update_market(
        data.resources,
        "resources",
        items,
        catalogue=CATALOGUE,
        label="L",
        max_age_hours=OLDER_THAN_FERRO,
        blacklist=[],
        io=fake.io(),
        notification=notification,
    )


@pytest.mark.parametrize(
    "count, sent", [(NotificationOptions().after_reads, False), (NotificationOptions().after_reads + 1, True)]
)
def test_the_notification_goes_after_more_than_20_readings_by_default(data: Profession, count: int, sent: bool) -> None:
    market = _many(count)
    fake = FakeUpdateIO(market)

    _read_resources(data, _ids(market), fake, notification=lambda report: NOTE)

    assert (NOTE in fake.steps) is sent


def test_no_notification_when_nothing_was_really_read(data: Profession) -> None:
    market = _many(NotificationOptions().after_reads + 1)
    fake = FakeUpdateIO(market, accept_manual=False)
    fake.desktop.problem_list = ["sem Tesseract"]  # automation unavailable: every name goes to typing

    _read_resources(data, _ids(market), fake, notification=lambda report: NOTE)

    assert NOTE not in fake.steps and "unavailable" in fake.steps


def test_no_notification_without_a_builder(data: Profession) -> None:
    market = _many(NotificationOptions().after_reads + 1)
    fake = FakeUpdateIO(market)
    _read_resources(data, _ids(market), fake)
    assert not [step for step in fake.steps if isinstance(step, Notification)]


# A notification after every market where something was read, to see what each one says
EVERY_READING = NotificationOptions(after_reads=0)


def _notifications(fake: FakeUpdateIO) -> list[Notification]:
    """The notifications sent, in order."""
    return [step for step in fake.steps if isinstance(step, Notification)]


def test_the_notification_says_when_the_next_market_waits_for_the_player(data: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 5000, "Madeira": 50})

    update_profits(
        data,
        [ESPADA, MACHADO],
        thresholds=THRESHOLDS,
        blacklists=NO_BLACKLISTS,
        io=fake.io(),
        options=EVERY_READING,
        levels=(1, 50),
    )

    first = _notifications(fake)[0]
    assert first == Notification(
        subject="Smith: craftable equipment read, waiting for you",
        text="Craftable equipment (smith, levels 1-50): 1 price read, 1 recent one kept.\n"
        "Waiting for you to open the resources market in the game.",
        waiting=True,
    )


def test_the_last_notification_names_the_most_profitable_items(data: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 5000, "Madeira": 50})

    update_profits(
        data, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), options=EVERY_READING
    )

    # Espada: 900 - 18 tax - 250 cost = 632 (ROI 253 %); Machado: 5000 - 100 - 250 = 4650 (ROI 1.860 %)
    assert _notifications(fake)[-1] == Notification(
        subject="Smith: update finished",
        text="Resources (smith): 1 price read, 1 recent one kept.\n"
        "Most profitable:\n"
        "• Machado: 4,650\u00a0₭ profit (ROI 1,860%)\n"
        "• Espada: 632\u00a0₭ profit (ROI 253%)",
    )


def test_the_notification_says_when_prices_wait_to_be_typed(data: Profession) -> None:
    fake = FakeUpdateIO({"Espada": 950, "Madeira": 50}, accept_manual=False)  # Machado cannot be read
    stale = Thresholds(item_update_hours=0, resource_update_hours=2, api_update_hours=24)

    update_profits(
        data, [ESPADA, MACHADO], thresholds=stale, blacklists=NO_BLACKLISTS, io=fake.io(), options=EVERY_READING
    )

    first = _notifications(fake)[0]
    assert first.text == ("Craftable equipment (smith): 1 price read, 1 not read.\nWaiting for you to type 1 price.")
    assert first.waiting


def test_the_notification_counts_suspicious_readings(data: Profession) -> None:
    fake = FakeUpdateIO({"Espada": 950, "Machado": SUSPICIOUS, "Madeira": 50})
    stale = Thresholds(item_update_hours=0, resource_update_hours=2, api_update_hours=24)

    update_profits(
        data, [ESPADA, MACHADO], thresholds=stale, blacklists=NO_BLACKLISTS, io=fake.io(), options=EVERY_READING
    )

    first, last = _notifications(fake)
    assert first.text.splitlines()[0] == "Craftable equipment (smith): 1 price read, 1 suspicious."
    assert last.text.splitlines()[-1] == "1 item with an incomplete calculation."  # Machado's price is not trusted


def test_the_last_notification_says_when_nothing_is_profitable(data: Profession) -> None:
    fake = FakeUpdateIO({"Espada": 100, "Madeira": 50}, accept_manual=False)  # Machado cannot be read
    stale = Thresholds(item_update_hours=0, resource_update_hours=2, api_update_hours=24)

    update_profits(
        data, [ESPADA, MACHADO], thresholds=stale, blacklists=NO_BLACKLISTS, io=fake.io(), options=EVERY_READING
    )

    last = _notifications(fake)[-1]
    assert last.text.splitlines()[1:] == [
        "No item makes a profit at the current prices.",
        "1 item with an incomplete calculation.",
    ]
    assert not last.waiting


@pytest.mark.parametrize(
    "count, named",
    [
        (1, ["• Machado: 4,650\u00a0₭ profit (ROI 1,860%)"]),
        (3, ["• Machado: 4,650\u00a0₭ profit (ROI 1,860%)", "• Espada: 632\u00a0₭ profit (ROI 253%)"]),
    ],
)
def test_the_last_notification_names_as_many_items_as_asked(data: Profession, count: int, named: list[str]) -> None:
    fake = FakeUpdateIO({"Machado": 5000, "Madeira": 50})
    options = NotificationOptions(after_reads=0, best_items=count)

    update_profits(
        data, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), options=options
    )

    assert _notifications(fake)[-1].text.splitlines()[2:] == named


# ---------------------------------------------------------------- the price update
def test_option1_reads_the_items_then_their_ingredients_keeping_recent_prices(data: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 700, "Pão": 15, "Madeira": 60})

    update_profits(data, [ESPADA, MACHADO, PAO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert fake.steps == [
        Stage.ITEMS,
        ("market", "equipment"),
        ("read", "equipment", "Machado"),  # Espada and Ferro are recent: kept
        ("market", "consumables"),  # no resource is an item here: that market is skipped
        ("read", "consumables", "Pão"),
        Stage.INGREDIENTS,
        ("market", "resources"),
        ("read", "resources", "Madeira"),
    ]
    assert (data.items.price(ESPADA), data.items.price(MACHADO), data.resources.price(MADEIRA)) == (900, 700, 60)


def test_option1_notifications_name_the_profession_and_the_levels(
    data: Profession,
) -> None:
    fake = FakeUpdateIO({"Machado": 700, "Madeira": 60})

    update_profits(
        data,
        [MACHADO],
        thresholds=THRESHOLDS,
        blacklists=NO_BLACKLISTS,
        io=fake.io(),
        options=EVERY_READING,
        levels=(1, 50),
    )

    assert [step for step in fake.steps if isinstance(step, Notification)] == [
        Notification(
            subject="Smith: craftable equipment read, waiting for you",
            text="Craftable equipment (smith, levels 1-50): 1 price read.\n"
            "Waiting for you to open the resources market in the game.",
            waiting=True,
        ),
        # Machado: 700 - 14 tax - 260 cost = 426 (ROI 164 %)
        Notification(
            subject="Smith: update finished",
            text="Resources (smith, levels 1-50): 1 price read, 1 recent one kept.\n"
            "Most profitable:\n"
            "• Machado: 426\u00a0₭ profit (ROI 164%)",
        ),
    ]


def test_option1_items_chosen_by_name_have_no_levels_in_the_notification(
    data: Profession,
) -> None:
    fake = FakeUpdateIO({"Machado": 700, "Madeira": 60})

    update_profits(
        data, [MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), options=EVERY_READING
    )

    first = next(step for step in fake.steps if isinstance(step, Notification))
    assert first.text.splitlines()[0] == "Craftable equipment (smith): 1 price read."


# ---------------------------------------------------------------- items whose recipe holds another item
def _trophies(folder: Path) -> Profession:
    """A profession whose items need one another, as trophies do: a Machado needs an Espada, an Arco a
    Machado. Its prices are those of the files in ``folder``, if any."""
    recipes: dict[ItemId, IdRecipeEntry] = {
        ESPADA: {"recipe": {FERRO: 2}},
        MACHADO: {"recipe": {ESPADA: 1, MADEIRA: 1}},
        ARCO: {"recipe": {MACHADO: 1, FERRO: 1}},
    }
    return Profession(
        name="artificer",
        items=PriceBook.items(folder / "artificer.json"),
        recipes=recipes,
        resources=PriceBook.resources(folder / "resources.json"),
        catalogue=CATALOGUE,
    )


@pytest.fixture
def trophies(tmp_path: Path) -> Profession:
    """The trophy-like profession, with no price stored yet."""
    return _trophies(tmp_path)


TROPHY_MARKET: dict[str, int | Reading] = {"Espada": 300, "Machado": 900, "Arco": 2000, "Ferro": 100, "Madeira": 10}


def test_an_ingredient_that_is_one_of_the_items_is_read_once_and_priced_as_a_resource_too(
    trophies: Profession,
) -> None:
    fake = FakeUpdateIO(TROPHY_MARKET)

    update_profits(trophies, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert fake.steps == [
        Stage.ITEMS,
        ("market", "equipment"),
        ("read", "equipment", "Espada"),  # once, as an item
        ("read", "equipment", "Machado"),
        Stage.INGREDIENTS,
        ("market", "resources"),
        ("read", "resources", "Ferro"),
        ("read", "resources", "Madeira"),
    ]
    assert trophies.resources.price(ESPADA) == 300 and trophies.resources.updated(ESPADA) == NOW
    assert trophies.resources.price(MACHADO) == 900  # Arco's ingredient, though Arco was not chosen
    assert trophies.valuation(MACHADO).craft_cost == 210  # Espada crafted for 200 rather than bought for 300


def test_ingredients_sold_in_the_items_market_are_read_while_it_is_open(trophies: Profession) -> None:
    fake = FakeUpdateIO(TROPHY_MARKET)

    update_profits(trophies, [ARCO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert fake.steps == [
        Stage.ITEMS,
        ("market", "equipment"),  # opened once
        ("read", "equipment", "Arco"),
        Stage.INGREDIENTS,
        ("read", "equipment", "Espada"),  # Machado's own ingredient: crafting it is compared with buying it
        ("read", "equipment", "Machado"),
        ("market", "resources"),
        ("read", "resources", "Ferro"),
        ("read", "resources", "Madeira"),
    ]
    assert (trophies.resources.price(ESPADA), trophies.resources.price(MACHADO)) == (300, 900)
    # Though not chosen, they are crafted: they sell at these prices, crafting being cheaper or not
    assert (trophies.items.price(ESPADA), trophies.items.price(MACHADO)) == (300, 900)
    assert trophies.items.updated(ESPADA) == NOW
    assert trophies.items.price(FERRO) is None  # nobody crafts it


def test_one_offer_types_the_items_and_ingredients_a_market_could_not_read(trophies: Profession) -> None:
    fake = FakeUpdateIO({"Machado": 900, "Ferro": 100, "Madeira": 10}, typed=[2000, 300])

    update_profits(trophies, [ARCO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert fake.steps[: fake.steps.index(("market", "resources"))] == [
        Stage.ITEMS,
        ("market", "equipment"),
        ("read", "equipment", "Arco"),
        Stage.INGREDIENTS,
        ("read", "equipment", "Espada"),
        ("read", "equipment", "Machado"),
        ("offer", "equipment"),  # once for the market
        ("typed", "Arco"),
        ("typed", "Espada"),
    ]
    assert (trophies.items.price(ARCO), trophies.resources.price(ESPADA)) == (2000, 300)


def test_the_notification_counts_the_items_and_ingredients_read_in_one_market(trophies: Profession) -> None:
    fake = FakeUpdateIO(TROPHY_MARKET)

    update_profits(
        trophies, [ARCO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io(), options=EVERY_READING
    )

    assert _notifications(fake)[0] == Notification(
        subject="Artificer: craftable equipment and ingredients read, waiting for you",
        text="Craftable equipment and ingredients (artificer): 3 prices read.\n"
        "Waiting for you to open the resources market in the game.",
        waiting=True,
    )


def test_a_suspicious_item_sets_its_price_as_an_ingredient_aside(trophies: Profession) -> None:
    trophies.resources.set_price(ESPADA, 250)
    fake = FakeUpdateIO({**TROPHY_MARKET, "Espada": SUSPICIOUS})

    update_profits(trophies, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert trophies.resources.is_suspicious(ESPADA) and trophies.resources.price(ESPADA) is None


def test_an_item_left_without_a_price_keeps_its_price_as_an_ingredient(trophies: Profession) -> None:
    trophies.resources.set_price(ESPADA, 250)
    fake = FakeUpdateIO({**TROPHY_MARKET, "Espada": NOT_FOUND}, accept_manual=False)

    update_profits(trophies, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert trophies.resources.price(ESPADA) == 250


@pytest.mark.parametrize("resource_seen, copied", [(0.5, False), (1.5, True)])
def test_a_kept_item_price_replaces_only_an_older_price_as_an_ingredient(
    tmp_path: Path, resource_seen: float, copied: bool
) -> None:
    save_by_id({ESPADA: {"sell_price": 300, "time_updated": _ago(1)}}, tmp_path / "artificer.json")  # recent: kept
    save_by_id({ESPADA: {"price": 250, "time_updated": _ago(resource_seen)}}, tmp_path / "resources.json")
    data = _trophies(tmp_path)

    update_profits(
        data, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=FakeUpdateIO(TROPHY_MARKET).io()
    )

    assert data.resources.price(ESPADA) == (300 if copied else 250)
    assert data.resources.updated(ESPADA) == NOW - timedelta(hours=1 if copied else resource_seen)


def test_an_item_another_professions_recipe_uses_is_priced_as_a_resource_too(trophies: Profession) -> None:
    # A tailor's recipe uses the Arco, which no recipe of the trophies' profession does
    save_by_id({PAO: {"recipe": {ARCO: 1}}}, get_game_recipes_path("tailor"))
    fake = FakeUpdateIO(TROPHY_MARKET)

    update_profits(trophies, [ARCO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert trophies.resources.price(ARCO) == 2000  # the server's resource prices serve the tailor's recipes


FRACTION = Reading(Outcome.PRICE, 1, buy_price=2)  # 1.4 kamas per unit


def test_a_crafted_ingredients_price_is_not_rounded_up_as_a_sell_price(trophies: Profession) -> None:
    fake = FakeUpdateIO({**TROPHY_MARKET, "Espada": FRACTION})

    update_profits(trophies, [MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert (trophies.items.price(ESPADA), trophies.resources.price(ESPADA)) == (1, 2)


def test_an_ingredient_another_profession_crafts_is_saved_in_that_professions_prices(
    trophies: Profession, tmp_path: Path
) -> None:
    tailor = Profession(
        name="tailor",
        items=PriceBook.items(tmp_path / "tailor.json"),
        recipes={ARCO: {"recipe": {MADEIRA: 1}}},
        resources=trophies.resources,
        catalogue=CATALOGUE,
    )
    smith = replace(
        tailor, name="smith", items=PriceBook.items(tmp_path / "smith.json"), recipes={PAO: {"recipe": {ARCO: 1}}}
    )
    smith.everyone = AllProfessions([smith, tailor])

    update_profits(
        smith,
        [PAO],
        thresholds=THRESHOLDS,
        blacklists=NO_BLACKLISTS,
        io=FakeUpdateIO({**TROPHY_MARKET, "Pão": 5000}).io(),
    )

    assert tailor.items.price(ARCO) == 2000
    assert smith.items.price(ARCO) is None  # the smith does not craft it
    assert smith.resources.price(ARCO) == 2000


def test_a_suspicious_crafted_ingredient_sets_its_sell_price_aside(trophies: Profession) -> None:
    trophies.items.set_price(ESPADA, 250, observed=NOW - timedelta(hours=5))
    fake = FakeUpdateIO({**TROPHY_MARKET, "Espada": SUSPICIOUS})

    update_profits(trophies, [MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert trophies.items.is_suspicious(ESPADA) and trophies.items.price(ESPADA) is None


def test_a_kept_ingredient_price_is_saved_as_its_sell_price_too(tmp_path: Path) -> None:
    save_by_id({ESPADA: {"price": 250, "time_updated": _ago(1)}}, tmp_path / "resources.json")  # recent: kept
    data = _trophies(tmp_path)

    update_profits(
        data, [MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=FakeUpdateIO(TROPHY_MARKET).io()
    )

    assert data.items.price(ESPADA) == 250 and data.items.updated(ESPADA) == NOW - timedelta(hours=1)


def test_a_stopped_reading_still_copies_the_crafted_ingredients_read(trophies: Profession) -> None:
    stop = AutomationAborted("F8 key pressed", StopCause.ABORT_KEY)
    fake = FakeUpdateIO({**TROPHY_MARKET, "Machado": stop})

    with pytest.raises(AutomationAborted):
        update_profits(trophies, [ARCO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert trophies.items.price(ESPADA) == 300


def test_a_resource_price_is_rounded_up(data: Profession) -> None:
    _read_ferro_and_madeira(FakeUpdateIO({"Ferro": 110, "Madeira": FRACTION}), data)

    assert data.resources.price(MADEIRA) == 2


def test_an_item_price_is_rounded_up_only_as_an_ingredient(trophies: Profession) -> None:
    fake = FakeUpdateIO({**TROPHY_MARKET, "Espada": FRACTION})

    update_profits(trophies, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    assert (trophies.items.price(ESPADA), trophies.resources.price(ESPADA)) == (1, 2)


@pytest.mark.parametrize("first", [300, FRACTION, SUSPICIOUS], ids=["price", "fraction", "suspicious"])
def test_a_stopped_reading_still_copies_what_was_read_to_the_resource_prices(
    trophies: Profession, first: int | Reading
) -> None:
    trophies.resources.set_price(ESPADA, 250, observed=NOW - timedelta(hours=5))
    trophies.resources.set_price(MACHADO, 800, observed=NOW - timedelta(hours=5))
    stop = AutomationAborted("F8 key pressed", StopCause.ABORT_KEY)
    fake = FakeUpdateIO({"Espada": first, "Machado": stop})

    with pytest.raises(AutomationAborted):
        update_profits(trophies, [ESPADA, MACHADO], thresholds=THRESHOLDS, blacklists=NO_BLACKLISTS, io=fake.io())

    expected = {300: 300, FRACTION: 2, SUSPICIOUS: None}[first]
    assert trophies.resources.price(ESPADA) == expected
    assert trophies.resources.is_suspicious(ESPADA) == (first is SUSPICIOUS)
    assert trophies.resources.price(MACHADO) == 800  # never read: left as it was


# ---------------------------------------------------------------- the resources' update
def test_the_resources_are_read_in_the_resources_market(data: Profession) -> None:
    fake = FakeUpdateIO({"Ferro": 130})

    update_resources(
        data.resources,
        [FERRO],
        catalogue=CATALOGUE,
        blacklists=NO_BLACKLISTS,
        io=fake.io(),
        max_age_hours=OLDER_THAN_FERRO,
    )

    assert fake.steps == [("market", "resources"), ("read", "resources", "Ferro")]
    assert data.resources.price(FERRO) == 130


def test_a_rune_is_read_in_the_runes_market(data: Profession) -> None:
    fake = FakeUpdateIO({"Ferro": 130, "Runa Pa": 5000})

    update_resources(
        data.resources,
        [RUNA, FERRO],
        catalogue=CATALOGUE,
        blacklists=NO_BLACKLISTS,
        io=fake.io(),
        max_age_hours=OLDER_THAN_FERRO,
    )

    assert fake.steps == [
        ("market", "resources"),
        ("read", "resources", "Ferro"),
        ("market", "runes"),
        ("read", "runes", "Runa Pa"),
    ]
    assert data.resources.price(RUNA) == 5000


def test_a_rune_on_the_runes_blacklist_is_typed(data: Profession) -> None:
    fake = FakeUpdateIO({"Runa Pa": 5000}, typed=[4800])
    lists = {**NO_BLACKLISTS, "runes": ["Runa Pa"]}

    update_resources(
        data.resources, [RUNA], catalogue=CATALOGUE, blacklists=lists, io=fake.io(), max_age_hours=OLDER_THAN_FERRO
    )

    assert ("read", "runes", "Runa Pa") not in fake.steps
    assert data.resources.price(RUNA) == 4800


# ---------------------------------------------------------------- a reading that stops while the player may be away
FOCUS_LOST = AutomationAborted("the Dofus window lost the focus", StopCause.FOCUS_LOST)


def _read_ferro_then(stop: Exception) -> FakeUpdateIO:
    """An update whose reading saves Ferro's price, then stops at Madeira with ``stop``."""
    return FakeUpdateIO({"Ferro": 110, "Madeira": stop})


def _read_ferro_and_madeira(fake: FakeUpdateIO, data: Profession) -> None:
    """Read Ferro and Madeira, in that order."""
    update_resources(
        data.resources,
        [FERRO, MADEIRA],
        catalogue=CATALOGUE,
        blacklists=NO_BLACKLISTS,
        io=fake.io(),
        max_age_hours=OLDER_THAN_FERRO,
    )


def test_a_reading_that_loses_the_focus_is_notified_and_still_stops(data: Profession) -> None:
    fake = _read_ferro_then(FOCUS_LOST)

    with pytest.raises(AutomationAborted):
        _read_ferro_and_madeira(fake, data)

    assert _notifications(fake) == [
        Notification(
            subject="Price reading stopped",
            text="Reading the resources market stopped: the Dofus window lost the focus. "
            "Another window may have come in front of the game.\n"
            "Prices read and saved before the stop: 1.\n"
            "Come back to the computer to continue.",
            waiting=True,
        )
    ]
    assert data.resources.price(FERRO) == 110  # saved before the stop


@pytest.mark.parametrize(
    "stop",
    [
        AutomationAborted("F8 key pressed", StopCause.ABORT_KEY),
        AutomationAborted("the mouse in the top left corner of the screen", StopCause.CORNER),
        StoppedByPlayer(),
    ],
    ids=["abort-key", "corner", "parar"],
)
def test_a_stop_of_the_players_own_is_not_notified(data: Profession, stop: Exception) -> None:
    fake = _read_ferro_then(stop)

    with pytest.raises(type(stop)):
        _read_ferro_and_madeira(fake, data)

    assert _notifications(fake) == []


def test_a_reading_stopped_by_an_error_is_notified_without_the_errors_text(data: Profession) -> None:
    fake = _read_ferro_then(OSError("/home/jogador/.config: permissão negada"))

    with pytest.raises(OSError, match="permissão negada"):
        _read_ferro_and_madeira(fake, data)

    (stopped,) = _notifications(fake)
    assert "an unexpected error (see the message on the computer)" in stopped.text
    assert "/home/jogador" not in stopped.text and "permissão" not in stopped.text  # paths stay on the computer
    assert stopped.waiting


def test_a_failed_notification_does_not_hide_why_the_reading_stopped(data: Profession) -> None:
    fake = _read_ferro_then(FOCUS_LOST)
    io = fake.io()

    def broken(notification: Notification) -> None:
        raise RuntimeError("the notifier broke")

    with pytest.raises(AutomationAborted, match="lost the focus"):
        update_resources(
            data.resources,
            [FERRO, MADEIRA],
            catalogue=CATALOGUE,
            blacklists=NO_BLACKLISTS,
            io=replace(io, notify=broken),
            max_age_hours=OLDER_THAN_FERRO,
        )


def test_the_game_is_read_with_the_market_readers_in_the_game_language() -> None:
    options = ReadingOptions("F10", 9, 7)
    readers = updates.game_readers("fr", options)
    keywords = {"language": "fr", "options": options}
    assert {category: (reader.func, reader.keywords) for category, reader in readers.items()} == {  # type: ignore[attr-defined]
        "equipment": (auto.fetch_equipment_price, keywords),
        "resources": (auto.fetch_resource_price, keywords),
        "consumables": (auto.fetch_consumable_price, keywords),
        "runes": (auto.fetch_rune_price, keywords),
        "souls": (auto.fetch_soul_price, keywords),
    }
