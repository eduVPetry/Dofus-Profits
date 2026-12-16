"""Under Wayland the game (XWayland) pastes from the X clipboard: copies must go through xclip."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import pyperclip
import pytest

from app.models.i18n import _
from app.services import clipboard

LINUX_ONLY = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")


def _session(monkeypatch: pytest.MonkeyPatch, *, wayland: bool, display: bool) -> None:
    """Pretend to run under Wayland or X, or neither."""
    for name, value in (("WAYLAND_DISPLAY", "wayland-1" if wayland else None), ("DISPLAY", ":0" if display else None)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)


@LINUX_ONLY
@pytest.mark.parametrize(
    ("wayland", "display", "expected"),
    [(True, True, True), (False, True, False), (True, False, False), (False, False, False)],
    ids=["wayland+xwayland", "x11", "pure-wayland", "none"],
)
def test_x_clipboard_needed(monkeypatch: pytest.MonkeyPatch, wayland: bool, display: bool, expected: bool) -> None:
    _session(monkeypatch, wayland=wayland, display=display)
    assert clipboard.x_clipboard_needed() is expected


@LINUX_ONLY
def test_missing_xclip_is_reported_under_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch, wayland=True, display=True)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert clipboard.problem() == _(clipboard.XCLIP_MISSING)


def test_no_problem_outside_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch, wayland=False, display=True)
    assert clipboard.problem() is None


def _fake_xclip(monkeypatch: pytest.MonkeyPatch, folder: Path, script: str) -> None:
    """Put a shell script in xclip's place; the real clipboard is never touched."""
    program = folder / "xclip"
    program.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    for name in ("copy", "paste"):
        monkeypatch.setattr(pyperclip, name, lambda *text: pytest.fail("pyperclip must not be used"))


@LINUX_ONLY
@pytest.mark.parametrize("wayland", [True, False], ids=["wayland", "x11"])
def test_the_clipboard_goes_through_xclip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, wayland: bool) -> None:
    _session(monkeypatch, wayland=wayland, display=True)
    held = tmp_path / "held"
    _fake_xclip(
        monkeypatch,
        tmp_path,
        f'[ "$1 $2" = "-selection clipboard" ] || exit 1\n[ "$3" = "-o" ] && cat "{held}" || cat > "{held}"',
    )

    clipboard.copy("Poção de Cura")

    assert held.read_text(encoding="utf-8") == "Poção de Cura"
    assert clipboard.paste() == "Poção de Cura"


@LINUX_ONLY
def test_an_empty_clipboard_is_no_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _session(monkeypatch, wayland=True, display=True)
    _fake_xclip(monkeypatch, tmp_path, "echo 'Error: target STRING not available' >&2; exit 1")
    assert clipboard.paste() == ""


@LINUX_ONLY
def test_a_copy_that_xclip_fails_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _session(monkeypatch, wayland=True, display=True)
    _fake_xclip(monkeypatch, tmp_path, "cat > /dev/null; exit 1")
    with pytest.raises(pyperclip.PyperclipException, match="could not copy"):
        clipboard.copy("x")


@LINUX_ONLY
def test_a_copy_does_not_wait_for_the_xclip_left_serving_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _session(monkeypatch, wayland=True, display=True)
    _fake_xclip(monkeypatch, tmp_path, "cat > /dev/null; sleep 5 &")
    begun = time.monotonic()
    clipboard.copy("x")
    assert time.monotonic() - begun < 2


@LINUX_ONLY
def test_an_xclip_that_never_answers_is_given_up(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _session(monkeypatch, wayland=True, display=True)
    _fake_xclip(monkeypatch, tmp_path, "exec sleep 30")
    monkeypatch.setattr(clipboard, "XCLIP_SECONDS", 0.1)

    with pytest.raises(pyperclip.PyperclipException):  # the error the price dialogs show
        clipboard.copy("x")
    with pytest.raises(pyperclip.PyperclipException):
        clipboard.paste()


def test_pyperclip_is_used_without_xclip(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch, wayland=False, display=True)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    copied: list[str] = []
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(pyperclip, "paste", lambda: "anterior")

    clipboard.copy("x")

    assert copied == ["x"] and clipboard.paste() == "anterior"
