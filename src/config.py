from __future__ import annotations
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime
from typing import Optional, List
from io import StringIO
import os
import re
import sys
from ruamel.yaml import YAML


@dataclass(slots=True)
class Thresholds:
    equipment_update_hours: int
    resource_update_hours: int
    scraping_update_hours: int

@dataclass(slots=True)
class Config:
    # Persisted on the YAML file
    servers: List[str] = field(default_factory=list)
    cities: List[str] = field(default_factory=list)
    default_city: str = ""
    professions: List[str] = field(default_factory=list)
    thresholds: Optional[Thresholds] = field(default=None)
    last_scraped: Optional[datetime] = None
    resource_blacklist: List[str] = field(default_factory=list)
    equipment_blacklist: List[str] = field(default_factory=list)

    # Runtime only
    current_server: Optional[str] = field(default=None, metadata={"persist": False})
    current_city: str = field(default="", metadata={"persist": False})

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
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
            resource_blacklist=list(data.get("resource_blacklist", [])),
            equipment_blacklist=list(data.get("equipment_blacklist", [])),
        )

        # Initialize runtime defaults
        cfg.current_city = cfg.default_city or ""
        cfg.current_server = None
        return cfg

    def to_dict(self) -> dict:
        return _serialize_dataclass(self)


def _serialize_dataclass(obj):
    """Serialize dataclasses (and nested structures) into YAML-friendly builtins."""
    if is_dataclass(obj):
        out = {}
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


def get_resource_path(relative_path):
    """Return the absolute path of a resource."""
    if hasattr(sys, "_MEIPASS"):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def load_config(path=None) -> Config:
    """
    Carrega a configuração do YAML e retorna um objeto Config.
    Usa ruamel.yaml (modo seguro) e UTF-8.
    """
    if path is None:
        path = get_resource_path("src/config/config.yaml")

    yaml = YAML(typ="safe")
    yaml.allow_unicode = True

    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.load(f)

    return Config.from_dict(raw)


def save_config(config: Config, path=None) -> None:
    """
    Salva o objeto Config no arquivo YAML.
    Mantém formatação legível e suporte a Unicode.
    """
    if path is None:
        path = get_resource_path("src/config/config.yaml")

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

    text = re.sub(r'(?m)(?<=\n)(?=\w)', '\n', text)

    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
