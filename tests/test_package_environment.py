"""The programs the Linux package starts get the system's libraries (app/services/package_environment.py)."""

from __future__ import annotations

import os
import sys

import pytest

from app.services.package_environment import restore_environment

_SET_BY_PYINSTALLER = ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH")


@pytest.fixture(autouse=True)
def _linux_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    for name in _SET_BY_PYINSTALLER:
        monkeypatch.setenv(name, "/the/package")


def test_the_packages_folders_are_not_passed_on() -> None:
    """With any of them, Spectacle, which takes the screen captures on KDE, does not start."""
    restore_environment()
    assert not set(_SET_BY_PYINSTALLER) & set(os.environ)


def test_the_players_own_library_path_is_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/the/players/own")
    restore_environment()
    assert os.environ["LD_LIBRARY_PATH"] == "/the/players/own"
    assert "LD_LIBRARY_PATH_ORIG" not in os.environ


@pytest.mark.parametrize(("platform", "frozen"), [("linux", False), ("win32", True)])
def test_nothing_changes_outside_the_linux_package(
    platform: str, frozen: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", frozen)
    restore_environment()
    assert {os.environ[name] for name in _SET_BY_PYINSTALLER} == {"/the/package"}
