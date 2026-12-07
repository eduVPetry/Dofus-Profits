"""Focus under Wayland (Q-08, Q-09): X reports a stale window there, so focus is unknown."""

from __future__ import annotations

import sys

import pytest

from app import desktop, display_server


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
@pytest.mark.parametrize(
    ("wayland_display", "session_type", "expected"),
    [
        ("wayland-1", "wayland", True),
        ("wayland-0", None, True),
        (None, "wayland", True),
        (None, "x11", False),
        (None, None, False),
    ],
)
def test_wayland_session(
    monkeypatch: pytest.MonkeyPatch, wayland_display: str | None, session_type: str | None, expected: bool
) -> None:
    for name, value in (("WAYLAND_DISPLAY", wayland_display), ("XDG_SESSION_TYPE", session_type)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert display_server.wayland_session() is expected


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_focus_is_unknown_under_wayland_without_asking_x(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    backend = desktop.DesktopBackend()
    monkeypatch.setattr(backend, "_x11_active_window", lambda: pytest.fail("X must not be asked under Wayland"))
    assert backend.active_window() is None
