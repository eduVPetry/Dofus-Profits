"""JSON persistence with atomic writes and explicit failure modes.

Reading never creates files. The outcomes are kept distinct:

* file does not exist          -> empty result (``{}``)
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
import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from .dofus_types import MARKETS, GameItem, IdRecipeEntry, ItemEntry, ItemId, ResourceEntry
from .i18n import N_, _


# ------------ Errors ------------
class DataFileError(Exception):
    """A persisted data file could not be used. Carries the offending path."""

    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail


def data_file_error_text(error: DataFileError, stopped: str) -> str:
    """A data-file error as the player reads it: the file, the problem and what to do about
    it. ``stopped`` says what did not happen; the file itself was not written."""
    return _(
        "Error in a data file. {0}, and the file below was not changed.\n"
        "File: {1}\n"
        "Problem: {2}\n"
        "Fix the file, or put back a copy of it if you kept one."
    ).format(stopped, error.path, error.detail)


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


def atomic_write_text(path: Path, text: str, *, private: bool = False) -> None:
    """Atomically replace ``path`` with ``text`` (UTF-8), as ``atomic_write`` does."""
    atomic_write(path, text, private=private)


def atomic_write(path: Path, content: str | bytes, *, private: bool = False) -> None:
    """Atomically replace ``path`` with ``content``: text in UTF-8, or bytes exactly as given.
    A ``private`` file can be read only by the player, even if it could be read by others before
    (on Windows, the folder's permissions decide).

    Raises ``DataFileWriteError`` on failure; the previous content of ``path`` is never truncated.
    """
    path = Path(path)
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            # Text gets the system's line ends, as a file opened for text would
            f.write(content if isinstance(content, bytes) else content.replace("\n", os.linesep).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        # mkstemp creates the file with mode 0600, as a private one stays; others keep the permissions users expect.
        if not private:
            mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
            os.chmod(tmp_name, mode)
        _replace(tmp_name, path)
        tmp_name = None
    except OSError as exc:
        raise DataFileWriteError(path, _("the file could not be written ({error})").format(error=exc)) from exc
    finally:
        if tmp_name is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
    _fsync_directory(path.parent)


def _restore(path: Path, backup: Path | None) -> None:
    """Put ``path`` back as it was: its ``backup``, or no file when there was none. Best effort."""
    with contextlib.suppress(OSError):
        if backup is None:
            path.unlink(missing_ok=True)
        else:
            _replace(str(backup), path)


def atomic_write_together(folder: Path, contents: Mapping[Path, str]) -> None:
    """Replace every file of ``contents`` (path -> text), all inside ``folder``, or none of them.

    Everything that needs disk space, the new files and copies of the old ones, is first written to
    a temporary folder beside them; only then are the files replaced, one quick rename each. If a
    rename fails, those already replaced are put back. Raises ``DataFileWriteError`` on failure.
    Only the program being killed during the renames can leave new files beside old ones.
    """
    current = folder  # the file an error is about
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder, prefix=".new.", ignore_cleanup_errors=True) as staging:
            staged: list[tuple[Path, Path, Path | None]] = []  # destination, new content, copy of the old
            for number, (path, text) in enumerate(contents.items()):
                current = path
                path.parent.mkdir(parents=True, exist_ok=True)
                new, backup = Path(staging, f"{number}.new"), None
                atomic_write_text(new, text)
                if path.exists():
                    backup = Path(staging, f"{number}.old")
                    shutil.copy2(path, backup)
                    shutil.copymode(path, new)
                staged.append((path, new, backup))

            replaced: list[tuple[Path, Path | None]] = []
            try:
                for path, new, backup in staged:
                    current = path
                    _replace(str(new), path)
                    replaced.append((path, backup))
            except BaseException:
                for path, backup in reversed(replaced):
                    _restore(path, backup)
                raise
    except DataFileWriteError as exc:  # names the temporary file: name the real one
        raise DataFileWriteError(current, exc.detail) from exc
    except OSError as exc:
        raise DataFileWriteError(current, _("the file could not be written ({error})").format(error=exc)) from exc
    for directory in {path.parent for path in contents}:
        _fsync_directory(directory)


# ------------ Reading helpers ------------
def _read_text(path: Path) -> str | None:
    """Return the file content, or ``None`` if the file does not exist."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise CorruptDataFileError(path, _("the file is not in UTF-8 ({reason})").format(reason=exc.reason)) from exc
    except OSError as exc:
        raise DataFileReadError(path, _("the file could not be read ({error})").format(error=exc)) from exc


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
        raise CorruptDataFileError(path, _("the file is empty (probably an interrupted write)"))
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CorruptDataFileError(
            path,
            _("Invalid JSON at line {line}, column {column}: {problem}").format(
                line=exc.lineno, column=exc.colno, problem=exc.msg
            ),
        ) from exc
    if not isinstance(data, dict):
        raise CorruptDataFileError(path, _("expected a JSON object, found {kind}").format(kind=type(data).__name__))
    return data


def save_data(data: dict[str, Any], filename: Path) -> None:
    """Atomically save ``data`` as JSON. Serialisation happens before the file is touched."""
    atomic_write_text(Path(filename), _json_text(data))


def _json_text(data: dict[str, Any]) -> str:
    """``data`` as the JSON text the files hold."""
    return json.dumps(data, indent=4, ensure_ascii=False)


def _by_id_text(data: Mapping[ItemId, object]) -> str:
    """Records keyed by item id as JSON text, in id order; JSON writes the ids as text."""
    return _json_text({str(item_id): data[item_id] for item_id in sorted(data)})


def save_by_id(data: Mapping[ItemId, object], filename: Path) -> None:
    """Atomically save records keyed by item id, in id order; JSON writes the ids as text."""
    atomic_write_text(Path(filename), _by_id_text(data))


def save_all_by_id(folder: Path, files: Mapping[Path, Mapping[ItemId, object]]) -> None:
    """Save several files of records keyed by item id, all inside ``folder``: every one, or none when
    one fails (``atomic_write_together``)."""
    atomic_write_together(folder, {path: _by_id_text(data) for path, data in files.items()})


# ------------ Validation of the typed stores ------------
_MAX_REPORTED_PROBLEMS = 10


def _is_int(value: object) -> bool:
    """True for an int that is not a bool (JSON's true would otherwise pass)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_timestamp(value: object) -> bool:
    """True for an ISO date-time string."""
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


# The item price files' fields renamed since they were first written: old name -> new
_RENAMED_ITEM_FIELDS = {"sell_price": "price"}

# Field -> (the check of its value, what is expected, in the user's words). One rule per field
# of the record's TypedDict in dofus_types; tests/models/test_io_utils.py keeps them alike.
Rules = dict[str, tuple[Callable[[object], bool], str]]


def _check_fields(
    name: str, entry: object, rules: Rules, problems: list[str], *, required: frozenset[str] = frozenset()
) -> None:
    """Check one record against ``rules`` (field -> test) and its ``required`` fields;
    each problem is added to ``problems`` with the record's name.
    """
    if not isinstance(entry, dict):
        problems.append(_("[{name}]: expected an object, found {kind}").format(name=name, kind=type(entry).__name__))
        return
    for key in sorted(required - entry.keys()):
        problems.append(_("[{name}]: field '{key}' missing").format(name=name, key=key))
    for key, (predicate, expected) in rules.items():
        if key in entry and not predicate(entry[key]):
            problems.append(
                _("[{name}].{key}: expected {expected}, found {value}").format(
                    name=name, key=key, expected=_(expected), value=repr(entry[key])
                )
            )


def _raise_if_problems(path: Path, problems: list[str]) -> None:
    """Raise one error listing the first problems found in ``path``, if there is any."""
    if problems:
        shown = problems[:_MAX_REPORTED_PROBLEMS]
        more = len(problems) - len(shown)
        detail = "; ".join(shown) + (_("; and {count} more problem(s)").format(count=more) if more else "")
        raise InvalidDataError(path, _("content with an unexpected structure: {detail}").format(detail=detail))


_PRICE_RULES: Rules = {
    "price": (_is_int, N_("whole number")),
    "time_updated": (_is_timestamp, N_("ISO 8601 date")),
    "suspicious_reading": (_is_timestamp, N_("ISO 8601 date")),
}


# ------------ Keyed by the game's item id ------------
def _is_id(value: object) -> bool:
    """True for an item id as JSON stores it: digits only."""
    return isinstance(value, str) and value.isascii() and value.isdigit()


def _is_id_recipe(value: object) -> bool:
    """True for a mapping of ingredient ids to whole quantities."""
    return isinstance(value, dict) and all(_is_id(k) and _is_int(q) for k, q in value.items())


_GAME_ITEM_RULES: Rules = {
    "name": (lambda v: isinstance(v, str) and bool(v), N_("non-empty text")),
    # TRANSLATORS: the markets as the files write them: keep the six words in English
    "market": (
        lambda v: v in MARKETS,
        N_("equipment or resources or consumables or runes or souls or creatures"),
    ),
    "level": (_is_int, N_("whole number")),
    "type": (lambda v: isinstance(v, str), N_("text")),
    "set": (lambda v: isinstance(v, str), N_("text")),
    "single": (lambda v: isinstance(v, bool), N_("true or false")),
    "icon": (_is_int, N_("whole number")),
}

_ID_RECIPE_RULES: Rules = {
    "recipe": (_is_id_recipe, N_("object {ingredient id: whole quantity}")),
}


def _load_by_id(
    path: Path, rules: Rules, required: frozenset[str], renamed: Mapping[str, str] | None = None
) -> dict[ItemId, Any]:
    """A file of records keyed by item id, every key and record checked; a wrong file raises naming it.
    ``renamed`` maps a field's old name to its new one: a record written before the rename has the
    field renamed before it is checked (where it has both, the new one is kept), and the file takes
    the new name the next time it is saved."""
    data = load_data(path)
    problems: list[str] = []
    for key, entry in data.items():
        if renamed and isinstance(entry, dict):
            for old, new in renamed.items():
                if old in entry:
                    value = entry.pop(old)
                    entry.setdefault(new, value)
        if not _is_id(key):
            problems.append(_("[{key}]: expected an item's numeric id").format(key=key))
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
    """A profession's item prices by item id, every record checked."""
    return _load_by_id(path, _PRICE_RULES, frozenset(), _RENAMED_ITEM_FIELDS)


def load_resource_prices(path: Path) -> dict[ItemId, ResourceEntry]:
    """A server's resource prices by item id, every record checked."""
    return _load_by_id(path, _PRICE_RULES, frozenset())
