"""Test harness that drives the real terminal menu flows without a game client.

Seams (all patched per test via ``monkeypatch``):

* user input    -> ``builtins.input``, answered by a scripted queue (``ScriptedInput``)
* clipboard     -> ``terminal_update.copy`` records the copied names (``FakeClipboard``)
* price source  -> ``terminal_update.fetch_*_price`` answered from a dict (``FakeMarket``);
                   unknown names read as ``NOT_FOUND``; a value may also be a ``Reading``
* desktop       -> ``terminal_update.automation_backend`` returns a ``FakeDesktop``: the real safety
                   session runs (focus wait, checkpoints, clipboard restore) on fake windows
* notifications -> ``terminal_update.send_notification_in_background`` records calls
* time          -> ``app.models.clock.now`` returns a controllable instant (``FakeClock``)
* persistence   -> the real JSON code, inside the per-test CWD (``tmp_path``)
* output        -> ``terminal_options.display_items`` captured and parsed (``parse_items``)
* language      -> ``translate_to`` installs a small catalogue of the test's own, and ``Pseudo`` marks
                   every translated text, so a text left out of the translations shows

The program keeps items by the game's id. Tests write and read the data by name, as the player
sees it: the harness gives each name an id in the catalogue it writes (``data/game/items.<language>.json``),
writes the files by id, and turns them back into names. Items that share a name are added with
``add_item`` and given by their ids wherever a name is (``Key``), and read back with ``*_by_id``.
"""

from __future__ import annotations

import builtins
import gettext
import json
import re
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from babel.messages.catalog import Catalog
from babel.messages.mofile import write_mo

from app.models import clock, i18n
from app.models.config import Config, NotificationSettings, Thresholds, save_state
from app.models.dofus_types import GameItem, IdRecipeEntry, ItemId
from app.models.io_utils import atomic_write_text, load_data, save_by_id
from app.models.languages import GAME_LANGUAGES
from app.models.path_utils import (
    get_config_path,
    get_game_items_path,
    get_game_recipes_path,
    get_item_prices_path,
    get_resource_prices_path,
)
from app.services import automation
from app.services.automation import Window
from app.services.market_reading import NOT_FOUND, Reading, price
from app.views import terminal_options, terminal_update

# ---------------------------------------------------------------- the interface's language
# The tests read the program in English, the language a new player starts in and the one the
# texts are written in. tests/test_translations.py checks that every language translates them all
TESTS_LANGUAGE = "en"


def translate_to(monkeypatch: pytest.MonkeyPatch, folder: Path, language: str, texts: Mapping[str, str]) -> None:
    """Give ``language`` the translations ``texts`` (English -> translated), in a folder of the
    test's own, instead of the program's file; the other languages keep theirs. The language is not
    chosen yet. English, the language the texts are written in, has no translations to give."""
    assert language != i18n.SOURCE_LANGUAGE, "English is written in the code: choose it to see it"
    for real in i18n.LOCALE_DIR.glob(f"*/LC_MESSAGES/{i18n.DOMAIN}.mo"):
        copy = folder / real.relative_to(i18n.LOCALE_DIR)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(real.read_bytes())
    catalog = Catalog(locale=language, charset="utf-8")
    for text, translation in texts.items():
        catalog.add(text, translation)
    out = BytesIO()
    write_mo(out, catalog)
    target = folder / language / "LC_MESSAGES" / f"{i18n.DOMAIN}.mo"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(out.getvalue())
    monkeypatch.setattr(i18n, "LOCALE_DIR", folder)  # each test's own folder: gettext reads its file anew


def numbers_in(monkeypatch: pytest.MonkeyPatch, language: str) -> None:
    """Show the texts in the tests' language and the numbers as ``language`` writes them."""
    i18n.set_language(TESTS_LANGUAGE)
    monkeypatch.setattr(i18n, "_language", language)


# Around every translated text: what is left outside them was never translated
OPEN, CLOSE = "⟪", "⟫"
# Around what fills a text's placeholder: a value from elsewhere, which must be translated too
FILL_OPEN, FILL_CLOSE = "⟦", "⟧"


class Pseudo(gettext.NullTranslations):
    """A language that marks every text it translates, ``⟪Quit⟫``, and what fills each of its
    placeholders, ``⟪Open the ⟦{0}⟧ market⟫``. The letters typed as answers (``pgettext``) stay as they
    are, so the answers still work."""

    def gettext(self, message: str) -> str:
        """The text, marked."""
        filled = re.sub(r"\{[^{}]*\}", lambda match: f"{FILL_OPEN}{match.group()}{FILL_CLOSE}", message)
        return f"{OPEN}{filled}{CLOSE}"

    def ngettext(self, msgid1: str, msgid2: str, n: int) -> str:
        """The form for ``n``, marked."""
        return self.gettext(msgid1 if n == 1 else msgid2)


def pseudo_language(monkeypatch: pytest.MonkeyPatch) -> None:
    """The interface in ``Pseudo``: every translated text marked."""
    monkeypatch.setattr(i18n, "_translations", Pseudo())


def _has_words(text: str, allowed: Iterable[str]) -> bool:
    """True when ``text`` holds words other than names in brackets and the ``allowed`` ones."""
    rest = re.sub(r"\[[^\]]*\]", " ", text)  # Rich's markup and the names in brackets
    for word in allowed:
        rest = rest.replace(word, " ")
    return re.search(r"[^\W\d_]{2,}", rest) is not None


def untranslated(text: str, *allowed: str) -> list[str]:
    """The lines of ``text`` (in ``Pseudo``) that hold words never translated: outside every text
    translated, or filling a placeholder untranslated. Item names in brackets, numbers, punctuation
    and the ``allowed`` words (server and language names…) do not count."""
    innermost_text = re.compile(f"{OPEN}[^{OPEN}{CLOSE}{FILL_OPEN}{FILL_CLOSE}]*{CLOSE}")
    innermost_fill = re.compile(f"{FILL_OPEN}([^{OPEN}{CLOSE}{FILL_OPEN}{FILL_CLOSE}]*){FILL_CLOSE}")
    left = []
    named = re.compile(f"\\[{FILL_OPEN}[^{OPEN}{CLOSE}{FILL_OPEN}{FILL_CLOSE}]*{FILL_CLOSE}\\]")
    for line in text.splitlines():
        rest, wrong = named.sub(" ", line), False  # a name filling a text, in brackets: "[{name}]"
        while True:  # a text inside another, or filling it: the innermost first
            for fill in innermost_fill.findall(rest):
                wrong = wrong or _has_words(fill, allowed)
            stripped = innermost_fill.sub(" ", innermost_text.sub(" ", rest))
            if stripped == rest:
                break
            rest = stripped
        if wrong or _has_words(rest, allowed):
            left.append(line)
    return left


NOW = datetime(2026, 12, 7, 12, 0, 0)
SERVER = "draco"

# A price typed in each pair of languages, both interfaces tested on the same: (the interface's
# language, the game's, a text refused, a text read as 1500). The game's grouping is accepted too,
# since the player copies the price from the game.
TYPED_PRICES = [
    ("pt", "pt", "1,500", "1.500"),
    ("en", "en", "1.500", "1,500"),
    ("fr", "fr", "1.500", "1\u00a0500"),
    ("fr", "fr", "1,500", "1 500"),
    ("es", "es", "1,500", "1.500"),
    ("en", "fr", "1.500", "1 500"),
    ("fr", "en", "1.500", "1,500"),
    ("pt", "en", "1 500", "1,500"),
    ("en", "pt", "1 500", "1,500"),  # the interface's grouping, the game in another language
    ("fr", "es", "1,500", "1 500"),
    ("de", "de", "1,500", "1.500"),
    ("de", "fr", "1,500", "1 500"),
]

Step = str | Callable[[str], str]
Key = str | ItemId  # an item given by its name, or by its id when another item has the name
Records = Mapping[Any, Any]  # records of items given as a Key each: by name, or by id


class ScriptedInput:
    """Answers ``input()`` calls in order; fails loudly on any unexpected prompt."""

    def __init__(self) -> None:
        self.steps: deque[Step] = deque()
        self.prompts: list[str] = []

    def push(self, steps: Iterable[Step]) -> None:
        """Queue more answers."""
        self.steps.extend(steps)

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        if not self.steps:
            raise AssertionError(f"Unexpected prompt {prompt!r}. Prompts so far: {self.prompts}")
        step = self.steps.popleft()
        return step(prompt) if callable(step) else step

    def assert_consumed(self) -> None:
        """Fail when a queued answer was never asked for."""
        assert not self.steps, f"Unused scripted answers: {list(self.steps)}"


class FakeClipboard:
    """Records every name copied to the clipboard."""

    def __init__(self) -> None:
        self.copied: list[str] = []

    def __call__(self, text: str) -> None:
        self.copied.append(text)

    @property
    def last(self) -> str:
        """The name copied last."""
        return self.copied[-1]


@dataclass
class FakeMarket:
    """Price source keyed by name. A value may be an exception to raise."""

    prices: dict[str, int | Reading | BaseException] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)  # (category, name)
    languages: set[str] = field(default_factory=set)  # the game languages the readers were given
    interrupt_on_call: int | None = None  # 1-based call number that raises KeyboardInterrupt

    def _fetch(self, category: str, name: str) -> Reading:
        """Read ``name`` in ``category``, as the game would: only inside an automation session."""
        automation.checkpoint()  # app/services/auto.py checks before every input; reading outside a session fails
        self.calls.append((category, name))
        if self.interrupt_on_call is not None and len(self.calls) == self.interrupt_on_call:
            raise KeyboardInterrupt
        value = self.prices.get(name, NOT_FOUND)
        if isinstance(value, BaseException):
            raise value
        return value if isinstance(value, Reading) else price(value)

    def names(self, category: str | None = None) -> set[str]:
        """The names read, in one category or all."""
        return {n for c, n in self.calls if category is None or c == category}


TERMINAL = Window(handle=1, title="~/Dofus-Profits: python main.py")  # "Dofus" in the title on purpose
GAME = Window(handle=2, title="Personagem - Dofus 3")


@dataclass
class FakeDesktop:
    """automation.Backend with a scripted focus.

    Each session replays ``focus_script`` (by default: the terminal, where the user just answered),
    then reports ``focused`` (by default: the game, as if the user clicked it).
    """

    problem_list: list[str] = field(default_factory=list)
    focus_script: list[Window | None] = field(default_factory=lambda: [TERMINAL])
    focused: Window | None = GAME
    focus: deque[Window | None] = field(default_factory=deque)
    position: tuple[int, int] = (800, 600)
    clipboard: str | None = "texto do usuário"
    clipboard_writes: list[str] = field(default_factory=list)
    listening: bool = False
    sessions: int = 0
    closed: int = 0  # sessions that released the backend (close)
    new_session: bool = True  # the next active_window() is a session's first call: replay the script

    def problems(self) -> list[str]:
        """The capability problems the test set."""
        return list(self.problem_list)

    def active_window(self) -> Window | None:
        """The next focused window of the test's script; the script restarts with each session."""
        if self.new_session:
            self.focus = deque(self.focus_script)
            self.new_session = False
        if self.focus:
            return self.focus.popleft()
        return self.focused

    def pointer(self) -> tuple[int, int] | None:
        """Where the test put the cursor."""
        return self.position

    def listen_for_abort_key(self, on_press: Callable[[], None]) -> Callable[[], None] | None:
        """Keep ``on_press`` so the test can press the abort key."""
        self.listening = True
        self.sessions += 1
        self.press_abort_key = on_press

        def stop() -> None:
            self.listening = False

        return stop

    def read_clipboard(self) -> str | None:
        """The clipboard's content before the session."""
        return self.clipboard

    def write_clipboard(self, text: str) -> None:
        """Record what the session put back on the clipboard."""
        self.clipboard_writes.append(text)

    def close(self) -> None:
        """Count the closed sessions."""
        self.closed += 1
        self.new_session = True


class FakeClock:
    """A clock that moves only when the test advances it."""

    def __init__(self, start: datetime = NOW) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        """Move the clock forward (``hours=``, ``minutes=``…)."""
        self.current += timedelta(**kwargs)


@dataclass
class ShownItem:
    """One item as displayed. ``None`` means the screen says "desconhecido"."""

    level: int | None
    sell_price: int | None
    craft_cost: int | None
    profit: int | None
    missing: list[str] = field(default_factory=list)  # empty for a complete calculation


_VALUE = r"unknown|-?[\d,]+"
_ITEM_BLOCK = re.compile(
    r"\[#00AAFF\]\\?\[(?P<name>.+?)\]\[/#00AAFF\](?: \(Level (?P<level>\d+|unknown)\))?\n"
    rf"Sell price: (?P<sell>{_VALUE})\n"
    rf"Craft cost: (?P<cost>{_VALUE})\n"
    r"Profit: (?:\[#[0-9A-F]+\](?P<profit>-?[\d,]+)\[/#[0-9A-F]+\] Kamas"
    r"|\[#FF8C00\]incomplete calculation\[/#FF8C00\] \(missing: (?P<missing>[^\n]*)\))"
)


def _kamas(text: str | None) -> int | None:
    """A price as the terminal shows it, back to a number; None when unknown."""
    if text is None or text == "unknown":
        return None
    return int(text.replace(",", ""))


def parse_items(rendered: str) -> dict[str, ShownItem]:
    """Parse the text passed to ``display_items`` into ``{name: ShownItem}`` (insertion order = display order)."""
    return {
        m["name"]: ShownItem(
            level=int(m["level"]) if m["level"] and m["level"] != "unknown" else None,
            sell_price=_kamas(m["sell"]),
            craft_cost=_kamas(m["cost"]),
            profit=_kamas(m["profit"]),
            missing=m["missing"].replace("\\[", "[").split(", ") if m["missing"] else [],  # Rich escapes "["
        )
        for m in _ITEM_BLOCK.finditer(rendered)
    }


def _blocks(rendered: str) -> dict[str, str]:
    """The ranking ("") and each "========== <title> ..." block, keyed by title."""
    parts = re.split(r"^========== (Incomplete calculation|Unknown level)[^\n]*$", rendered, flags=re.MULTILINE)
    blocks = {"": parts[0]}
    blocks.update(zip(parts[1::2], parts[2::2], strict=True))
    return blocks


def split_ranking(rendered: str) -> tuple[list[str], list[str]]:
    """Names in the ranking and names in the "Incomplete calculation" block (not rankable by the sort)."""
    blocks = _blocks(rendered)
    return list(parse_items(blocks[""])), list(parse_items(blocks.get("Incomplete calculation", "")))


def unknown_level_names(rendered: str) -> list[str]:
    """Names in the "Unknown level" block (no level sort can place them)."""
    return list(parse_items(_blocks(rendered).get("Unknown level", "")))


def ts(hours_ago: float) -> str:
    """ISO timestamp ``hours_ago`` before ``NOW``."""
    return (NOW - timedelta(hours=hours_ago)).isoformat()


class App:
    """A configured application instance with fake I/O."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.input = ScriptedInput()
        self.clipboard = FakeClipboard()
        self.market = FakeMarket()
        self.desktop = FakeDesktop()
        self.clock = FakeClock()
        self.notifications: list[dict[str, Any]] = []
        self.displayed: list[str] = []
        self.config = Config(
            servers=[SERVER],
            default_servers=[SERVER],
            professions=["smith", "tailor"],
            thresholds=Thresholds(item_update_hours=12, resource_update_hours=2, api_update_hours=24),
            interface_language=TESTS_LANGUAGE,
            game_language="pt",  # the catalogue the tests write names the items in Portuguese
        )
        self.config.notifications = NotificationSettings(topic="dofus-profits-teste")
        self.config.current_server = SERVER
        self.game: dict[ItemId, GameItem] = {}  # the catalogue the test wrote, by id
        self.translated: dict[str, dict[ItemId, str]] = {}  # names other than the Portuguese, per language
        self._placed: set[ItemId] = set()  # items whose market the test said (write_catalogue, add_item)
        self._next_id = 1001
        self._save_game()  # downloaded, as on any computer the program ran on: tests add the items they use

        monkeypatch.setattr(builtins, "input", self.input)
        monkeypatch.setattr(terminal_update, "copy", self.clipboard)
        monkeypatch.setattr(terminal_update, "automation_backend", lambda: self.desktop)
        # A wrong focus script must fail fast instead of waiting the real timeout
        monkeypatch.setattr(automation, "FOCUS_WAIT_SECONDS", 0.3)
        monkeypatch.setattr(automation, "UNVERIFIED_START_DELAY_SECONDS", 0.1)
        for reader, category in [
            ("fetch_equipment_price", "equipment"),
            ("fetch_resource_price", "resources"),
            ("fetch_consumable_price", "consumables"),
        ]:
            # Looked up when called: tests replace the market's reader afterwards
            monkeypatch.setattr(terminal_update, reader, partial(self._read, category))
        monkeypatch.setattr(
            terminal_update, "send_notification_in_background", lambda **kw: self.notifications.append(kw)
        )
        monkeypatch.setattr(terminal_options, "display_items", self.displayed.append)
        monkeypatch.setattr(clock, "now", self.clock)

    # ---- answers that depend on what the app just copied to the clipboard
    def _read(self, category: str, name: str, language: str) -> Reading:
        """The terminal's reader: the fake market's, noting the game language it was given."""
        self.market.languages.add(language)
        return self.market._fetch(category, name)

    def price_from_clipboard(self, prices: dict[str, int]) -> Callable[[str], str]:
        """An input answer that types the price of the name last copied."""
        return lambda prompt: str(prices[self.clipboard.last])

    # ---- the catalogue: each name the test uses is an item with an id
    def add_item(
        self, name: str, market: str = "equipment", *, level: int | None = None, kind: str | None = None
    ) -> ItemId:
        """Add an item to the catalogue, even when another item has its name; returns its id."""
        item_id = self._next_id
        self._next_id += 1
        entry: GameItem = {"name": name, "market": market}
        if level is not None:
            entry["level"] = level
        if kind is not None:
            entry["type"] = kind
        self.game[item_id] = entry
        self._placed.add(item_id)
        self._save_game()
        return item_id

    def id(self, name: str, market: str | None = None) -> ItemId:
        """The id of the one item named ``name`` (in ``market``, when given)."""
        ids = [i for i, item in self.game.items() if item["name"] == name and market in (None, item["market"])]
        assert len(ids) == 1, f"{len(ids)} items named {name!r}: use their ids"
        return ids[0]

    def name(self, item_id: ItemId) -> str:
        """The name of an item of the catalogue."""
        return self.game[item_id]["name"]

    def _item(self, name: Key, market: str) -> ItemId:
        """The item named ``name`` (or with that id); one is added in ``market`` when there is none yet."""
        if isinstance(name, int):
            return name
        ids = [i for i, item in self.game.items() if item["name"] == name]
        if not ids:
            item_id = self.add_item(name, market)
            self._placed.discard(item_id)  # its market was not said: write_catalogue may still say it
            return item_id
        assert len(ids) == 1, f"{len(ids)} items named {name!r}: use their ids"
        return ids[0]

    def _save_game(self) -> None:
        """Write the catalogue as a download would, in every game language (the same names in each,
        unless a test renames them in one: ``name_in``)."""
        for language in GAME_LANGUAGES:
            names = self.translated.get(language, {})
            save_by_id(
                {i: {**item, "name": names.get(i, item["name"])} for i, item in self.game.items()},
                get_game_items_path(language),
            )

    def name_in(self, language: str, names: Mapping[str, str]) -> None:
        """Give items another name in one game language's catalogue: Portuguese name -> that name."""
        self.translated.setdefault(language, {}).update({self.id(pt): name for pt, name in names.items()})
        self._save_game()

    def set_level(self, name: str, level: int | None) -> None:
        """Give an item its level in the catalogue (None: the API gives none)."""
        item = self.game[self.id(name)]
        if level is None:
            item.pop("level", None)
        else:
            item["level"] = level
        self._save_game()

    def put_in_set(self, set_name: str, names: Iterable[str]) -> None:
        """Put items in a set, in the catalogue."""
        for name in names:
            self.game[self.id(name)]["set"] = set_name
        self._save_game()

    # ---- data setup
    def write_catalogue(self, equipment: list[str], resources: list[str], consumables: Iterable[str] = ()) -> None:
        """Put names in the game's catalogue, each in the market that sells it. A name the test used
        before without saying its market moves there; a name in two markets is two items."""
        for market, names in (("equipment", equipment), ("resources", resources), ("consumables", consumables)):
            for name in names:
                ids = [i for i, item in self.game.items() if item["name"] == name]
                if any(self.game[i]["market"] == market for i in ids):
                    continue
                unplaced = [i for i in ids if i not in self._placed]
                if unplaced:
                    self.game[unplaced[0]]["market"] = market
                    self._placed.add(unplaced[0])
                    self._save_game()
                else:
                    self.add_item(name, market)

    def write_config(self) -> None:
        """config.yaml from ``self.config`` (shared settings), plus state.yaml with ``last_api_update``."""
        c = self.config

        def items(values: Iterable[str]) -> str:
            return "".join(f"\n  - {v}" for v in values) or " []"

        text = (
            f"servers:{items(c.servers)}\n"
            f"professions:{items(c.professions)}\nthresholds:\n"
            f"  item_update_hours: {c.thresholds.item_update_hours}\n"
            f"  resource_update_hours: {c.thresholds.resource_update_hours}\n"
            f"  api_update_hours: {c.thresholds.api_update_hours}\n"
        )
        if c.blacklists:  # JSON is YAML too
            lists = {language: asdict(names) for language, names in c.blacklists.items()}
            text += f"blacklists: {json.dumps(lists, ensure_ascii=False)}\n"
        atomic_write_text(get_config_path(), text)
        # config.yaml's values, as load_config reads them
        c.default_servers = list(c.servers)
        c.default_thresholds = c.thresholds
        c.default_blacklists = dict(c.blacklists)
        save_state(c)

    def write_recipes(self, profession: str, recipes: Records) -> None:
        """Write a profession's recipes, given as name -> {"recipe": {ingredient: quantity}, "level": …}.
        The level goes to the item in the catalogue, where the program finds it; without one, the
        item's level is unknown."""
        by_id: dict[ItemId, IdRecipeEntry] = {}
        for name, entry in recipes.items():
            item_id = self._item(name, "equipment")
            level = entry.get("level")
            if level is None:
                self.game[item_id].pop("level", None)
            else:
                self.game[item_id]["level"] = level
            by_id[item_id] = {"recipe": {self._item(n, "resources"): q for n, q in entry["recipe"].items()}}
        self._save_game()
        save_by_id(by_id, get_game_recipes_path(profession))

    def write_items(self, profession: str, items: Records) -> None:
        """Write a profession's item prices on the test server, given by name."""
        save_by_id({self._item(n, "equipment"): e for n, e in items.items()}, get_item_prices_path(SERVER, profession))

    def write_resources(self, resources: Records) -> None:
        """Write the test server's resource prices, given by name."""
        save_by_id({self._item(n, "resources"): e for n, e in resources.items()}, get_resource_prices_path(SERVER))

    # ---- data inspection
    def _by_name(self, by_id: dict[str, Any]) -> dict[str, Any]:
        """Records saved by id, by the items' names."""
        named = {self.name(int(item_id)): entry for item_id, entry in by_id.items()}
        assert len(named) == len(by_id), "two items with one name: read them by id"
        return named

    def items(self, profession: str) -> dict[str, Any]:
        """The profession's item prices as saved, by name."""
        return self._by_name(load_data(get_item_prices_path(SERVER, profession)))

    def items_by_id(self, profession: str) -> dict[ItemId, Any]:
        """The profession's item prices as saved, by id."""
        return {int(item_id): entry for item_id, entry in load_data(get_item_prices_path(SERVER, profession)).items()}

    def recipes(self, profession: str) -> dict[str, Any]:
        """The profession's recipes as saved, by name."""
        recipes = self._by_name(load_data(get_game_recipes_path(profession)))
        return {name: {"recipe": self._by_name(entry["recipe"])} for name, entry in recipes.items()}

    def resources(self) -> dict[str, Any]:
        """The test server's resource prices as saved, by name."""
        return self._by_name(load_data(get_resource_prices_path(SERVER)))

    def resources_by_id(self) -> dict[ItemId, Any]:
        """The test server's resource prices as saved, by id."""
        return {int(item_id): entry for item_id, entry in load_data(get_resource_prices_path(SERVER)).items()}

    # ---- running flows
    def run(self, handler: Callable[[Config], None], steps: Iterable[Step]) -> None:
        """Run a menu option with these answers, and check every answer was used."""
        self.input.push(steps)
        handler(self.config)
        self.input.assert_consumed()

    def view(self, profession_choice: str = "1") -> dict[str, ShownItem]:
        """The ranking (``terminal_options.option2``), sorted by level over 1-200: what the user sees for a profession."""
        self.run(terminal_options.option2, [profession_choice, "2", "1-200"])
        return parse_items(self.displayed[-1])
