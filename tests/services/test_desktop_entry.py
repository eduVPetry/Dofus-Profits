"""The application menu's entry (``app/services/desktop_entry.py``) and its script: written where the
desktops read it, starting the window with the Python given, quoted as the specification asks."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from app.models import i18n
from app.models.path_utils import PROGRAM_ICON, REPOSITORY_ROOT
from app.services import desktop_entry

_SCRIPT = REPOSITORY_ROOT / "scripts" / "install_desktop_entry.py"
# The entry is written for Linux: POSIX paths in Exec, and the script refuses other systems
LINUX_ONLY = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")


def _load_module() -> ModuleType:
    """The script, loaded from its file (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("install_desktop_entry", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_module()


@pytest.fixture
def data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The player's data folder, in a temporary folder, in English."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(script, "saved_interface_language", lambda: "en")
    yield tmp_path
    i18n.set_language("en")


def _keys(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines()[1:])


@LINUX_ONLY
def test_the_entry_starts_the_window_with_the_python_given_from_the_repository() -> None:
    text = desktop_entry.entry_text(Path("/env/bin/python"))
    keys = _keys(text)
    assert text.startswith("[Desktop Entry]\n")
    assert keys["Exec"] == f"/env/bin/python {REPOSITORY_ROOT / 'window.py'}"
    assert keys["Path"] == str(REPOSITORY_ROOT)
    assert keys["Icon"] == str(PROGRAM_ICON) and PROGRAM_ICON.is_file()
    assert keys["Name"] == "Dofus Profits"
    assert keys["Type"] == "Application" and keys["Terminal"] == "false"
    assert keys["StartupWMClass"] == desktop_entry.APP_ID


@LINUX_ONLY
def test_the_packages_entry_starts_its_own_program_from_its_folder(
    data_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = Path("/games/DofusProfits/DofusProfits")
    assert desktop_entry.packaged_program() is None
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(program))
    assert desktop_entry.packaged_program() == program
    keys = _keys(desktop_entry.entry_text(program))
    assert (keys["Exec"], keys["Path"]) == (str(program), str(program.parent))
    assert not desktop_entry.installed(program)
    desktop_entry.install(program)
    assert desktop_entry.installed(program)
    assert not desktop_entry.installed(Path("/moved/DofusProfits"))


def test_the_description_is_written_in_every_language() -> None:
    keys = _keys(desktop_entry.entry_text(Path("/env/bin/python")))
    assert keys["Comment"] == desktop_entry.COMMENT
    assert keys["Comment[pt]"] == "Calcule quanto rende manufaturar itens no Dofus"
    assert {key for key in keys if key.startswith("Comment[")} == {
        "Comment[pt]",
        "Comment[fr]",
        "Comment[es]",
        "Comment[de]",
    }


@LINUX_ONLY
def test_a_path_with_spaces_and_special_characters_is_quoted_and_escaped() -> None:
    keys = _keys(desktop_entry.entry_text(Path('/my games/"env"/50%/$bin\\python')))
    # Exec quoting first ("\"", "\$", "\\"), then the string's escaping doubles each backslash
    assert keys["Exec"].startswith('"/my games/\\\\"env\\\\"/50%%/\\\\$bin\\\\\\\\python" ')


def test_the_entry_goes_to_the_default_folder_without_xdg_data_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert desktop_entry.entry_path() == Path.home() / ".local/share/applications/dofus-profits.desktop"
    monkeypatch.setenv("XDG_DATA_HOME", "relative/ignored")
    assert desktop_entry.applications_dir() == Path.home() / ".local/share/applications"


def test_installing_writes_the_entry_and_removing_deletes_it(data_home: Path) -> None:
    path = desktop_entry.install(Path("/env/bin/python"))
    assert path == data_home / "applications" / "dofus-profits.desktop"
    assert path.read_text(encoding="utf-8") == desktop_entry.entry_text(Path("/env/bin/python"))
    assert desktop_entry.uninstall() is True
    assert not path.exists()
    assert desktop_entry.uninstall() is False


def test_in_language_translates_without_changing_the_interface_language() -> None:
    i18n.set_language("en")
    assert i18n.in_language("en", desktop_entry.COMMENT) == desktop_entry.COMMENT
    assert i18n.in_language("fr", desktop_entry.COMMENT) == "Calculez ce que rapporte l'artisanat dans Dofus"
    assert i18n.language() == "en"
    with pytest.raises(ValueError):
        i18n.in_language("xx", "text")


@LINUX_ONLY
def test_the_script_installs_with_its_own_python_then_removes(
    data_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert script.main([]) == 0
    path = data_home / "applications" / "dofus-profits.desktop"
    assert _keys(path.read_text(encoding="utf-8"))["Exec"].startswith(str(Path(sys.executable).absolute()))
    assert f"Added to the application menu: {path}" in capsys.readouterr().out
    assert script.main(["--remove"]) == 0
    assert "Removed from the application menu." in capsys.readouterr().out
    assert script.main(["--remove"]) == 0
    assert "It was not in the application menu." in capsys.readouterr().out


def test_the_script_shows_its_help_and_refuses_other_arguments(
    data_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert script.main(["--help"]) == 0
    assert "--remove" in capsys.readouterr().out
    assert script.main(["--bogus"]) == 2
    assert "unexpected arguments: --bogus" in capsys.readouterr().err
    assert not (data_home / "applications").exists()


def test_the_script_refuses_outside_linux_and_without_pyside6(
    data_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(script.sys, "platform", "win32")
    assert script.main([]) == 1
    assert "for Linux only" in capsys.readouterr().err
    monkeypatch.setattr(script.sys, "platform", "linux")
    monkeypatch.setattr(script.importlib.util, "find_spec", lambda name: None)
    assert script.main([]) == 1
    assert "PySide6 is missing" in capsys.readouterr().err
    assert not (data_home / "applications").exists()


@LINUX_ONLY
def test_the_script_says_when_the_entry_cannot_be_written(data_home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (data_home / "applications").write_text("a file where the folder goes", encoding="utf-8")
    assert script.main([]) == 1
    assert "The application menu's entry was not changed:" in capsys.readouterr().err


@LINUX_ONLY
def test_the_script_speaks_the_saved_language(
    data_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(script, "saved_interface_language", lambda: "pt")
    assert script.main(["--remove"]) == 0
    assert "Não estava no menu de aplicativos." in capsys.readouterr().out
