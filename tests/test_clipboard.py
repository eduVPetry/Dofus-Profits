"""Under Wayland the game (XWayland) pastes from the X clipboard: copies must go through xclip."""

from __future__ import annotations

import shutil
import sys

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


@LINUX_ONLY
def test_copies_go_through_xclip_under_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch, wayland=True, display=True)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/xclip")
    monkeypatch.setattr(clipboard, "_configured", False)
    chosen: list[str] = []
    copied: list[str] = []
    monkeypatch.setattr(pyperclip, "set_clipboard", chosen.append)
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(pyperclip, "paste", lambda: "anterior")

    clipboard.copy("Poção de Cura")
    assert clipboard.paste() == "anterior"

    assert chosen == ["xclip"]  # chosen once, before the first copy
    assert copied == ["Poção de Cura"]


def test_default_backend_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch, wayland=False, display=True)
    monkeypatch.setattr(clipboard, "_configured", False)
    chosen: list[str] = []
    monkeypatch.setattr(pyperclip, "set_clipboard", chosen.append)
    monkeypatch.setattr(pyperclip, "copy", lambda text: None)
    clipboard.copy("x")
    assert chosen == []
