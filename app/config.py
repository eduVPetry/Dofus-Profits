from __future__ import annotations

import re
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from .path_utils import get_absolute_path


@dataclass(slots=True)
class Thresholds:
    item_update_hours: int
    resource_update_hours: int
    scraping_update_hours: int


@dataclass(slots=True)
class Config:
    # Persisted on the YAML file
    servers: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    default_city: str = ""
    professions: list[str] = field(default_factory=list)
    thresholds: Thresholds | None = field(default=None)
    last_scraped: datetime | None = None
    resources_blacklist: list[str] = field(default_factory=list)
    equipment_blacklist: list[str] = field(default_factory=list)
    consumables_blacklist: list[str] = field(default_factory=list)

    # Runtime only
    current_server: str = field(default="", metadata={"persist": False})
    current_city: str = field(default="", metadata={"persist": False})

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Config":
        th_raw = data.get("thresholds") or {}
        thresholds = Thresholds(**th_raw) if th_raw else None

        ls_raw = data.get("last_scraped")
        last_scraped = datetime.fromisoformat(ls_raw) if isinstance(ls_raw, str) and ls_raw else None

        cfg = cls(
            servers=list(data.get("servers", [])),
            cities=list(data.get("cities", [])),
            default_city=data.get("default_city", ""),
            professions=list(data.get("professions", [])),
            thresholds=thresholds,
            last_scraped=last_scraped,
            resources_blacklist=list(data.get("resources_blacklist", [])),
            equipment_blacklist=list(data.get("equipment_blacklist", [])),
            consumables_blacklist=list(data.get("consumables_blacklist", [])),
        )

        # Initialize runtime defaults
        cfg.current_city = cfg.default_city or ""
        cfg.current_server = ""
        return cfg

    def to_dict(self) -> dict[str, Any]:
        return _serialize_dataclass(self)


def _serialize_dataclass(obj: Any) -> Any:
    """Serialize dataclasses (and nested structures) into YAML-friendly builtins."""
    if is_dataclass(obj):
        out: dict[str, Any] = {}
        for f in fields(obj):
            if f.metadata.get("persist", True):
                value = getattr(obj, f.name)
                out[f.name] = _serialize_dataclass(value)
        return out
    elif isinstance(obj, datetime):
        return obj.isoformat()
    elif isinstance(obj, (list, tuple)):
        return [_serialize_dataclass(v) for v in obj]
    elif isinstance(obj, dict):
        return {k: _serialize_dataclass(v) for k, v in obj.items()}
    else:
        return obj


def load_config() -> Config:
    """
    Carrega a configuração do YAML e retorna um objeto Config.
    Usa ruamel.yaml (modo seguro) e UTF-8.
    """
    yaml = YAML(typ="safe")
    yaml.allow_unicode = True

    path = get_absolute_path(Path("config/config.yaml"))
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.load(f) or {}

    return Config.from_dict(raw)


def save_config(config: Config) -> None:
    """
    Salva o objeto Config no arquivo YAML.
    Mantém formatação legível e suporte a Unicode.
    """
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.allow_unicode = True
    yaml.default_flow_style = False
    yaml.width = 120
    yaml.explicit_start = False
    yaml.explicit_end = False
    yaml.preserve_quotes = True

    data = config.to_dict()

    stream = StringIO()
    yaml.dump(data, stream)
    text = stream.getvalue()

    text = re.sub(r"(?m)(?<=\n)(?=\w)", "\n", text)

    path = get_absolute_path(Path("config/config.yaml"))
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
