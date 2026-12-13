"""The program's settings, read from three YAML files and checked when loaded.

Three files in ``config/`` (see app/models/path_utils.py), the first with the program and the others in the data root:

* ``config.yaml`` — shared settings, tracked in git. **Never written by the program.**
* ``local.yaml``  — per-user settings written by the user, git-ignored: the ntfy topic
  that notifications go to, which wins over the one set in the window. Optional.
* ``state.yaml``  — per-user state written by the program, git-ignored: the time
  of the last API refresh and of the last attempt, whether prices are read from the game, the
  game's language and the interface's, the window's theme and text size, the ntfy topic set in Settings, what the
  window remembers (its size and place, and each tab's profession, sort and levels), the sale tax, when to notify and how much to say, how prices are read from the game, and the player's own servers,
  thresholds and blacklists once they changed config.yaml's. Optional.

Every file is validated when loaded, and each problem is reported in the interface's language
with the file it is in.
"""

from __future__ import annotations

import base64
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .dofus_types import KIND_MARKETS
from .i18n import _
from .io_utils import CorruptDataFileError, DataFileError, DataFileReadError, InvalidDataError, atomic_write_text
from .languages import DEFAULT_LANGUAGE, LANGUAGES
from .path_utils import get_config_path, get_local_config_path, get_state_path
from .pricing import SALE_TAX_PERCENT
from .professions import PROFESSION_TO_ITEM_TYPE
from .ranking import SORTS, XP_LEVEL_WINDOW, XP_MAX_GAP
from .servers import ServerRefused, server_name

# Notifications go to ntfy's public server unless the player names their own
DEFAULT_NTFY_SERVER = "https://ntfy.sh"
# What ntfy accepts as a topic name
NTFY_TOPIC = re.compile(r"[-_A-Za-z0-9]{1,64}")


@dataclass(frozen=True, slots=True)
class Thresholds:
    """How old a price or the API download may be, in hours, before it is refreshed."""

    item_update_hours: int
    resource_update_hours: int
    api_update_hours: int


# The recipes come from a free public API, and one download asks it for every game language's
# catalogue, page by page. It is never asked again within this many hours of the last download,
# whether the player asks for it or sets a shorter threshold.
API_COOLDOWN_HOURS = 12
# A request after a failed download waits this long: the API may be refusing too many requests
API_RETRY_MINUTES = 30
# The longest a threshold may be: a month
THRESHOLD_MAX_HOURS = 720
# The fewest hours each threshold may be
THRESHOLD_MIN_HOURS = {"item_update_hours": 1, "resource_update_hours": 1, "api_update_hours": API_COOLDOWN_HOURS}


@dataclass(frozen=True, slots=True)
class NotificationSettings:
    """Where notifications go: an ntfy topic, on ntfy's server or the player's own.

    Kept only in the per-user, git-ignored files (local.yaml, or state.yaml when set in the window):
    whoever knows the topic can read the notifications, so it is never committed.
    """

    topic: str
    server: str = DEFAULT_NTFY_SERVER


def is_ntfy_topic(topic: object) -> bool:
    """True for a name ntfy accepts as a topic."""
    return isinstance(topic, str) and NTFY_TOPIC.fullmatch(topic) is not None


def is_ntfy_server(server: object) -> bool:
    """True for an https:// address: only an encrypted connection, as the topic travels with every
    notification, and it is the only secret."""
    return isinstance(server, str) and re.fullmatch(r"https://[^\s/]+(/[^\s]*)?", server) is not None


# The prices read in one market that a notification needs more than, and the most profitable items it names
NOTIFY_AFTER_READS_MIN, NOTIFY_AFTER_READS_MAX = 0, 1000
NOTIFY_BEST_ITEMS_MIN, NOTIFY_BEST_ITEMS_MAX = 1, 20


@dataclass(frozen=True, slots=True)
class NotificationOptions:
    """When a price update notifies, and how much its last notification says."""

    after_reads: int = 20  # notify after more than this many prices read in one market
    best_items: int = 3  # how many of the most profitable items a finished update's notification names


# The keys that may stop the reading from the game: the function keys, which every system reports and
# the program never presses itself
ABORT_KEYS = tuple(f"F{number}" for number in range(1, 13))
# The longest the reading may wait for the game to show something, in whole seconds
READING_WAIT_MIN, READING_WAIT_MAX = 1, 30


@dataclass(frozen=True, slots=True)
class ReadingOptions:
    """How prices are read from the game: the key that stops it, and how long it waits."""

    abort_key: str = "F8"  # one of ABORT_KEYS
    search_wait_seconds: int = 3  # how long to wait for the search results, after the first check
    panel_wait_seconds: int = 2  # how long to wait for the item's price panel to appear


# The levels a tab's fields take: the game's
LEVEL_MIN, LEVEL_MAX = 1, 200
# The tabs of the window, as state.yaml names them (KIND_MARKETS)
TAB_KINDS = tuple(KIND_MARKETS)


@dataclass(frozen=True, slots=True)
class TabChoices:
    """What a tab of the window was showing: the profession (None: none was offered), the sort and
    whether it was turned around, the level range and the player's level (for the XP sorts)."""

    profession: str | None = None
    sort: str = "profit"
    turned: bool = False
    first_level: int = LEVEL_MIN
    last_level: int = LEVEL_MAX
    user_level: int = LEVEL_MAX


# The markets whose names a blacklist holds, as config.yaml names them
BLACKLIST_MARKETS = ("resources", "equipment", "consumables", "runes", "souls")


@dataclass(frozen=True, slots=True)
class Blacklists:
    """The names always typed in one game language, per market: OCR misreads different names in
    each language."""

    resources: list[str] = field(default_factory=list)
    equipment: list[str] = field(default_factory=list)
    consumables: list[str] = field(default_factory=list)
    runes: list[str] = field(default_factory=list)
    souls: list[str] = field(default_factory=list)


# The sale tax the player may set, in percent; the game's is SALE_TAX_PERCENT
SALE_TAX_MIN, SALE_TAX_MAX = 0, 100

# The level window of the XP sorts the player may set; past XP_MAX_GAP levels below, a craft gives no XP
XP_WINDOW_MIN, XP_WINDOW_MAX = 0, XP_MAX_GAP

# Prices are typed unless the player turns on reading them from the game: automating the game
# client may break the game's terms of service.
AUTOMATION_DEFAULT = False

# How the window looks: light (Ivory), dark (Ebony), or as the system is (app/views/theme.py)
THEMES = ("system", "light", "dark")
THEME_DEFAULT = "system"

# The size of the window's text, in percent of its own (View > Preferences, app/views/theme.py)
FONT_SIZE_MIN, FONT_SIZE_MAX, FONT_SIZE_DEFAULT = 80, 160, 100


@dataclass(slots=True)
class Config:
    """Every setting the program uses, gathered from config.yaml, local.yaml and state.yaml."""

    servers: list[str] = field(default_factory=list)  # the player's (state.yaml), else config.yaml's
    default_servers: list[str] = field(default_factory=list)  # config.yaml's: a new player's list
    professions: list[str] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=lambda: Thresholds(12, 2, 24))  # the player's, else config.yaml's
    default_thresholds: Thresholds = field(default_factory=lambda: Thresholds(12, 2, 24))  # config.yaml's
    last_api_update: datetime | None = None  # the last download that ended well
    last_api_attempt: datetime | None = None  # the last download started, whether it ended well or not
    blacklists: dict[str, Blacklists] = field(default_factory=dict)  # per game language; none: nothing always typed
    default_blacklists: dict[str, Blacklists] = field(default_factory=dict)  # config.yaml's
    local_notifications: NotificationSettings | None = None  # local.yaml's, which wins
    window_notifications: NotificationSettings | None = None  # set in Settings (state.yaml)
    notification_options: NotificationOptions = NotificationOptions()  # set in Settings (state.yaml)
    window_geometry: str = ""  # the window's size and place (state.yaml): Qt's, in base64
    tabs: dict[str, TabChoices] = field(default_factory=dict)  # what each tab showed (state.yaml)
    automation: bool = AUTOMATION_DEFAULT  # read prices from the game (state.yaml); False: typed by the player
    game_language: str = DEFAULT_LANGUAGE  # the game's language (state.yaml): the names shown, typed and read
    interface_language: str = DEFAULT_LANGUAGE  # the language the program speaks (state.yaml)
    reading_options: ReadingOptions = ReadingOptions()  # set in Settings (state.yaml)
    theme: str = THEME_DEFAULT  # light, dark or as the system is (state.yaml): one of THEMES
    font_size: int = FONT_SIZE_DEFAULT  # the text's size, in percent (state.yaml)
    sale_tax_percent: int = SALE_TAX_PERCENT  # the market's tax on a sale (state.yaml)
    xp_level_window: int = XP_LEVEL_WINDOW  # how far below their level the player crafts for XP (state.yaml)

    @property
    def notifications(self) -> NotificationSettings | None:
        """Where notifications go: local.yaml's topic, else the one set in Settings; None: nothing is sent."""
        return self.local_notifications or self.window_notifications

    @property
    def blacklist(self) -> Blacklists:
        """The names always typed in the game's language."""
        return self.blacklists.get(self.game_language, Blacklists())


# ---------------------------------------------------------------- reading
def _read_yaml_mapping(path: Path, *, required: bool) -> dict[str, Any] | None:
    """The YAML file as a mapping; None when it is absent and not ``required``.
    A file that is unreadable or not a mapping raises, naming the file.
    """
    yaml = YAML(typ="safe")
    yaml.allow_unicode = True
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.load(f) or {}
    except FileNotFoundError as exc:
        if not required:
            return None
        raise DataFileReadError(path, _("configuration file not found")) from exc
    except UnicodeDecodeError as exc:
        raise CorruptDataFileError(path, _("the file is not in UTF-8 ({reason})").format(reason=exc.reason)) from exc
    except (YAMLError, ValueError) as exc:  # ValueError: one it cannot convert, as a 13th month
        raise CorruptDataFileError(path, _("Invalid YAML ({error})").format(error=exc)) from exc
    except OSError as exc:
        raise DataFileReadError(path, _("the file could not be read ({error})").format(error=exc)) from exc

    if not isinstance(raw, dict):
        raise CorruptDataFileError(path, _("expected a YAML mapping, found {kind}").format(kind=type(raw).__name__))
    return raw


def _raise_if_problems(path: Path, problems: list[str]) -> None:
    """Raise one error listing every problem found in ``path``, if there is any."""
    if problems:
        raise InvalidDataError(path, "; ".join(problems))


def _is_text(value: object) -> bool:
    """True for a string that is not blank."""
    return isinstance(value, str) and bool(value.strip())


def _text_list(
    raw: dict[str, Any], key: str, problems: list[str], *, required: bool, label: str | None = None
) -> list[str]:
    """The list of non-blank strings under ``key``; a wrong value is added to ``problems``, named
    ``label`` (``key`` by default)."""
    value = raw.get(key)
    if value is None and not required:
        return []
    if not isinstance(value, list) or not all(_is_text(v) for v in value) or (required and not value):
        if required:
            problems.append(_("'{key}' must be a non-empty list of texts").format(key=label or key))
        else:
            problems.append(_("'{key}' must be a list of texts").format(key=label or key))
        return []
    return [str(v) for v in value]


def _timestamp(raw: dict[str, Any], key: str, problems: list[str]) -> datetime | None:
    """The time under ``key`` (ISO text or a YAML date), or None when unset; a wrong value is added to ``problems``.
    A time with a time zone is converted to the computer's, without one, as the program's clock tells it."""
    value = raw.get(key)
    if value is None or value == "":
        return None
    try:
        # An unquoted ISO date is already parsed by YAML itself
        time = datetime.fromisoformat(value) if isinstance(value, str) else value
        if isinstance(time, datetime):
            return time if time.tzinfo is None else time.astimezone().replace(tzinfo=None)
    except ValueError, OverflowError:  # OverflowError: too near the first or last year to convert
        pass
    problems.append(_("'{key}' must be an ISO 8601 date (e.g. 2026-12-07T12:00:00)").format(key=key))
    return None


_THRESHOLD_KEYS = ("item_update_hours", "resource_update_hours", "api_update_hours")


def _thresholds(raw: dict[str, Any], problems: list[str]) -> Thresholds:
    """The ``thresholds`` section: each age a whole number of hours between its least
    (``THRESHOLD_MIN_HOURS``: the API's at least its cooldown) and a month."""
    value = raw.get("thresholds")
    if not isinstance(value, dict):
        problems.append(_("'thresholds' must be a mapping with {keys}").format(keys=", ".join(_THRESHOLD_KEYS)))
        return Thresholds(0, 0, 0)
    unknown = sorted(set(map(str, value)) - set(_THRESHOLD_KEYS))
    if unknown:
        problems.append(_("'thresholds' has unknown keys: {keys}").format(keys=", ".join(unknown)))
    hours: list[int] = []
    for key in _THRESHOLD_KEYS:
        v = value.get(key)
        low = THRESHOLD_MIN_HOURS[key]
        if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= THRESHOLD_MAX_HOURS:
            problems.append(
                _("'thresholds.{key}' must be a whole number of hours from {low} to {high}").format(
                    key=key, low=low, high=THRESHOLD_MAX_HOURS
                )
            )
            v = 0
        hours.append(v)
    return Thresholds(*hours)


def _blacklists(raw: dict[str, Any], problems: list[str]) -> dict[str, Blacklists]:
    """The ``blacklists`` section: per game language, the names always typed in each market."""
    section = raw.get("blacklists")
    if section is None:
        return {}
    if not isinstance(section, dict):
        problems.append(
            _("'blacklists' must be a mapping by game language ({languages})").format(languages=", ".join(LANGUAGES))
        )
        return {}
    lists: dict[str, Blacklists] = {}
    for language, markets in section.items():
        if not isinstance(language, str) or language not in LANGUAGES:
            problems.append(
                _("'blacklists' has an unknown language: {language} (known: {known})").format(
                    language=language, known=", ".join(LANGUAGES)
                )
            )
            continue
        if markets is None:
            markets = {}
        if not isinstance(markets, dict):
            problems.append(
                _("'blacklists.{language}' must be a mapping with {keys}").format(
                    language=language, keys=", ".join(BLACKLIST_MARKETS)
                )
            )
            continue
        unknown = sorted(set(map(str, markets)) - set(BLACKLIST_MARKETS))
        if unknown:
            problems.append(
                _("'blacklists.{language}' has unknown keys: {keys}").format(language=language, keys=", ".join(unknown))
            )
        named = {str(k): v for k, v in markets.items()}
        lists[language] = Blacklists(
            *(
                _text_list(named, market, problems, required=False, label=f"blacklists.{language}.{market}")
                for market in BLACKLIST_MARKETS
            )
        )
    return lists


def _server_names(value: object, problems: list[str]) -> list[str]:
    """The server names listed in ``value``, each fit to name a folder (``server_name``); a wrong
    value is added to ``problems``."""
    names: list[str] = []
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        try:
            names = [server_name(v) for v in value]
        except ServerRefused:
            names = []
    if not names or len(set(names)) != len(names):
        problems.append(_("'servers' must be a non-empty list of different server names"))
        return []
    return names


def _parse_shared(raw: dict[str, Any], path: Path) -> Config:
    """The settings of config.yaml, every problem in it reported at once."""
    problems: list[str] = []
    servers = _server_names(raw.get("servers"), problems)
    professions = _text_list(raw, "professions", problems, required=True)
    unknown = [p for p in professions if p not in PROFESSION_TO_ITEM_TYPE]  # the professions the code knows
    if unknown:
        problems.append(
            _("professions without known recipes: {unknown} (known: {known})").format(
                unknown=", ".join(unknown), known=", ".join(PROFESSION_TO_ITEM_TYPE)
            )
        )
    thresholds = _thresholds(raw, problems)
    blacklists = _blacklists(raw, problems)
    config = Config(
        servers=servers,
        default_servers=list(servers),
        professions=professions,
        thresholds=thresholds,
        default_thresholds=thresholds,
        blacklists=dict(blacklists),
        default_blacklists=blacklists,
    )
    _raise_if_problems(path, problems)
    return config


def _notifications(section: object, path: Path) -> NotificationSettings | None:
    """The ``notifications`` section of local.yaml or state.yaml, or None when there is none."""
    if section is None:
        return None
    if not isinstance(section, dict):
        raise InvalidDataError(path, _("'notifications' must be a mapping with 'topic'"))
    topic = section.get("topic")
    if not is_ntfy_topic(topic):
        raise InvalidDataError(
            path, _("'notifications.topic' must be the name of an ntfy topic: letters, digits, '-' and '_', up to 64")
        )
    server = section.get("server", DEFAULT_NTFY_SERVER)
    if not is_ntfy_server(server):
        raise InvalidDataError(path, _("'notifications.server' must be an https:// address, such as https://ntfy.sh"))
    return NotificationSettings(topic=str(topic), server=str(server).rstrip("/"))


def _notification_options(state: dict[str, Any], problems: list[str]) -> NotificationOptions:
    """state.yaml's ``notify_after_reads`` and ``notify_best_items``, the program's when unset; a wrong
    value is added to ``problems``."""
    default = NotificationOptions()
    values: list[int] = []
    for key, unset, low, high in (
        ("notify_after_reads", default.after_reads, NOTIFY_AFTER_READS_MIN, NOTIFY_AFTER_READS_MAX),
        ("notify_best_items", default.best_items, NOTIFY_BEST_ITEMS_MIN, NOTIFY_BEST_ITEMS_MAX),
    ):
        value = state.get(key, unset)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            problems.append(
                _("'{key}' must be a whole number from {low} to {high}").format(key=key, low=low, high=high)
            )
            value = unset
        values.append(value)
    return NotificationOptions(*values)


def _reading_options(state: dict[str, Any], problems: list[str]) -> ReadingOptions:
    """state.yaml's ``abort_key``, ``search_wait_seconds`` and ``panel_wait_seconds``, the program's
    when unset; a wrong value is added to ``problems``."""
    default = ReadingOptions()
    key = state.get("abort_key", default.abort_key)
    if key not in ABORT_KEYS:
        problems.append(_("'abort_key' must be one of: {keys}").format(keys=", ".join(ABORT_KEYS)))
        key = default.abort_key
    waits: list[int] = []
    for name, unset in (
        ("search_wait_seconds", default.search_wait_seconds),
        ("panel_wait_seconds", default.panel_wait_seconds),
    ):
        value = state.get(name, unset)
        if not isinstance(value, int) or isinstance(value, bool) or not READING_WAIT_MIN <= value <= READING_WAIT_MAX:
            problems.append(
                _("'{key}' must be a whole number from {low} to {high}").format(
                    key=name, low=READING_WAIT_MIN, high=READING_WAIT_MAX
                )
            )
            value = unset
        waits.append(value)
    return ReadingOptions(str(key), *waits)


def _language(state: dict[str, Any], key: str, problems: list[str]) -> str:
    """A game language of state.yaml, English when unset; a wrong value is added to ``problems``."""
    language = state.get(key, DEFAULT_LANGUAGE)
    if not isinstance(language, str) or language not in LANGUAGES:
        problems.append(
            _("'{key}' must be one of these game languages: {languages}").format(
                key=key, languages=", ".join(LANGUAGES)
            )
        )
        return DEFAULT_LANGUAGE
    return language


def _servers(state: dict[str, Any], problems: list[str]) -> list[str] | None:
    """The player's own list of servers in state.yaml, None when they never changed config.yaml's;
    a wrong value is added to ``problems``."""
    value = state.get("servers")
    if value is None:
        return None
    return _server_names(value, problems)


def _window_geometry(state: dict[str, Any], problems: list[str]) -> str:
    """The window's size and place in state.yaml, empty when unset; a wrong value is added to ``problems``."""
    value = state.get("window_geometry", "")
    try:
        if isinstance(value, str):
            base64.b64decode(value, validate=True)
            return value
    except ValueError:  # binascii.Error too
        pass
    problems.append(_("'window_geometry' must be text in base64; delete the line to open at the default size"))
    return ""


def _tab_choices(value: object) -> TabChoices | None:
    """One tab's entry of state.yaml, or None when a value in it is wrong."""
    if not isinstance(value, dict):
        return None
    default = TabChoices()
    profession = value.get("profession")
    sort = value.get("sort", default.sort)
    turned = value.get("turned", default.turned)
    levels = [value.get(key, getattr(default, key)) for key in ("first_level", "last_level", "user_level")]
    if not (profession is None or isinstance(profession, str)) or not isinstance(turned, bool):
        return None
    if not isinstance(sort, str) or sort not in {s.id for s in SORTS}:
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) and LEVEL_MIN <= v <= LEVEL_MAX for v in levels):
        return None
    return TabChoices(profession, sort, turned, *levels)


def _tabs(state: dict[str, Any], problems: list[str]) -> dict[str, TabChoices]:
    """The ``tabs`` section of state.yaml: what each tab showed; a wrong value is added to ``problems``."""
    section = state.get("tabs", {})
    tabs: dict[str, TabChoices] = {}
    if isinstance(section, dict) and set(section) <= set(TAB_KINDS):
        for kind, value in section.items():
            choices = _tab_choices(value)
            if choices is None:
                break
            tabs[kind] = choices
        else:
            return tabs
    problems.append(_("'tabs' holds a wrong value; delete the section to open the tabs as at first"))
    return {}


def load_config() -> Config:
    """Read and check the three files. A missing config.yaml or any invalid value raises
    ``InvalidDataError`` naming the file; local.yaml and state.yaml are optional.
    """
    shared_path = get_config_path()
    shared = _read_yaml_mapping(shared_path, required=True)
    assert shared is not None  # required=True never returns None
    config = _parse_shared(shared, shared_path)

    local_path = get_local_config_path()
    local = _read_yaml_mapping(local_path, required=False) or {}
    config.local_notifications = _notifications(local.get("notifications"), local_path)
    state_path = get_state_path()
    state = _read_yaml_mapping(state_path, required=False) or {}
    problems: list[str] = []
    last_api_update = _timestamp(state, "last_api_update", problems)
    last_api_attempt = _timestamp(state, "last_api_attempt", problems)
    # The player's own, once they changed config.yaml's; a blacklist replaces only its language's
    thresholds = _thresholds(state, problems) if "thresholds" in state else None
    blacklists = _blacklists(state, problems)
    automation = state.get("automation", AUTOMATION_DEFAULT)
    if not isinstance(automation, bool):
        problems.append(_("'automation' must be true (read the prices from the game) or false (type them)"))
    game_language = _language(state, "game_language", problems)
    servers = _servers(state, problems)
    interface_language = state.get("interface_language", DEFAULT_LANGUAGE)
    if not isinstance(interface_language, str) or interface_language not in LANGUAGES:
        problems.append(
            _("'interface_language' must be one of these languages: {languages}").format(languages=", ".join(LANGUAGES))
        )
        interface_language = DEFAULT_LANGUAGE
    theme = state.get("theme", THEME_DEFAULT)
    if not isinstance(theme, str) or theme not in THEMES:
        problems.append(_("'theme' must be one of: {themes}").format(themes=", ".join(THEMES)))
        theme = THEME_DEFAULT
    font_size = state.get("font_size", FONT_SIZE_DEFAULT)
    if not isinstance(font_size, int) or isinstance(font_size, bool) or not FONT_SIZE_MIN <= font_size <= FONT_SIZE_MAX:
        problems.append(
            _("'font_size' must be a whole number from {low} to {high}").format(low=FONT_SIZE_MIN, high=FONT_SIZE_MAX)
        )
        font_size = FONT_SIZE_DEFAULT
    tax = state.get("sale_tax_percent", SALE_TAX_PERCENT)
    if not isinstance(tax, int) or isinstance(tax, bool) or not SALE_TAX_MIN <= tax <= SALE_TAX_MAX:
        problems.append(
            _("'sale_tax_percent' must be a whole number from {low} to {high}").format(
                low=SALE_TAX_MIN, high=SALE_TAX_MAX
            )
        )
        tax = SALE_TAX_PERCENT
    xp_window = state.get("xp_level_window", XP_LEVEL_WINDOW)
    if not isinstance(xp_window, int) or isinstance(xp_window, bool) or not XP_WINDOW_MIN <= xp_window <= XP_WINDOW_MAX:
        problems.append(
            _("'xp_level_window' must be a whole number from {low} to {high}").format(
                low=XP_WINDOW_MIN, high=XP_WINDOW_MAX
            )
        )
        xp_window = XP_LEVEL_WINDOW
    notification_options = _notification_options(state, problems)
    reading_options = _reading_options(state, problems)
    window_geometry = _window_geometry(state, problems)
    tabs = _tabs(state, problems)
    _raise_if_problems(state_path, problems)
    config.window_notifications = _notifications(state.get("notifications"), state_path)
    config.notification_options = notification_options
    config.reading_options = reading_options
    config.window_geometry = window_geometry
    config.tabs = tabs
    config.last_api_update = last_api_update
    config.last_api_attempt = last_api_attempt
    if thresholds is not None:
        config.thresholds = thresholds
    config.blacklists.update(blacklists)
    config.automation = automation
    config.game_language = game_language
    config.interface_language = interface_language
    config.theme = theme
    config.font_size = font_size
    config.sale_tax_percent = tax
    config.xp_level_window = xp_window
    if servers is not None:
        config.servers = servers

    return config


def saved_interface_language() -> str:
    """The interface's language saved in state.yaml, read before anything else so that even a problem
    with the files is told in it. English when it is unset, or cannot be read: ``load_config``
    then says what is wrong."""
    try:
        state = _read_yaml_mapping(get_state_path(), required=False) or {}
    except DataFileError:
        return DEFAULT_LANGUAGE
    language = state.get("interface_language")
    return language if isinstance(language, str) and language in LANGUAGES else DEFAULT_LANGUAGE


# ---------------------------------------------------------------- writing (state only)
def save_state(config: Config) -> None:
    """Write the program's own state to state.yaml. config.yaml and local.yaml are never written."""
    yaml = YAML()
    yaml.default_flow_style = False
    stream = StringIO()
    stream.write(
        "# Written by the program (not tracked in git). It holds the choices you made in the window:\n"
        "# deleting it loses them, and the defaults come back.\n"
    )
    state: dict[str, Any] = {
        "last_api_update": config.last_api_update.isoformat() if config.last_api_update else None,
        "last_api_attempt": config.last_api_attempt.isoformat() if config.last_api_attempt else None,
        "automation": config.automation,  # read prices from the game; switched in the menu
        "game_language": config.game_language,  # switched in the menu
        "interface_language": config.interface_language,  # switched in the menu
        "theme": config.theme,  # switched in the View menu, or in View > Preferences
        "font_size": config.font_size,  # set in View > Preferences
    }
    if config.sale_tax_percent != SALE_TAX_PERCENT:
        state["sale_tax_percent"] = config.sale_tax_percent
    if config.xp_level_window != XP_LEVEL_WINDOW:
        state["xp_level_window"] = config.xp_level_window
    options, default = config.notification_options, NotificationOptions()
    if options.after_reads != default.after_reads:
        state["notify_after_reads"] = options.after_reads
    if options.best_items != default.best_items:
        state["notify_best_items"] = options.best_items
    reading, usual = config.reading_options, ReadingOptions()
    for key in ("abort_key", "search_wait_seconds", "panel_wait_seconds"):
        if getattr(reading, key) != getattr(usual, key):
            state[key] = getattr(reading, key)
    if config.window_notifications is not None:
        notifications = {"topic": config.window_notifications.topic}
        if config.window_notifications.server != DEFAULT_NTFY_SERVER:
            notifications["server"] = config.window_notifications.server
        state["notifications"] = notifications
    if config.window_geometry:
        state["window_geometry"] = config.window_geometry
    if config.tabs:
        state["tabs"] = {kind: asdict(choices) for kind, choices in config.tabs.items()}
    # Only once the player added or removed one: until then, config.yaml's list is followed
    if config.servers != config.default_servers:
        state["servers"] = list(config.servers)
    if config.thresholds != config.default_thresholds:
        state["thresholds"] = {key: getattr(config.thresholds, key) for key in _THRESHOLD_KEYS}
    changed = {
        language: {market: list(getattr(names, market)) for market in BLACKLIST_MARKETS}
        for language, names in config.blacklists.items()
        if names != config.default_blacklists.get(language, Blacklists())
    }
    if changed:
        state["blacklists"] = changed
    yaml.dump(state, stream)
    atomic_write_text(get_state_path(), stream.getvalue())
