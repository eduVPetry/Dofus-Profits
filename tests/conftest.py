"""Fixtures for every test: each runs in its own data folder, and the real data is watched."""

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

# No test needs a screen. Set here, before any test file loads Qt, so each file also runs alone on a
# computer without one
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))  # add the project root, so "from app import ..." works

import isolation  # noqa: E402, F401 (first: it keeps the program away from the real data)
from fakes import TESTS_LANGUAGE  # noqa: E402

from app.models import i18n  # noqa: E402 (needs the project root on the path)
from app.models.path_utils import user_data_dir  # noqa: E402

# Real runtime data locations. Tests must never touch them: they hold the player's own prices.
_REAL_DATA_DIRS = [project_root / "data", project_root / "config", user_data_dir()]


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


@pytest.fixture(autouse=True)
def _no_fsync(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the flush to disk of every save: the tests check what is written, not that it survives a
    power cut. On Windows each flush takes milliseconds, and the window's and the flows' tests save
    tens of thousands of times. A test that patches ``os.fsync`` itself (test_io_utils.py) replaces
    this one."""
    monkeypatch.setattr(os, "fsync", lambda fd: None)


@pytest.fixture(autouse=True)
def _tests_language() -> Iterator[None]:
    """Every test starts with the interface in English, the language the tests read it in
    (``fakes.TESTS_LANGUAGE``), and leaves it so: a test that switches language does not
    change the next one's texts."""
    i18n.set_language(TESTS_LANGUAGE)
    yield
    i18n.set_language(TESTS_LANGUAGE)


@pytest.fixture(autouse=True)
def _fresh_icon_loader() -> Iterator[None]:
    """Every test starts without the items' pictures' loader, which reads the pictures of the data
    folder of the test that made it. Only reset when a test loaded it: Qt stays out of the others."""
    yield
    module = sys.modules.get("app.views.item_icons")
    if module is not None:
        module.reset_icon_loader()


@pytest.fixture(scope="session")
def qt() -> "QApplication":
    """The Qt application, one for the process, with the program's fonts. Without them, what a test
    measures depends on the system, and on which tests the worker ran before: the offscreen platform
    finds no font at all on Windows, and Qt then draws every letter as a box as wide as it is tall.
    Imported here: Qt stays out of the tests that do not use it."""
    from PySide6.QtWidgets import QApplication

    from app.views import theme

    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    theme.load_fonts(application)
    return application


@pytest.fixture(autouse=True)
def _windows_destroyed() -> Iterator[None]:
    """Destroy the windows a test leaves. Python never collects them (their signals' functions refer
    back to them), and each theme change dresses every widget there is: after two hundred tests,
    40 000 of them, for minutes on Windows."""
    yield
    widgets = sys.modules.get("PySide6.QtWidgets")
    if widgets is None or widgets.QApplication.instance() is None:
        return
    import shiboken6

    for window in widgets.QApplication.topLevelWidgets():
        # One with a parent goes with it, maybe already
        if shiboken6.isValid(window) and window.parent() is None:
            shiboken6.delete(window)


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
