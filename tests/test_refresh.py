"""The price-reading loop: one test group per policy, plus the rules they share."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from flow_harness import FakeDesktop

from app.controllers.refresh import (
    OPTION4_POLICY,
    OPTION5_POLICY,
    BlacklistNotice,
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    PriceRequest,
    ReadingSuspicious,
    RefreshIO,
    RefreshPolicy,
    RefreshReport,
    StepEnded,
    TypingNotice,
    enter_manually,
    option1_policy,
    refresh_prices,
)
from app.models import clock
from app.models.dofus_types import ItemId, ResourceEntry
from app.models.game_items import GameItems
from app.models.io_utils import save_by_id
from app.models.price_book import PriceBook
from app.services import automation
from app.services.automation import AutomationUnavailable, Session
from app.services.market_reading import NOT_FOUND, SUSPICIOUS, Reading, price, wrong_item
from app.views import refresh_cli

NOW = datetime(2026, 12, 7, 12, 0, 0)

# The resources' ids in the game, in the order of their names, so sorting either gives the same order
ANTIGO, BLOQUEADO, FRESCO, NOVO, RARO, VELHO = 1, 2, 3, 4, 5, 6
PA_LOW, PA_HIGH = 8, 7  # two resources named Pá, of levels 10 and 20
CATALOGUE = GameItems(
    {
        **{
            item: {"name": name, "market": "resources"}
            for item, name in zip(
                (ANTIGO, BLOQUEADO, FRESCO, NOVO, RARO, VELHO),
                ("Antigo", "Bloqueado", "Fresco", "Novo", "Raro", "Velho"),
                strict=True,
            )
        },
        PA_LOW: {"name": "Pá", "market": "resources", "level": 10},
        PA_HIGH: {"name": "Pá", "market": "resources", "level": 20},
    }
)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs at the same instant, so ages are exact."""
    monkeypatch.setattr(clock, "now", lambda: NOW)


class FakeIO:
    """The reading loop's side effects, recorded: a fake market, typed answers and a fake desktop."""

    def __init__(
        self,
        market: dict[str, int | Reading],
        answers: Iterable[int | None] = (),
        desktop: FakeDesktop | None = None,
        *,
        automated: bool = True,
    ) -> None:
        self.market = market
        self.automated = automated
        self.answers: Iterator[int | None] = iter(answers)
        self.desktop = desktop or FakeDesktop()
        self.copied: list[str] = []
        self.reads: list[str] = []
        self.unavailable: list[AutomationUnavailable] = []
        self.events: list[Event] = []
        self.requests: list[PriceRequest] = []
        self.lists: list[tuple[str, list[str]]] = []  # each list of prices asked: (label, names)

    def read(self, name: str) -> Reading:
        """Read a price from the fake market, only inside an automation session."""
        automation.checkpoint()  # like app/services/auto.py: only possible inside a session
        self.reads.append(name)
        value = self.market.get(name, NOT_FOUND)
        return value if isinstance(value, Reading) else price(value)

    def session(self) -> AbstractContextManager[Session]:
        """A real automation session on the fake desktop."""
        return automation.session(self.desktop, lambda: True)

    def ask_prices(self, label: str, requests: Sequence[PriceRequest]) -> Iterator[int | None]:
        """Answer a price list one name at a time, as the terminal does."""
        # Like the terminal: each name copied and asked when its answer is taken; the answers come
        # from the list instead of the keyboard
        self.lists.append((label, [request.name for request in requests]))
        for request in requests:
            self.copied.append(request.name)
            self.requests.append(request)
            yield next(self.answers)

    def show(self, event: Event) -> None:
        """Record an event and print it as the terminal would."""
        self.events.append(event)
        refresh_cli.show(event)

    def io(self) -> RefreshIO:
        """These fakes as the loop's ``RefreshIO``."""
        return RefreshIO(
            copy=self.copied.append,
            ask_prices=self.ask_prices,
            progress=self.show,
            read_price=self.read,
            session=self.session,
            report_unavailable=self.unavailable.append,
            automated=self.automated,
        )


@pytest.fixture
def book(tmp_path: Path) -> PriceBook[ResourceEntry]:
    """A resource price book with prices of different ages."""
    path = tmp_path / "resources.json"
    save_by_id(
        {
            FRESCO: {"price": 10, "time_updated": (NOW - timedelta(minutes=30)).isoformat()},
            VELHO: {"price": 20, "time_updated": (NOW - timedelta(hours=5)).isoformat()},
        },
        path,
    )
    return PriceBook.resources(path)


def _run(
    book: PriceBook[ResourceEntry],
    io: FakeIO,
    items: list[ItemId],
    policy: RefreshPolicy,
    blacklist: Sequence[ItemId] = (),
) -> RefreshReport:
    """Run the loop on the resources market; the ``blacklist`` items are typed."""
    return refresh_prices(
        book,
        items,
        blacklist,
        catalogue=CATALOGUE,
        label="Preço de compra",
        category="resources",
        policy=policy,
        io=io.io(),
    )


def _manually(
    book: PriceBook[ResourceEntry], items: list[ItemId], io: RefreshIO, report: RefreshReport | None = None
) -> RefreshReport:
    """Ask for the prices of ``items``, as after a batch."""
    return enter_manually(book, items, "Preço de compra", io, CATALOGUE, report)


# ---------------------------------------------------------------- the price update: reuse fresh prices, collect failures
def test_option1_reuses_fresh_prices_and_reads_stale_ones(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({"Velho": 25, "Novo": 7})

    report = _run(book, io, [FRESCO, VELHO, NOVO], option1_policy(2))

    assert io.reads == ["Novo", "Velho"]  # alphabetical; Fresco reused
    assert (report.cached, sorted(report.read)) == ([FRESCO], [NOVO, VELHO])
    assert book.price(VELHO) == 25


def test_option1_everything_fresh_starts_no_session(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({})
    report = _run(book, io, [FRESCO], option1_policy(2))
    assert report.cached == [FRESCO] and io.desktop.sessions == 0


def test_option1_collects_failures_without_asking(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[])  # any question would raise StopIteration

    report = _run(book, io, [VELHO, NOVO], option1_policy(2))

    assert report.not_found == [NOVO, VELHO]
    assert book.price(VELHO) == 20  # a failure never replaces a stored price
    assert book.price(NOVO) is None


# ---------------------------------------------------------------- rereading items: always read, collect failures
def test_option4_reads_even_fresh_prices(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({"Fresco": 11})
    report = _run(book, io, [FRESCO], OPTION4_POLICY)
    assert report.read == [FRESCO] and book.price(FRESCO) == 11


def test_option4_collects_failures_without_asking(book: PriceBook[ResourceEntry]) -> None:
    # Every price is read first; the caller asks at the end, so the user can leave the
    # automation running
    io = FakeIO({"Fresco": 11}, answers=[])  # any question would raise StopIteration

    report = _run(book, io, [VELHO, NOVO, FRESCO], OPTION4_POLICY)

    assert io.reads == ["Fresco", "Novo", "Velho"]
    assert (report.read, report.not_found, report.manual) == ([FRESCO], [NOVO, VELHO], [])
    assert (book.price(NOVO), book.price(VELHO)) == (None, 20)  # a failure never replaces a price


def test_option4_unavailable_automation_reports_every_name(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[], desktop=FakeDesktop(problem_list=["sem Tesseract"]))

    report = _run(book, io, [NOVO, VELHO], OPTION4_POLICY)

    assert io.reads == [] and len(io.unavailable) == 1
    assert report.automation_unavailable and report.not_found == [NOVO, VELHO]


# ---------------------------------------------------------------- rereading resources: always read, collect failures
def test_option5_reads_even_fresh_prices_and_collects_failures(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({"Fresco": 12})
    report = _run(book, io, [FRESCO, NOVO], OPTION5_POLICY)
    assert (report.read, report.not_found) == ([FRESCO], [NOVO])


def test_option5_unavailable_automation_reports_every_stale_name(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, desktop=FakeDesktop(problem_list=["sem DISPLAY"]))
    report = _run(book, io, [FRESCO, NOVO], OPTION5_POLICY)
    assert report.not_found == [FRESCO, NOVO] and report.automation_unavailable


# ---------------------------------------------------------------- shared rules
@pytest.mark.parametrize("policy", [option1_policy(2), OPTION4_POLICY, OPTION5_POLICY], ids=["opt1", "opt4", "opt5"])
def test_blacklisted_names_are_always_typed(book: PriceBook[ResourceEntry], policy: RefreshPolicy) -> None:
    io = FakeIO({"Velho": 1, "Novo": 2}, answers=[40, None])

    report = _run(book, io, [VELHO, NOVO], policy, blacklist=[VELHO, NOVO])

    assert io.reads == [] and io.desktop.sessions == 0  # no automation for blacklisted names
    assert io.copied == ["Novo", "Velho"]  # copied for the user's own market search
    assert (report.manual, report.skipped) == ([NOVO], [VELHO])
    assert book.price(VELHO) == 20  # skipped: unchanged


def test_option1_reuses_fresh_blacklisted_prices(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[])
    report = _run(book, io, [FRESCO], option1_policy(2), blacklist=[FRESCO])
    assert report.cached == [FRESCO]


# ---------------------------------------------------------------- automatic reading turned off
def test_with_reading_off_every_stale_price_is_typed_and_the_game_is_not_touched(
    book: PriceBook[ResourceEntry],
) -> None:
    io = FakeIO({"Velho": 25, "Novo": 7}, answers=[30, None], automated=False)

    report = _run(book, io, [FRESCO, VELHO, NOVO], option1_policy(2))

    assert io.desktop.sessions == 0 and io.reads == []  # no session: nothing is sent to the game
    assert io.copied == ["Novo", "Velho"]  # for the user's own market search
    assert (report.cached, report.manual, report.skipped) == ([FRESCO], [NOVO], [VELHO])
    assert (book.price(NOVO), book.price(VELHO)) == (30, 20)  # an empty answer keeps the price
    assert report.automated == [] and report.not_found == []  # nothing to offer afterwards
    label = "Preço de compra"
    assert io.events == [
        TypingNotice("resources"),
        ItemStarted(1, 3, label, "Fresco"),
        PriceKept("Fresco", 10),  # recent: kept, as when reading (the price update)
        ItemStarted(2, 3, label, "Novo"),
        ItemStarted(3, 3, label, "Velho"),
        StepEnded(),
    ]


def test_with_reading_off_options_4_and_5_ask_even_recent_prices(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[11], automated=False)
    report = _run(book, io, [FRESCO], OPTION4_POLICY)
    assert report.manual == [FRESCO] and book.price(FRESCO) == 11


def test_with_reading_off_the_whole_market_is_one_list_blacklisted_names_among_the_others(
    book: PriceBook[ResourceEntry],
) -> None:
    io = FakeIO({}, answers=[1, 2, 3], automated=False)

    report = _run(book, io, [VELHO, NOVO, ANTIGO], OPTION5_POLICY, blacklist=[VELHO])

    assert io.lists == [("Preço de compra", ["Antigo", "Novo", "Velho"])]  # one list, in alphabetical order
    assert not any(isinstance(event, BlacklistNotice) for event in io.events)  # nothing is read anyway
    assert report.manual == [ANTIGO, NOVO, VELHO]


# ---------------------------------------------------------------- typed prices, a list at a time
class AllAtOnce:
    """Answers like the window: the whole list is answered before the service takes the first answer."""

    def __init__(self, answers: dict[str, int | None], during: Callable[[], None] = lambda: None) -> None:
        self.answers = answers
        self.during = during  # what happens while the user fills the list
        self.lists: list[list[PriceRequest]] = []

    def __call__(self, label: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        self.lists.append(list(requests))
        self.during()
        return [self.answers[request.name] for request in requests]


def _all_at_once(io: FakeIO, ask: AllAtOnce) -> RefreshIO:
    """The fakes, answering every price list in one go, as the window does."""
    return replace(io.io(), ask_prices=ask)


def test_each_typed_step_is_one_list_with_the_current_prices(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({"Novo": 7}, answers=[30, None, 9])

    report = _run(book, io, [VELHO, BLOQUEADO, NOVO, RARO], OPTION5_POLICY, blacklist=[BLOQUEADO, VELHO])
    _manually(book, report.not_found, io.io(), report)

    assert io.lists == [
        ("Preço de compra", ["Bloqueado", "Velho"]),  # before the reading
        ("Preço de compra", ["Raro"]),  # what could not be read, afterwards
    ]
    assert io.requests[:2] == [PriceRequest("Bloqueado", "Bloqueado", None), PriceRequest("Velho", "Velho", 20)]
    assert (book.price(BLOQUEADO), book.price(VELHO), book.price(RARO)) == (30, 20, 9)


def test_answers_given_all_at_once_are_stored_by_name(book: PriceBook[ResourceEntry]) -> None:
    ask = AllAtOnce({"Velho": 40, "Novo": None})
    io = FakeIO({}, automated=False)

    report = refresh_prices(
        book,
        [FRESCO, VELHO, NOVO],
        (),
        catalogue=CATALOGUE,
        label="Preço de compra",
        category="resources",
        policy=option1_policy(2),
        io=_all_at_once(io, ask),
    )

    assert [[request.name for request in asked] for asked in ask.lists] == [["Novo", "Velho"]]  # Fresco is recent
    assert (report.cached, report.manual, report.skipped) == ([FRESCO], [VELHO], [NOVO])
    assert (book.price(VELHO), book.price(NOVO)) == (40, None)


def test_a_price_turning_old_while_the_list_is_filled_does_not_shift_the_answers(
    book: PriceBook[ResourceEntry], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fresco is 30 min old: still recent when the list is made, 3 h old when the answers are stored
    ask = AllAtOnce({"Velho": 40}, during=lambda: monkeypatch.setattr(clock, "now", lambda: NOW + timedelta(hours=3)))
    io = FakeIO({}, automated=False)

    report = refresh_prices(
        book,
        [FRESCO, VELHO],
        (),
        catalogue=CATALOGUE,
        label="Preço de compra",
        category="resources",
        policy=option1_policy(2),
        io=_all_at_once(io, ask),
    )

    assert (report.cached, report.manual) == ([FRESCO], [VELHO])
    assert (book.price(FRESCO), book.price(VELHO)) == (10, 40)


def test_manual_entry_answered_all_at_once(book: PriceBook[ResourceEntry]) -> None:
    ask = AllAtOnce({"Velho": None, "Novo": 5})
    report = _manually(book, [VELHO, NOVO], _all_at_once(FakeIO({}), ask))
    assert (report.manual, report.skipped, book.price(NOVO)) == ([NOVO], [VELHO], 5)


def test_the_terminal_copies_each_name_just_before_asking_it(monkeypatch: pytest.MonkeyPatch) -> None:
    steps: list[str] = []

    def typed(game_language: str, end: str) -> int:
        steps.append(f"asked in {game_language}")
        return 7

    monkeypatch.setattr(refresh_cli, "get_price_input", typed)

    requests = [PriceRequest("A", "A (nível 1)", None), PriceRequest("B", "B", 3)]
    answers = refresh_cli.ask_prices(requests, lambda name: steps.append(name), "fr")

    assert steps == []  # nothing is asked until the service takes an answer
    assert next(answers) == 7 and steps == ["A", "asked in fr"]
    assert next(answers) == 7 and steps == ["A", "asked in fr", "B", "asked in fr"]


def test_the_terminal_says_that_reading_is_off(capsys: pytest.CaptureFixture[str]) -> None:
    refresh_cli.show(TypingNotice("equipment"))
    assert capsys.readouterr().out == "Leitura automática de preços desligada: digite os preços dos equipamentos.\n"


def test_automated_lists_the_non_blacklisted_names(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({"Novo": 1}, answers=[None])
    report = _run(book, io, [NOVO, VELHO], OPTION5_POLICY, blacklist=[VELHO])
    assert report.automated == [NOVO]


def test_enter_manually_reports_saved_and_skipped(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[5, None])
    report = _manually(book, [NOVO, VELHO], io.io())
    assert (report.manual, report.skipped) == ([NOVO], [VELHO])
    assert book.price(NOVO) == 5 and book.price(VELHO) == 20


# ---------------------------------------------------------------- suspicious readings (a single-digit price no other lot backs up)
@pytest.mark.parametrize("policy", [option1_policy(2), OPTION4_POLICY, OPTION5_POLICY], ids=["opt1", "opt4", "opt5"])
def test_suspicious_reading_is_not_stored_nor_asked_and_sets_the_old_price_aside(
    book: PriceBook[ResourceEntry], policy: RefreshPolicy
) -> None:
    io = FakeIO({"Velho": SUSPICIOUS}, answers=[])  # any question would raise StopIteration

    report = _run(book, io, [VELHO], policy)

    assert report.suspicious == [VELHO]
    assert (report.read, report.manual, report.not_found) == ([], [], [])
    assert book.price(VELHO) is None and book.is_suspicious(VELHO)  # incomplete: the old price is set aside


def test_a_later_trusted_price_clears_the_suspicion(book: PriceBook[ResourceEntry]) -> None:
    _run(book, FakeIO({"Velho": SUSPICIOUS}), [VELHO], OPTION5_POLICY)
    _run(book, FakeIO({"Velho": 22}), [VELHO], OPTION5_POLICY)
    assert book.price(VELHO) == 22 and not book.is_suspicious(VELHO)


def test_wrong_item_is_a_failure_that_keeps_the_old_price_and_says_what_opened(
    book: PriceBook[ResourceEntry], capsys: pytest.CaptureFixture[str]
) -> None:
    io = FakeIO({"Velho": wrong_item("Velho maior")})

    report = _run(book, io, [VELHO], OPTION5_POLICY)

    assert report.not_found == [VELHO] and book.price(VELHO) == 20
    assert 'não encontrado (item aberto: "Velho maior")' in capsys.readouterr().out


# ---------------------------------------------------------------- items of the same name
def test_items_of_one_name_are_read_by_it_one_after_the_other_and_shown_with_their_level(
    book: PriceBook[ResourceEntry], capsys: pytest.CaptureFixture[str]
) -> None:
    io = FakeIO({"Pá": 30, "Novo": 5})

    report = _run(book, io, [PA_LOW, PA_HIGH, NOVO], OPTION5_POLICY)

    assert io.reads == ["Novo", "Pá", "Pá"]
    assert report.read == [NOVO, PA_LOW, PA_HIGH]  # by name, then by level (the lower level has the larger id)
    assert capsys.readouterr().out.endswith(
        "[2/3] Preço de compra de [Pá (nível 10)]: 30\n[3/3] Preço de compra de [Pá (nível 20)]: 30\n\n"
    )


def test_a_typed_price_is_asked_by_the_item_shown_and_searched_by_its_name(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[12, 34])

    report = _run(book, io, [PA_LOW, PA_HIGH], OPTION5_POLICY, blacklist=[PA_LOW, PA_HIGH])

    assert io.requests == [PriceRequest("Pá", "Pá (nível 10)", None), PriceRequest("Pá", "Pá (nível 20)", None)]
    assert io.copied == ["Pá", "Pá"]  # the market's search knows only the name
    assert report.manual == [PA_LOW, PA_HIGH]
    assert (book.price(PA_LOW), book.price(PA_HIGH)) == (12, 34)


# ---------------------------------------------------------------- events and requests (what the interfaces show)
def test_events_describe_each_name_in_order(book: PriceBook[ResourceEntry]) -> None:
    """What a window relies on to show progress: one ItemStarted per name, then what happened to it."""
    io = FakeIO({"Velho": 25, "Novo": SUSPICIOUS, "Raro": wrong_item("Raro maior")}, answers=[30])

    _run(book, io, [FRESCO, VELHO, NOVO, RARO, BLOQUEADO], option1_policy(1), blacklist=[BLOQUEADO])

    label = "Preço de compra"
    assert io.events == [
        BlacklistNotice("resources"),
        ItemStarted(1, 1, label, "Bloqueado"),
        StepEnded(),
        ItemStarted(1, 4, label, "Fresco"),
        PriceKept("Fresco", 10),
        ItemStarted(2, 4, label, "Novo"),
        ReadingSuspicious("Novo"),
        ItemStarted(3, 4, label, "Raro"),
        PriceNotFound("Raro", 'item aberto: "Raro maior"'),
        ItemStarted(4, 4, label, "Velho"),
        PriceRead("Velho", 25),
        StepEnded(),
    ]
    # Only the blacklisted name was asked for; the failed reading waits for the end of the batch
    assert io.requests == [PriceRequest("Bloqueado", "Bloqueado", None)]


def test_names_kept_without_a_session_are_counted_too(book: PriceBook[ResourceEntry]) -> None:
    book.set_price(NOVO, 7)  # fresh, as are the others within 10 h
    io = FakeIO({})

    _run(book, io, [VELHO, NOVO, FRESCO], option1_policy(10), blacklist=[VELHO])

    label = "Preço de compra"
    assert io.events == [
        BlacklistNotice("resources"),
        ItemStarted(1, 1, label, "Velho"),
        PriceKept("Velho", 20),
        StepEnded(),
        ItemStarted(1, 2, label, "Fresco"),
        PriceKept("Fresco", 10),
        ItemStarted(2, 2, label, "Novo"),
        PriceKept("Novo", 7),
        StepEnded(),
    ]
    assert io.desktop.sessions == 0  # nothing to read: the game is not touched


@pytest.mark.parametrize(
    "event, line",
    [
        (BlacklistNotice("resources"), "Alguns recursos estão na blacklist e precisam ser atualizados manualmente.\n"),
        (PriceNotFound("Ferro", None), "não encontrado\n"),
        (PriceNotFound("Ferro", 'item aberto: "Ferro velho"'), 'não encontrado (item aberto: "Ferro velho")\n'),
        (PriceKept("Ferro", None), "desconhecido\n"),
        (PriceRead("Ferro", 1500), "1.500\n"),
    ],
)
def test_terminal_wording_of_each_event(event: Event, line: str, capsys: pytest.CaptureFixture[str]) -> None:
    refresh_cli.show(event)
    assert capsys.readouterr().out == line


def test_manual_entry_reports_each_name_and_asks_with_the_current_price(book: PriceBook[ResourceEntry]) -> None:
    io = FakeIO({}, answers=[None, 5])

    _manually(book, [VELHO, NOVO], io.io())

    assert io.events == [ItemStarted(1, 2, "Preço de compra", "Velho"), ItemStarted(2, 2, "Preço de compra", "Novo")]
    assert io.requests == [
        PriceRequest("Velho", "Velho", 20),
        PriceRequest("Novo", "Novo", None),
    ]


def test_the_terminal_prints_each_name_on_one_line(
    book: PriceBook[ResourceEntry], capsys: pytest.CaptureFixture[str]
) -> None:
    io = FakeIO({"Velho": 25, "Novo": SUSPICIOUS})

    _run(book, io, [FRESCO, VELHO, NOVO], option1_policy(1))

    # After the automation session's own message (click the game window)
    assert capsys.readouterr().out.endswith(
        "[1/3] Preço de compra de [Fresco]: 10\n"
        "[2/3] Preço de compra de [Novo]: leitura suspeita (preço de um dígito sem confirmação de outro lote)\n"
        "[3/3] Preço de compra de [Velho]: 25\n"
        "\n"
    )
