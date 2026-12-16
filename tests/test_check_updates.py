"""The check for dependency updates (``scripts/check_updates.py``): what it reports, that it asks at
most once a week when a push runs it, and that it never stops the push. uv is faked: no network."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import time
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
HEADER = "# Regenerate: uv pip compile requirements.txt --generate-hashes -o constraints.txt (keep these three lines)\n"
PINNED = HEADER + "idna==3.21 \\\n    --hash=sha256:00\nurllib3==2.8.0 \\\n    --hash=sha256:01\n"
NEWER = PINNED.replace("2.8.0", "2.8.1")
DAY = 24 * 3600


def _load_module() -> ModuleType:
    """The script, loaded from its file (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("check_updates", ROOT / "scripts" / "check_updates.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_module()


class FakeUv:
    """Stands in for subprocess.run: answers with ``output``, or raises ``error``."""

    def __init__(self) -> None:
        self.output = NEWER
        self.code = 0
        self.error: Exception | None = None
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(command, self.code, self.output, "no network" if self.code else "")


@pytest.fixture
def uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeUv:
    fake = FakeUv()
    constraints = tmp_path / "constraints.txt"
    constraints.write_text(PINNED, encoding="utf-8")
    monkeypatch.setattr(script, "CONSTRAINTS", constraints)
    monkeypatch.setattr(script, "STAMP", tmp_path / ".cache" / "updates-checked")
    monkeypatch.setattr(script.subprocess, "run", fake)
    return fake


def _checked(days_ago: float) -> None:
    script.STAMP.parent.mkdir(exist_ok=True)
    script.STAMP.touch()
    moment = time.time() - days_ago * DAY
    os.utime(script.STAMP, (moment, moment))


def test_the_real_constraints_give_a_command_that_writes_nothing() -> None:
    command = script.upgrade_command((ROOT / "constraints.txt").read_text(encoding="utf-8"))
    assert command[:3] == ["uv", "pip", "compile"]
    assert "--upgrade" in command and "overrides.txt" in command
    assert "-o" not in command and "constraints.txt" not in command


def test_only_the_packages_that_change_are_listed(uv: FakeUv, capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main([]) == 0
    printed = capsys.readouterr().out
    assert "urllib3: 2.8.0 -> 2.8.1" in printed
    assert "idna" not in printed
    assert script.CONSTRAINTS.read_text(encoding="utf-8") == PINNED


def test_nothing_newer(uv: FakeUv, capsys: pytest.CaptureFixture[str]) -> None:
    uv.output = PINNED
    assert script.main([]) == 0
    assert "up to date" in capsys.readouterr().out


def test_packages_added_removed_and_pinned_twice() -> None:
    old = script.pins("a==1 ; sys_platform == 'linux'\na==2 ; sys_platform == 'win32'\nb==1\n")
    new = script.pins("a==2\nc==1\n")
    assert script.differences(old, new) == ["a: 1, 2 -> 2", "b: 1 -> none", "c: none -> 1"]


@pytest.mark.parametrize(("days_ago", "asks"), [(6, False), (8, True), (-1, True)])
def test_weekly_asks_again_after_a_week(uv: FakeUv, days_ago: float, asks: bool) -> None:
    _checked(days_ago)
    assert script.main(["--weekly"]) == 0
    assert bool(uv.commands) is asks


def test_without_weekly_it_always_asks(uv: FakeUv) -> None:
    _checked(0)
    assert script.main([]) == 0
    assert uv.commands


@pytest.mark.parametrize(
    "error", [None, FileNotFoundError("uv"), subprocess.TimeoutExpired("uv", 60)], ids=["code", "no uv", "timeout"]
)
def test_a_failed_check_never_stops_a_push_and_is_tried_again(
    uv: FakeUv, error: Exception | None, capsys: pytest.CaptureFixture[str]
) -> None:
    uv.code, uv.error = 2, error
    assert script.main(["--weekly"]) == 0
    assert "could not be checked" in capsys.readouterr().out
    assert not script.STAMP.exists()
    assert script.main([]) == 1


def test_an_empty_answer_is_a_failure(uv: FakeUv) -> None:
    uv.output = ""
    assert script.main([]) == 1
