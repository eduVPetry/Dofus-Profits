"""Fixtures for every test: each runs in its own data folder and backs up into its own folder, and the
real data and backups are watched."""

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))  # add the project root, so "from app import ..." works

from flow_harness import TESTS_LANGUAGE  # noqa: E402

from app.models import backup, i18n  # noqa: E402 (needs the project root on the path)

# Real runtime data locations. Tests must never touch them: they hold the player's own prices.
# The data folders, by item id and by name, and where they were before they moved to data/ (a copy may
# still be there).
_REAL_DATA_DIRS = [
    *(project_root / "data" / d for d in ("game", "prices")),
    *(project_root / base / d for base in ("data", "app") for d in ("servers", "recipes", "game_data")),
    project_root / "config",
]
_REAL_BACKUP_ROOT = backup.DEFAULT_BACKUP_ROOT  # the player's backups: no test adds one


def _snapshot() -> dict[str, tuple[int, int]]:
    """Size and modification time of every file in the real data folders."""
    snap: dict[str, tuple[int, int]] = {}
    for root in _REAL_DATA_DIRS:
        if root.exists():
            for p in root.rglob("*"):
                st = p.stat()
                snap[str(p)] = (st.st_size, st.st_mtime_ns)
    return snap


def _backups() -> set[str]:
    """The backup folders in the player's backup folder (each named after the time it was made)."""
    return {p.name for p in _REAL_BACKUP_ROOT.iterdir()} if _REAL_BACKUP_ROOT.is_dir() else set()


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test inside its own temporary directory, which is also the data root.

    DOFUS_PROFITS_DATA points every data and configuration path at ``tmp_path``
    so no code path can reach the real repository data. The CWD is
    changed too, so a path that ignored the data root would still stay inside
    ``tmp_path`` (and the guard below would notice a write to the repository).
    """
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(tmp_path))
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _no_fsync(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the flush to disk of every save: the tests check what is written, not that it survives a
    power cut. On Windows each flush takes milliseconds, and the window's and the flows' tests save
    tens of thousands of times. A test that patches ``os.fsync`` itself (test_io_utils.py) replaces
    this one."""
    monkeypatch.setattr(os, "fsync", lambda fd: None)


@pytest.fixture(autouse=True)
def _portuguese_interface() -> Iterator[None]:
    """Every test starts with the interface in Portuguese, the language the tests read it in
    (``flow_harness.TESTS_LANGUAGE``), and leaves it so: a test that switches language does not
    change the next one's texts."""
    i18n.set_language(TESTS_LANGUAGE)
    yield
    i18n.set_language(TESTS_LANGUAGE)


@pytest.fixture(autouse=True)
def _isolated_backups(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Back up into a folder of the test's own, outside its data root (a backup inside it is refused)
    instead of the player's backup folder. Returned for tests that look at the backups."""
    root = tmp_path_factory.mktemp("backups")
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_ROOT", root)
    return root


@pytest.fixture(scope="session", autouse=True)
def _real_data_untouched() -> Iterator[None]:
    """Fail the run if any test created, modified or deleted real runtime data, or made a backup in the
    player's backup folder."""
    before, backups_before = _snapshot(), _backups()
    yield
    after = _snapshot()
    assert after == before, (
        "Tests modified real runtime data: "
        f"added={sorted(set(after) - set(before))} removed={sorted(set(before) - set(after))} "
        f"changed={sorted(k for k in set(before) & set(after) if before[k] != after[k])}"
    )
    assert _backups() <= backups_before, f"Tests made backups in {_REAL_BACKUP_ROOT}"
