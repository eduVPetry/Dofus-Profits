"""Configuration (PER-04, CFG-01, CFG-02, CFG-04).

Three files under ``<data root>/config`` (see app/path_utils.py):

* ``config.yaml`` — shared settings, tracked in git. **Never written by the program.**
* ``local.yaml``  — per-user settings written by the user, git-ignored: e-mail
  addresses, and optionally a different ``default_city``. Optional.
* ``state.yaml``  — per-user state written by the program, git-ignored: the time
  of the last API refresh. Optional. Older versions kept ``last_scraped`` in
  ``config.yaml``; that value is still read when ``state.yaml`` has none.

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
from .mailer import SENDER
from .path_utils import get_config_path, get_local_config_path, get_state_path
from .scraping import PROFESSION_TO_ITEM_TYPE


@dataclass(frozen=True, slots=True)
class Thresholds:
    item_update_hours: int
    resource_update_hours: int
    scraping_update_hours: int


@dataclass(frozen=True, slots=True)
class NotificationSettings:
    """Who receives e-mail notifications. Read only from the per-user, git-ignored file (CFG-03).

    The sender is fixed (``app.mailer.SENDER``, owner decision D-12).
    """

    recipients: tuple[str, ...]


@dataclass(slots=True)
class Config:
    servers: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    default_city: str = ""
    professions: list[str] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=lambda: Thresholds(12, 2, 24))
    last_scraped: datetime | None = None
    resources_blacklist: list[str] = field(default_factory=list)
    equipment_blacklist: list[str] = field(default_factory=list)
    consumables_blacklist: list[str] = field(default_factory=list)
    notifications: NotificationSettings | None = None

    # Runtime only
    current_server: str = ""
    current_city: str = ""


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


_THRESHOLD_KEYS = ("item_update_hours", "resource_update_hours", "scraping_update_hours")


def _thresholds(raw: dict[str, Any], problems: list[str]) -> Thresholds:
    value = raw.get("thresholds")
    if not isinstance(value, dict):
        problems.append(f"'thresholds' deve ser um mapeamento com {', '.join(_THRESHOLD_KEYS)}")
        return Thresholds(0, 0, 0)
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
    cities = _text_list(raw, "cities", problems, required=True)
    professions = _text_list(raw, "professions", problems, required=True)
    unknown = [p for p in professions if p not in PROFESSION_TO_ITEM_TYPE]  # CFG-04: one list of professions
    if unknown:
        problems.append(
            f"profissões sem receitas conhecidas: {', '.join(unknown)} "
            f"(conhecidas: {', '.join(PROFESSION_TO_ITEM_TYPE)})"
        )
    default_city = raw.get("default_city")
    if not _is_text(default_city):
        problems.append("'default_city' deve ser um texto")
        default_city = ""
    config = Config(
        servers=servers,
        cities=cities,
        default_city=str(default_city),
        professions=professions,
        thresholds=_thresholds(raw, problems),
        last_scraped=_timestamp(raw, "last_scraped", problems),  # legacy location, see state.yaml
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
    if "default_city" in local:
        if not _is_text(local["default_city"]):
            raise InvalidDataError(local_path, "'default_city' deve ser um texto")
        config.default_city = str(local["default_city"])

    if config.default_city not in config.cities:
        where = local_path if "default_city" in local else shared_path
        raise InvalidDataError(
            where, f"'default_city' ({config.default_city}) não está em 'cities' ({', '.join(config.cities)})"
        )

    state_path = get_state_path()
    state = _read_yaml_mapping(state_path, required=False) or {}
    problems: list[str] = []
    last_scraped = _timestamp(state, "last_scraped", problems)
    _raise_if_problems(state_path, problems)
    if last_scraped is not None:
        config.last_scraped = last_scraped  # otherwise keep the legacy value from config.yaml

    config.current_city = config.default_city
    return config


# ---------------------------------------------------------------- writing (state only)
def save_state(config: Config) -> None:
    """Write the program's own state to state.yaml. config.yaml and local.yaml are never written."""
    yaml = YAML()
    yaml.default_flow_style = False
    stream = StringIO()
    stream.write("# Estado gravado pelo programa (não versionado). Pode ser apagado com segurança.\n")
    yaml.dump({"last_scraped": config.last_scraped.isoformat() if config.last_scraped else None}, stream)
    atomic_write_text(get_state_path(), stream.getvalue())
