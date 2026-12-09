"""The program's settings, read from three YAML files and checked when loaded.

Three files under ``<data root>/config`` (see app/models/path_utils.py):

* ``config.yaml`` — shared settings, tracked in git. **Never written by the program.**
* ``local.yaml``  — per-user settings written by the user, git-ignored: the ntfy topic
  that notifications go to. Optional.
* ``state.yaml``  — per-user state written by the program, git-ignored: the time
  of the last API refresh, whether prices are read from the game, the game's language and
  the interface's (the player's choices, switched in the menu). Optional. Older versions kept ``last_scraped`` in
  ``config.yaml``; a value left there is ignored, since the program never writes that file.

Two settings had names that said "scraping", though the program has always used the API:
``last_scraped`` and ``thresholds.scraping_update_hours`` are still read (``OLD_NAMES``) so
older files keep working, and state.yaml gets the new name the next time it is written.

Every file is validated when loaded, and each problem is reported in the interface's language
with the file it is in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .i18n import INTERFACE_LANGUAGE_DEFAULT, INTERFACE_LANGUAGES, _
from .io_utils import CorruptDataFileError, DataFileError, DataFileReadError, InvalidDataError, atomic_write_text
from .languages import GAME_LANGUAGE_DEFAULT, GAME_LANGUAGES, ORIGINAL_GAME_LANGUAGE
from .path_utils import get_config_path, get_local_config_path, get_state_path
from .professions import LEGACY_PROFESSION_NAMES, PROFESSION_TO_ITEM_TYPE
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


@dataclass(frozen=True, slots=True)
class NotificationSettings:
    """Where notifications go: an ntfy topic, on ntfy's server or the player's own.

    Read only from the per-user, git-ignored file: whoever knows the topic can read the
    notifications, so it is never committed.
    """

    topic: str
    server: str = DEFAULT_NTFY_SERVER


# The markets whose names a blacklist holds, as config.yaml names them
BLACKLIST_MARKETS = ("resources", "equipment", "consumables")


@dataclass(frozen=True, slots=True)
class Blacklists:
    """The names always typed in one game language, per market: OCR misreads different names in
    each language."""

    resources: list[str] = field(default_factory=list)
    equipment: list[str] = field(default_factory=list)
    consumables: list[str] = field(default_factory=list)


# Reading prices from the game is the player's choice, since automating the game client may
# break the game's terms of service. It stays on by default until the first public release,
# when the default becomes typing the prices.
AUTOMATION_DEFAULT = True


@dataclass(slots=True)
class Config:
    """Every setting the program uses, gathered from config.yaml, local.yaml and state.yaml."""

    servers: list[str] = field(default_factory=list)  # the player's (state.yaml), else config.yaml's
    default_servers: list[str] = field(default_factory=list)  # config.yaml's: a new player's list
    professions: list[str] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=lambda: Thresholds(12, 2, 24))
    last_api_update: datetime | None = None
    blacklists: dict[str, Blacklists] = field(default_factory=dict)  # per game language; none: nothing always typed
    notifications: NotificationSettings | None = None
    automation: bool = AUTOMATION_DEFAULT  # read prices from the game (state.yaml); False: typed by the player
    game_language: str = GAME_LANGUAGE_DEFAULT  # the game's language (state.yaml): the names shown, typed and read
    interface_language: str = INTERFACE_LANGUAGE_DEFAULT  # the language the program speaks (state.yaml)

    # Runtime only
    current_server: str = ""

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
    except YAMLError as exc:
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
    """The time under ``key`` (ISO text or a YAML date), or None when unset; a wrong value is added to ``problems``."""
    value = raw.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, datetime):  # an unquoted ISO date is already parsed by YAML itself
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    problems.append(_("'{key}' must be an ISO 8601 date (e.g. 2026-12-07T12:00:00)").format(key=key))
    return None


_THRESHOLD_KEYS = ("item_update_hours", "resource_update_hours", "api_update_hours")

# New name -> the old one, still read so older files keep working; a file with both uses the new one
OLD_NAMES = {"api_update_hours": "scraping_update_hours", "last_api_update": "last_scraped"}


def _with_new_names(mapping: dict[str, Any]) -> dict[str, Any]:
    """A copy with each old name's value under the new name, unless the new name is there too."""
    renamed = dict(mapping)
    for new, old in OLD_NAMES.items():
        if old in renamed:
            value = renamed.pop(old)
            renamed.setdefault(new, value)
    return renamed


def _thresholds(raw: dict[str, Any], problems: list[str]) -> Thresholds:
    """The ``thresholds`` section: each age must be a positive whole number of hours."""
    value = raw.get("thresholds")
    if not isinstance(value, dict):
        problems.append(_("'thresholds' must be a mapping with {keys}").format(keys=", ".join(_THRESHOLD_KEYS)))
        return Thresholds(0, 0, 0)
    value = _with_new_names(value)
    unknown = sorted(set(value) - set(_THRESHOLD_KEYS))
    if unknown:
        problems.append(_("'thresholds' has unknown keys: {keys}").format(keys=", ".join(map(str, unknown))))
    hours: list[int] = []
    for key in _THRESHOLD_KEYS:
        v = value.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            problems.append(_("'thresholds.{key}' must be a whole number of hours greater than zero").format(key=key))
            v = 0
        hours.append(v)
    return Thresholds(*hours)


def _blacklists(raw: dict[str, Any], problems: list[str]) -> dict[str, Blacklists]:
    """The ``blacklists`` section: per game language, the names always typed in each market. Older
    files listed them as ``resources_blacklist``, ``equipment_blacklist`` and ``consumables_blacklist``,
    in Portuguese: still read as Portuguese's."""
    old_keys = [f"{market}_blacklist" for market in BLACKLIST_MARKETS]
    section = raw.get("blacklists")
    if section is None:
        if not any(key in raw for key in old_keys):
            return {}
        return {
            ORIGINAL_GAME_LANGUAGE: Blacklists(*(_text_list(raw, key, problems, required=False) for key in old_keys))
        }
    if any(key in raw for key in old_keys):
        problems.append(_("'blacklists' replaces {keys}: keep only 'blacklists'").format(keys=", ".join(old_keys)))
    if not isinstance(section, dict):
        problems.append(
            _("'blacklists' must be a mapping by game language ({languages})").format(
                languages=", ".join(GAME_LANGUAGES)
            )
        )
        return {}
    lists: dict[str, Blacklists] = {}
    for language, markets in section.items():
        if not isinstance(language, str) or language not in GAME_LANGUAGES:
            problems.append(
                _("'blacklists' has an unknown language: {language} (known: {known})").format(
                    language=language, known=", ".join(GAME_LANGUAGES)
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


def _parse_shared(raw: dict[str, Any], path: Path) -> Config:
    """The settings of config.yaml, every problem in it reported at once."""
    problems: list[str] = []
    servers = _text_list(raw, "servers", problems, required=True)
    # Older files named the professions in Portuguese: they still mean the same professions
    professions = [LEGACY_PROFESSION_NAMES.get(p, p) for p in _text_list(raw, "professions", problems, required=True)]
    unknown = [p for p in professions if p not in PROFESSION_TO_ITEM_TYPE]  # the professions the code knows
    if unknown:
        problems.append(
            _("professions without known recipes: {unknown} (known: {known})").format(
                unknown=", ".join(unknown), known=", ".join(PROFESSION_TO_ITEM_TYPE)
            )
        )
    config = Config(
        servers=servers,
        default_servers=list(servers),
        professions=professions,
        thresholds=_thresholds(raw, problems),
        blacklists=_blacklists(raw, problems),
    )
    _raise_if_problems(path, problems)
    return config


def _notifications(section: object, path: Path) -> NotificationSettings | None:
    """The ``notifications`` section of local.yaml, or None when there is none (nothing is sent)."""
    if section is None:
        return None
    if not isinstance(section, dict):
        raise InvalidDataError(path, _("'notifications' must be a mapping with 'topic'"))
    if "recipients" in section or "sender" in section:
        # A file from when notifications were e-mails: ignoring it would leave the player
        # waiting for notifications that never come
        raise InvalidDataError(
            path,
            _(
                "notifications now go to the phone through ntfy, not by e-mail: replace 'recipients' (and "
                "'sender') with 'topic' (see config/local.example.yaml)"
            ),
        )
    topic = section.get("topic")
    if not isinstance(topic, str) or NTFY_TOPIC.fullmatch(topic) is None:
        raise InvalidDataError(
            path, _("'notifications.topic' must be the name of an ntfy topic: letters, digits, '-' and '_', up to 64")
        )
    server = section.get("server", DEFAULT_NTFY_SERVER)
    # Only an encrypted connection: the topic travels with every notification, and it is the only secret
    if not isinstance(server, str) or re.fullmatch(r"https://[^\s/]+(/[^\s]*)?", server) is None:
        raise InvalidDataError(path, _("'notifications.server' must be an https:// address, such as https://ntfy.sh"))
    return NotificationSettings(topic=topic, server=server.rstrip("/"))


def _language(state: dict[str, Any] | None, key: str, problems: list[str]) -> str:
    """A game language of state.yaml; a wrong value is added to ``problems``. English when there is
    no state.yaml (a new player); Portuguese when one has no game language, written by a version
    from before the setting, when the game was played in Portuguese."""
    if state is None:
        return GAME_LANGUAGE_DEFAULT
    language = state.get(key, ORIGINAL_GAME_LANGUAGE)
    if not isinstance(language, str) or language not in GAME_LANGUAGES:
        problems.append(
            _("'{key}' must be one of these game languages: {languages}").format(
                key=key, languages=", ".join(GAME_LANGUAGES)
            )
        )
        return GAME_LANGUAGE_DEFAULT
    return language


def _servers(state: dict[str, Any], problems: list[str]) -> list[str] | None:
    """The player's own list of servers in state.yaml, None when they never changed config.yaml's;
    a wrong value is added to ``problems``."""
    value = state.get("servers")
    if value is None:
        return None
    names: list[str] = []
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        try:
            names = [server_name(v) for v in value]
        except ServerRefused:
            names = []
    if not names or len(set(names)) != len(names):
        problems.append(_("'servers' must be a non-empty list of different server names"))
        return None
    return names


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
    config.notifications = _notifications(local.get("notifications"), local_path)
    state_path = get_state_path()
    saved = _read_yaml_mapping(state_path, required=False)
    state = _with_new_names(saved or {})
    problems: list[str] = []
    last_api_update = _timestamp(state, "last_api_update", problems)
    automation = state.get("automation", AUTOMATION_DEFAULT)
    if not isinstance(automation, bool):
        problems.append(_("'automation' must be true (read the prices from the game) or false (type them)"))
    game_language = _language(None if saved is None else state, "game_language", problems)
    servers = _servers(state, problems)
    interface_language = state.get("interface_language", INTERFACE_LANGUAGE_DEFAULT)
    if interface_language not in INTERFACE_LANGUAGES:
        problems.append(
            _("'interface_language' must be one of these languages: {languages}").format(
                languages=", ".join(INTERFACE_LANGUAGES)
            )
        )
        interface_language = INTERFACE_LANGUAGE_DEFAULT
    _raise_if_problems(state_path, problems)
    config.last_api_update = last_api_update
    config.automation = automation
    config.game_language = game_language
    config.interface_language = interface_language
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
        return INTERFACE_LANGUAGE_DEFAULT
    language = state.get("interface_language")
    return language if isinstance(language, str) and language in INTERFACE_LANGUAGES else INTERFACE_LANGUAGE_DEFAULT


# ---------------------------------------------------------------- writing (state only)
def save_state(config: Config) -> None:
    """Write the program's own state to state.yaml. config.yaml and local.yaml are never written."""
    yaml = YAML()
    yaml.default_flow_style = False
    stream = StringIO()
    stream.write(
        "# State written by the program (not tracked in git). It can be deleted safely: the defaults come back.\n"
    )
    state: dict[str, Any] = {
        "last_api_update": config.last_api_update.isoformat() if config.last_api_update else None,
        "automation": config.automation,  # read prices from the game; switched in the menu
        "game_language": config.game_language,  # switched in the menu
        "interface_language": config.interface_language,  # switched in the menu
    }
    # Only once the player added or removed one: until then, config.yaml's list is followed
    if config.servers != config.default_servers:
        state["servers"] = list(config.servers)
    yaml.dump(state, stream)
    atomic_write_text(get_state_path(), stream.getvalue())
