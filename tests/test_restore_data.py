"""Restoring a backup (``app/models/backup.py``) and its script: the same files back, nothing changed
unless the whole backup is good, and the data replaced kept in a backup of its own."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from app.models import backup as backup_module
from app.models.backup import BackupError, backup, restore
from app.models.io_utils import DataFileWriteError
from app.views.window_lock import lock_single_window, window_lock_path

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "restore_data.py"
PRICES = "data/prices/draco/resources.json"
# Bytes, with both kinds of line end: a restored file is the same on every system
FILES = {
    PRICES: b'{"1": {"price": 10}}\r\n',
    "data/game/items.en.json": b"{}\n",
    "config/config.yaml": b"servers: [draco]\n",
    "config/state.yaml": b"game_language: fr\n",
}


def _load_module() -> ModuleType:
    """The restore script, loaded from its file (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("restore_data", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_module()


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A data root with a little data, and the script kept to the test's own folder."""
    root = tmp_path / "root"
    for rel, content in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(content)
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(root))
    monkeypatch.setattr(script, "DEFAULT_BACKUP_ROOT", tmp_path / "safety")
    monkeypatch.setattr(script, "window_lock_path", lambda: tmp_path / "window.lock")
    return root


@pytest.fixture
def saved(root: Path, tmp_path: Path) -> Path:
    """A backup of that data."""
    backup(root, tmp_path / "saved")
    return tmp_path / "saved"


def _hashes(folder: Path) -> dict[str, str]:
    """Every file's SHA-256 under ``folder``, by its path."""
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in folder.rglob("*")
        if p.is_file() and p.name != "MANIFEST.json"
    }


def test_damaged_data_is_restored_as_it_was(root: Path, saved: Path, tmp_path: Path) -> None:
    before = _hashes(root)
    (root / PRICES).write_bytes(b"{not json")
    (root / "config/state.yaml").unlink()
    damaged = _hashes(root)

    restored, previous = restore(saved, tmp_path / "safety")

    assert set(restored) == set(FILES)
    assert _hashes(root) == before
    assert previous is not None and previous.name.endswith("-before-restore")
    assert _hashes(previous) == damaged  # even the damaged data can be had back


def test_files_the_backup_does_not_have_are_left_alone(root: Path, saved: Path, tmp_path: Path) -> None:
    newer = root / "data/prices/talkasha/resources.json"
    newer.parent.mkdir()
    newer.write_bytes(b"{}")

    restore(saved, tmp_path / "safety")

    assert newer.read_bytes() == b"{}"


def test_into_an_empty_folder_there_is_nothing_to_keep(
    saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(tmp_path / "new"))

    _, previous = restore(saved, tmp_path / "safety")

    assert previous is None and not (tmp_path / "safety").exists()
    assert (tmp_path / "new" / PRICES).read_bytes() == FILES[PRICES]


@pytest.mark.parametrize("form", ["relative", "absolute", "folder"])
def test_only_the_files_named_are_restored(root: Path, saved: Path, tmp_path: Path, form: str) -> None:
    for rel in FILES:
        (root / rel).write_bytes(b"changed")
    name = {"relative": PRICES, "absolute": str(root / PRICES), "folder": "data/prices"}[form]

    restored, _ = restore(saved, tmp_path / "safety", [name])

    assert restored == [PRICES]
    assert (root / PRICES).read_bytes() == FILES[PRICES]
    assert (root / "config/state.yaml").read_bytes() == b"changed"


def test_a_file_the_backup_does_not_have_is_refused(root: Path, saved: Path, tmp_path: Path) -> None:
    with pytest.raises(BackupError, match="does not have this file: data/price"):
        restore(saved, tmp_path / "safety", [PRICES, "data/price"])  # not a part of a folder's name
    assert not (tmp_path / "safety").exists()


@pytest.mark.parametrize(
    "damage, error",
    [
        (lambda saved: (saved / PRICES).write_bytes(b"{}"), "is damaged: " + PRICES),
        (lambda saved: (saved / PRICES).unlink(), "cannot be read: " + PRICES),
        (lambda saved: (saved / "MANIFEST.json").unlink(), "not a backup"),
        (lambda saved: (saved / "MANIFEST.json").write_text("{", encoding="utf-8"), "not a backup"),
        (lambda saved: (saved / "MANIFEST.json").write_text("[1]", encoding="utf-8"), "not a backup"),
        (lambda saved: (saved / "MANIFEST.json").write_text("{}", encoding="utf-8"), "not a backup"),
    ],
)
def test_a_damaged_backup_changes_nothing(root: Path, saved: Path, tmp_path: Path, damage: object, error: str) -> None:
    assert callable(damage)
    damage(saved)
    (root / "config/state.yaml").write_bytes(b"newer")
    before = _hashes(root)

    with pytest.raises(BackupError, match=error):
        restore(saved, tmp_path / "safety")

    assert _hashes(root) == before and not (tmp_path / "safety").exists()


@pytest.mark.parametrize(
    "rel",
    [
        "../outside.json",
        "data/prices/../../../outside.json",
        "data/prices/..\\..\\outside.json",
        "/data/prices/a.json",
        "C:/data/prices/a.json",
        "data/prices/a.json:stream",
        "data/prices//a.json",
        "data/prices_old/a.json",
        "window.py",
    ],
)
def test_a_file_outside_the_data_is_refused(root: Path, saved: Path, tmp_path: Path, rel: str) -> None:
    (saved / "MANIFEST.json").write_text(json.dumps({rel: "0" * 64}), encoding="utf-8")
    before = _hashes(root)

    with pytest.raises(BackupError, match="does not use"):
        restore(saved, tmp_path / "safety")

    assert _hashes(root) == before


def test_nothing_changes_when_the_current_data_cannot_be_kept(root: Path, saved: Path, tmp_path: Path) -> None:
    (root / PRICES).write_bytes(b"newer")
    (tmp_path / "safety").write_bytes(b"a file where the folder should be")

    with pytest.raises(BackupError, match="could not be backed up first"):
        restore(saved, tmp_path / "safety")

    assert (root / PRICES).read_bytes() == b"newer"


@pytest.mark.parametrize("empty", [False, True])
def test_a_restore_cut_short_says_so(
    root: Path, saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, empty: bool
) -> None:
    if empty:
        monkeypatch.setenv("DOFUS_PROFITS_DATA", str(tmp_path / "new"))

    def full_disk(path: Path, content: bytes) -> None:
        raise DataFileWriteError(path, "disk full")

    monkeypatch.setattr(backup_module, "atomic_write", full_disk)

    with pytest.raises(BackupError, match="only part of the files.*disk full") as error:
        restore(saved, tmp_path / "safety")

    assert ("before-restore" in str(error.value)) is not empty


def test_a_file_that_does_not_match_after_writing_is_an_error(
    root: Path, saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backup_module, "atomic_write", lambda path, content: path.write_bytes(b"?"))

    with pytest.raises(BackupError, match="The check of the copied file failed"):
        restore(saved, tmp_path / "safety")


# ---------------------------------------------------------------- the script
def test_the_script_restores_and_says_where_the_previous_data_is(
    root: Path, saved: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / PRICES).write_bytes(b"{not json")
    (root / "config/state.yaml").write_bytes(b"{not yaml")  # the language it speaks cannot be read: English

    assert script.main([str(saved)]) == 0

    assert (root / PRICES).read_bytes() == FILES[PRICES]
    out = capsys.readouterr().out
    assert f"Data restored: 4 files checked, from {saved}" in out
    (previous,) = (tmp_path / "safety").iterdir()
    assert f"The data as it was before is in {previous}" in out


def test_the_script_does_not_restore_under_an_open_window(
    root: Path, saved: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "config/state.yaml").unlink()
    window = lock_single_window(script.window_lock_path())
    assert window is not None

    assert script.main([str(saved)]) == 1
    assert "Dofus Profits is open" in capsys.readouterr().err
    assert not (root / "config/state.yaml").exists()

    window.unlock()
    assert script.main([str(saved)]) == 0
    assert lock_single_window(script.window_lock_path()) is not None  # let go of when done


def test_the_script_explains_itself_and_reports_what_is_wrong(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "config/state.yaml").unlink()

    assert script.main(["--help"]) == 0
    assert "Usage: python scripts/restore_data.py FOLDER [FILE ...]" in capsys.readouterr().out
    assert script.main([]) == 2
    assert "The backup's folder is missing." in capsys.readouterr().err
    assert script.main(["--all"]) == 2
    assert "unexpected arguments: --all" in capsys.readouterr().err
    assert script.main([str(tmp_path / "nowhere")]) == 1
    assert "Data not restored: The folder is not a backup" in capsys.readouterr().err


def test_the_lock_is_in_the_temporary_folder() -> None:
    assert window_lock_path().name == "dofus-profits.lock"
