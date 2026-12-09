"""Fixtures for every test: each runs in its own data folder, and the real data is watched."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))  # add the project root, so "from app import ..." works

# Real runtime data locations. Tests must never touch them: they hold the player's own prices.
# Both the data folders and where they were before they moved to data/ (a copy may still be there).
_REAL_DATA_DIRS = [project_root / base / d for base in ("data", "app") for d in ("servers", "recipes", "game_data")] + [
    project_root / "config"
]


def _snapshot() -> dict[str, tuple[int, int]]:
    """Size and modification time of every file in the real data folders."""
    snap: dict[str, tuple[int, int]] = {}
    for root in _REAL_DATA_DIRS:
        if root.exists():
            for p in root.rglob("*"):
                st = p.stat()
                snap[str(p)] = (st.st_size, st.st_mtime_ns)
    return snap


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


@pytest.fixture(scope="session", autouse=True)
def _real_data_untouched() -> Iterator[None]:
    """Fail the run if any test created, modified or deleted real runtime data."""
    before = _snapshot()
    yield
    after = _snapshot()
    assert after == before, (
        "Tests modified real runtime data: "
        f"added={sorted(set(after) - set(before))} removed={sorted(set(before) - set(after))} "
        f"changed={sorted(k for k in set(before) & set(after) if before[k] != after[k])}"
    )
