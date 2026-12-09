"""Configuration (PER-04, CFG-01, CFG-02, CFG-04).

Three files under ``<data root>/config`` (see app/models/path_utils.py):

* ``config.yaml`` — shared settings, tracked in git. **Never written by the program.**
* ``local.yaml``  — per-user settings written by the user, git-ignored: e-mail
  addresses. Optional.
* ``state.yaml``  — per-user state written by the program, git-ignored: the time
  of the last API refresh, and whether prices are read from the game (D-22, switched
  in the menu). Optional. Versions before Phase 6 kept ``last_scraped`` in
  ``config.yaml``; a value left there is ignored (owner, 2026-12-08).

The names said scraping until 2026-12-08, though the program only ever used the API
(owner): ``last_scraped`` and ``thresholds.scraping_update_hours`` are still read
(``OLD_NAMES``), and state.yaml gets the new name the next time it is written.

Every file is validated when loaded, and each problem is reported in Portuguese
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

from .io_utils import CorruptDataFileError, DataFileReadError, InvalidDataError, atomic_write_text
from .path_utils import get_config_path, get_local_config_path, get_state_path
from .professions import PROFESSION_TO_ITEM_TYPE

# The notification account (owner decision D-12): every installation sends from it.
SENDER = "dofusprofits@gmail.com"


@dataclass(frozen=True, slots=True)
class Thresholds:
    item_update_hours: int
    resource_update_hours: int
    api_update_hours: int


@dataclass(frozen=True, slots=True)
class NotificationSettings:
    """Who receives e-mail notifications. Read only from the per-user, git-ignored file (CFG-03).

    The sender is fixed (``SENDER``, owner decision D-12).
    """

    recipients: tuple[str, ...]


# D-22: reading prices from the game is the player's choice. It stays on by default until the first
# release (Phase 16), when the default becomes manual entry.
AUTOMATION_DEFAULT = True


@dataclass(slots=True)
class Config:
    servers: list[str] = field(default_factory=list)
    professions: list[str] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=lambda: Thresholds(12, 2, 24))
    last_api_update: datetime | None = None
    resources_blacklist: list[str] = field(default_factory=list)
    equipment_blacklist: list[str] = field(default_factory=list)
    consumables_blacklist: list[str] = field(default_factory=list)
    notifications: NotificationSettings | None = None
    automation: bool = AUTOMATION_DEFAULT  # read prices from the game (state.yaml); False: typed (D-22)

    # Runtime only
    current_server: str = ""


# ---------------------------------------------------------------- reading
def _read_yaml_mapping(path: Path, *, required: bool) -> dict[str, Any] | None:
    yaml = YAML(typ="safe")
    yaml.allow_unicode = True
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.load(f) or {}
    except FileNotFoundError as exc:
        if not required:
            return None
        raise DataFileReadError(path, "arquivo de configuração não encontrado") from exc
    except UnicodeDecodeError as exc:
        raise CorruptDataFileError(path, f"o arquivo não está em UTF-8 ({exc.reason})") from exc
    except YAMLError as exc:
        raise CorruptDataFileError(path, f"YAML inválido ({exc})") from exc
    except OSError as exc:
        raise DataFileReadError(path, f"não foi possível ler o arquivo ({exc})") from exc

    if not isinstance(raw, dict):
        raise CorruptDataFileError(path, f"esperado um mapeamento YAML, encontrado {type(raw).__name__}")
    return raw


def _raise_if_problems(path: Path, problems: list[str]) -> None:
    if problems:
        raise InvalidDataError(path, "; ".join(problems))


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _text_list(raw: dict[str, Any], key: str, problems: list[str], *, required: bool) -> list[str]:
    value = raw.get(key)
    if value is None and not required:
        return []
    if not isinstance(value, list) or not all(_is_text(v) for v in value) or (required and not value):
        problems.append(f"'{key}' deve ser uma lista {'não vazia ' if required else ''}de textos")
        return []
    return [str(v) for v in value]


def _timestamp(raw: dict[str, Any], key: str, problems: list[str]) -> datetime | None:
    value = raw.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, datetime):  # CFG-02: an unquoted ISO date is parsed by YAML itself
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    problems.append(f"'{key}' deve ser uma data ISO 8601 (ex.: 2026-12-07T12:00:00)")
    return None


_THRESHOLD_KEYS = ("item_update_hours", "resource_update_hours", "api_update_hours")

# New name -> the old one, still read; a file with both uses the new one (owner, 2026-12-08)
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
    value = raw.get("thresholds")
    if not isinstance(value, dict):
        problems.append(f"'thresholds' deve ser um mapeamento com {', '.join(_THRESHOLD_KEYS)}")
        return Thresholds(0, 0, 0)
    value = _with_new_names(value)
    unknown = sorted(set(value) - set(_THRESHOLD_KEYS))
    if unknown:
        problems.append(f"'thresholds' tem chaves desconhecidas: {', '.join(map(str, unknown))}")
    hours: list[int] = []
    for key in _THRESHOLD_KEYS:
        v = value.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            problems.append(f"'thresholds.{key}' deve ser um número inteiro de horas maior que zero")
            v = 0
        hours.append(v)
    return Thresholds(*hours)


def _parse_shared(raw: dict[str, Any], path: Path) -> Config:
    problems: list[str] = []
    servers = _text_list(raw, "servers", problems, required=True)
    professions = _text_list(raw, "professions", problems, required=True)
    unknown = [p for p in professions if p not in PROFESSION_TO_ITEM_TYPE]  # CFG-04: one list of professions
    if unknown:
        problems.append(
            f"profissões sem receitas conhecidas: {', '.join(unknown)} "
            f"(conhecidas: {', '.join(PROFESSION_TO_ITEM_TYPE)})"
        )
    config = Config(
        servers=servers,
        professions=professions,
        thresholds=_thresholds(raw, problems),
        resources_blacklist=_text_list(raw, "resources_blacklist", problems, required=False),
        equipment_blacklist=_text_list(raw, "equipment_blacklist", problems, required=False),
        consumables_blacklist=_text_list(raw, "consumables_blacklist", problems, required=False),
    )
    _raise_if_problems(path, problems)
    return config


def _is_address(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value) is not None


def _notifications(section: object, path: Path) -> NotificationSettings | None:
    if section is None:
        return None
    if not isinstance(section, dict):
        raise InvalidDataError(path, "'notifications' deve ser um mapeamento com 'recipients'")
    sender = section.get("sender")
    if sender is not None and sender != SENDER:
        # Files made from the earlier template have a 'sender'; the same address is harmless.
        raise InvalidDataError(path, f"o remetente é fixo ({SENDER}); remova 'notifications.sender'")
    recipients = section.get("recipients")
    if not isinstance(recipients, list) or not recipients or not all(_is_address(r) for r in recipients):
        raise InvalidDataError(path, "'notifications.recipients' deve ser uma lista não vazia de endereços de e-mail")
    return NotificationSettings(recipients=tuple(str(r) for r in recipients))


def load_config() -> Config:
    shared_path = get_config_path()
    shared = _read_yaml_mapping(shared_path, required=True)
    assert shared is not None  # required=True never returns None
    config = _parse_shared(shared, shared_path)

    local_path = get_local_config_path()
    local = _read_yaml_mapping(local_path, required=False) or {}
    config.notifications = _notifications(local.get("notifications"), local_path)
    state_path = get_state_path()
    state = _with_new_names(_read_yaml_mapping(state_path, required=False) or {})
    problems: list[str] = []
    last_api_update = _timestamp(state, "last_api_update", problems)
    automation = state.get("automation", AUTOMATION_DEFAULT)
    if not isinstance(automation, bool):
        problems.append("'automation' deve ser true (ler os preços do jogo) ou false (digitá-los)")
    _raise_if_problems(state_path, problems)
    config.last_api_update = last_api_update
    config.automation = automation

    return config


# ---------------------------------------------------------------- writing (state only)
def save_state(config: Config) -> None:
    """Write the program's own state to state.yaml. config.yaml and local.yaml are never written."""
    yaml = YAML()
    yaml.default_flow_style = False
    stream = StringIO()
    stream.write(
        "# Estado gravado pelo programa (não versionado). Pode ser apagado com segurança: os valores padrão voltam.\n"
    )
    yaml.dump(
        {
            "last_api_update": config.last_api_update.isoformat() if config.last_api_update else None,
            "automation": config.automation,  # read prices from the game (D-22); switched in the menu
        },
        stream,
    )
    atomic_write_text(get_state_path(), stream.getvalue())
