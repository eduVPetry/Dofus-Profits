"""JSON/CSV persistence with atomic writes and explicit failure modes.

Reading never creates files. The outcomes are kept distinct:

* file does not exist          -> empty result (``{}`` / ``[]``)
* JSON file empty or invalid   -> ``CorruptDataFileError`` (a truncated write looks like this)
* JSON content has wrong shape -> ``InvalidDataError``
* file cannot be read (OSError)-> ``DataFileReadError``

Writing goes through ``atomic_write_text``: the new content is written to a
temporary file in the destination directory, flushed and fsynced, then moved
over the destination with ``os.replace``. An interrupted write leaves the
previous file intact.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import stat
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from .dofus_types import MARKETS, GameItem, IdRecipeEntry, ItemEntry, ItemId, RecipeEntry, ResourceEntry


# ------------ Errors ------------
class DataFileError(Exception):
    """A persisted data file could not be used. Carries the offending path."""

    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail


class DataFileReadError(DataFileError):
    """The file exists but could not be read (permissions, I/O error, is a directory...)."""


class CorruptDataFileError(DataFileError):
    """The file exists but its content cannot be parsed (empty, truncated or invalid)."""


class InvalidDataError(DataFileError):
    """The file parses, but its content does not have the expected structure."""


class DataFileWriteError(DataFileError):
    """The file could not be written. The previous version, if any, is intact."""


# ------------ Atomic write ------------
_IS_WINDOWS = os.name == "nt"
_REPLACE_RETRIES = 5
_REPLACE_RETRY_DELAY_S = 0.1


def _replace(src: str, dst: Path) -> None:
    """``os.replace``, retried a few times when Windows reports the destination busy."""
    # On Windows, os.replace fails with PermissionError while another process
    # (antivirus, indexer, editor) briefly holds the destination open.
    for attempt in range(_REPLACE_RETRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if not _IS_WINDOWS or attempt == _REPLACE_RETRIES - 1:
                raise
            time.sleep(_REPLACE_RETRY_DELAY_S)


def _fsync_directory(directory: Path) -> None:
    """Persist the rename itself (POSIX). Best effort: not supported on Windows."""
    if _IS_WINDOWS:
        return
    with contextlib.suppress(OSError):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_write_text(path: Path, text: str, *, newline: str | None = None) -> None:
    """Atomically replace ``path`` with ``text`` (UTF-8).

    ``newline`` has the same meaning as in ``open()``. Raises ``DataFileWriteError``
    on failure; the previous content of ``path`` is never truncated.
    """
    path = Path(path)
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        # mkstemp creates the file with mode 0600; keep the permissions users expect.
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        os.chmod(tmp_name, mode)
        _replace(tmp_name, path)
        tmp_name = None
    except OSError as exc:
        raise DataFileWriteError(path, f"não foi possível gravar o arquivo ({exc})") from exc
    finally:
        if tmp_name is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
    _fsync_directory(path.parent)


# ------------ Reading helpers ------------
def _read_text(path: Path) -> str | None:
    """Return the file content, or ``None`` if the file does not exist."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise CorruptDataFileError(path, f"o arquivo não está em UTF-8 ({exc.reason})") from exc
    except OSError as exc:
        raise DataFileReadError(path, f"não foi possível ler o arquivo ({exc})") from exc


# ------------ JSON ------------
def load_data(filename: Path) -> dict[str, Any]:
    """Load a JSON object from ``filename``.

    Returns ``{}`` if the file does not exist (without creating it). Raises a
    ``DataFileError`` subclass if it exists but cannot be used.
    """
    path = Path(filename)
    text = _read_text(path)
    if text is None:
        return {}
    if not text.strip():
        raise CorruptDataFileError(path, "o arquivo está vazio (provavelmente uma gravação interrompida)")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CorruptDataFileError(path, f"JSON inválido na linha {exc.lineno}, coluna {exc.colno}: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise CorruptDataFileError(path, f"esperado um objeto JSON, encontrado {type(data).__name__}")
    return data


def save_data(data: dict[str, Any], filename: Path) -> None:
    """Atomically save ``data`` as JSON. Serialisation happens before the file is touched."""
    text = json.dumps(data, indent=4, ensure_ascii=False)
    atomic_write_text(Path(filename), text)


def save_by_id(data: Mapping[ItemId, object], filename: Path) -> None:
    """Atomically save records keyed by item id, in id order; JSON writes the ids as text."""
    save_data({str(item_id): data[item_id] for item_id in sorted(data)}, filename)


# ------------ Validation of the typed stores ------------
_MAX_REPORTED_PROBLEMS = 10


def _is_int(value: object) -> bool:
    """True for an int that is not a bool (JSON's true would otherwise pass)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    """True for an int or a float that is not a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_timestamp(value: object) -> bool:
    """True for an ISO date-time string."""
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


# Field -> (the check of its value, what is expected, in the user's words). One rule per field
# of the record's TypedDict in dofus_types; tests/test_io_utils.py keeps them alike.
Rules = dict[str, tuple[Callable[[object], bool], str]]


def _check_fields(
    name: str, entry: object, rules: Rules, problems: list[str], *, required: frozenset[str] = frozenset()
) -> None:
    """Check one record against ``rules`` (field -> test) and its ``required`` fields;
    each problem is added to ``problems`` with the record's name.
    """
    if not isinstance(entry, dict):
        problems.append(f"[{name}]: esperado um objeto, encontrado {type(entry).__name__}")
        return
    for key in sorted(required - entry.keys()):
        problems.append(f"[{name}]: campo '{key}' ausente")
    for key, (predicate, expected) in rules.items():
        if key in entry and not predicate(entry[key]):
            problems.append(f"[{name}].{key}: esperado {expected}, encontrado {entry[key]!r}")


def _raise_if_problems(path: Path, problems: list[str]) -> None:
    """Raise one error listing the first problems found in ``path``, if there is any."""
    if problems:
        shown = problems[:_MAX_REPORTED_PROBLEMS]
        more = len(problems) - len(shown)
        detail = "; ".join(shown) + (f"; e mais {more} problema(s)" if more else "")
        raise InvalidDataError(path, f"conteúdo com estrutura inesperada: {detail}")


_ITEM_RULES: Rules = {
    "sell_price": (_is_int, "inteiro"),
    "craft_cost": (_is_int, "inteiro"),
    "profit": (_is_int, "inteiro"),
    "roi": (_is_number, "número"),
    "time_updated": (_is_timestamp, "data ISO 8601"),
    "suspicious_reading": (_is_timestamp, "data ISO 8601"),
}

_RESOURCE_RULES: Rules = {
    "price": (_is_int, "inteiro"),
    "time_updated": (_is_timestamp, "data ISO 8601"),
    "suspicious_reading": (_is_timestamp, "data ISO 8601"),
}


def _is_recipe(value: object) -> bool:
    """True for a mapping of ingredient names to whole quantities."""
    return isinstance(value, dict) and all(isinstance(k, str) and _is_int(q) for k, q in value.items())


_RECIPE_RULES: Rules = {
    "recipe": (_is_recipe, "objeto {recurso: quantidade inteira}"),
    "level": (lambda v: v is None or _is_int(v), "inteiro ou null"),
}


def load_items(path: Path) -> dict[str, ItemEntry]:
    """A profession's item prices, every record checked; a wrong file raises naming it."""
    data = load_data(path)
    problems: list[str] = []
    for name, entry in data.items():
        _check_fields(name, entry, _ITEM_RULES, problems)
    _raise_if_problems(Path(path), problems)
    return cast(dict[str, ItemEntry], data)


def load_recipes(path: Path) -> dict[str, RecipeEntry]:
    """A profession's recipes, every record checked; a wrong file raises naming it."""
    data = load_data(path)
    problems: list[str] = []
    for name, entry in data.items():
        _check_fields(name, entry, _RECIPE_RULES, problems, required=RecipeEntry.__required_keys__)
    _raise_if_problems(Path(path), problems)
    return cast(dict[str, RecipeEntry], data)


def load_resources(path: Path) -> dict[str, ResourceEntry]:
    """A server's resource prices, every record checked; a wrong file raises naming it."""
    data = load_data(path)
    problems: list[str] = []
    for name, entry in data.items():
        _check_fields(name, entry, _RESOURCE_RULES, problems)
    _raise_if_problems(Path(path), problems)
    return cast(dict[str, ResourceEntry], data)


# ------------ Keyed by the game's item id ------------
def _is_id(value: object) -> bool:
    """True for an item id as JSON stores it: digits only."""
    return isinstance(value, str) and value.isascii() and value.isdigit()


def _is_id_recipe(value: object) -> bool:
    """True for a mapping of ingredient ids to whole quantities."""
    return isinstance(value, dict) and all(_is_id(k) and _is_int(q) for k, q in value.items())


_GAME_ITEM_RULES: Rules = {
    "name": (lambda v: isinstance(v, str) and bool(v), "texto não vazio"),
    "market": (lambda v: v in MARKETS, " ou ".join(MARKETS)),
    "level": (_is_int, "inteiro"),
    "type": (lambda v: isinstance(v, str), "texto"),
}

_ID_RECIPE_RULES: Rules = {
    "recipe": (_is_id_recipe, "objeto {id do ingrediente: quantidade inteira}"),
}


def _load_by_id(path: Path, rules: Rules, required: frozenset[str]) -> dict[ItemId, Any]:
    """A file of records keyed by item id, every key and record checked; a wrong file raises naming it."""
    data = load_data(path)
    problems: list[str] = []
    for key, entry in data.items():
        if not _is_id(key):
            problems.append(f"[{key}]: esperado o id numérico de um item")
        _check_fields(key, entry, rules, problems, required=required)
    _raise_if_problems(Path(path), problems)
    return {int(key): entry for key, entry in data.items()}


def load_game_items(path: Path) -> dict[ItemId, GameItem]:
    """The game's catalogue by item id; ``{}`` before the first download."""
    return _load_by_id(path, _GAME_ITEM_RULES, GameItem.__required_keys__)


def load_game_recipes(path: Path) -> dict[ItemId, IdRecipeEntry]:
    """A profession's recipes by item id, the ingredients' ids as numbers too."""
    recipes = _load_by_id(path, _ID_RECIPE_RULES, IdRecipeEntry.__required_keys__)
    for entry in recipes.values():
        entry["recipe"] = {int(ingredient): quantity for ingredient, quantity in entry["recipe"].items()}
    return recipes


def load_item_prices(path: Path) -> dict[ItemId, ItemEntry]:
    """A profession's item prices by item id, every record checked as ``load_items`` does."""
    return _load_by_id(path, _ITEM_RULES, frozenset())


def load_resource_prices(path: Path) -> dict[ItemId, ResourceEntry]:
    """A server's resource prices by item id, every record checked as ``load_resources`` does."""
    return _load_by_id(path, _RESOURCE_RULES, frozenset())


# ------------ CSV ------------
def load_csv_data(filename: Path) -> list[str]:
    """
    Load the first column of a CSV file (with header) as a list of strings.
    Returns [] if the file does not exist (without creating it) or is empty.
    """
    path = Path(filename)
    text = _read_text(path)
    if text is None:
        return []

    reader = csv.DictReader(io.StringIO(text, newline=""))
    fieldnames = reader.fieldnames
    if not fieldnames:
        return []

    column = fieldnames[0]
    try:
        return [row[column] for row in reader if row.get(column)]
    except csv.Error as exc:
        raise CorruptDataFileError(path, f"CSV inválido ({exc})") from exc


def save_csv_data(items: list[dict[str, Any]], filename: Path, *, fields: list[str] | None = None) -> None:
    """Write ``items`` as CSV atomically, with ``fields`` as the columns (default: the first row's keys)."""
    if not items:
        print(f"No data to write for {filename}")
        return

    fieldnames = fields or list(items[0].keys())

    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for item in items:
        writer.writerow({k: item.get(k, "") for k in fieldnames})

    atomic_write_text(Path(filename), buffer.getvalue(), newline="")
