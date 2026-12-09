"""Program entry point: headless import, startup refresh, error reporting."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import requests
from flow_harness import NOW, App

import main
from app.models.config import load_config
from app.models.path_utils import get_game_recipes_path, get_state_path
from app.services import game_api
from app.services.automation import AutomationAborted, StopCause

ROOT = Path(__file__).resolve().parent.parent


def test_main_imports_without_a_graphical_session() -> None:
    # Importing must not touch the display server (CI has none).
    env = {k: v for k, v in os.environ.items() if k not in {"DISPLAY", "WAYLAND_DISPLAY"}}
    code = (
        "import sys; import main, app.services.auto; "
        "assert 'pyautogui' not in sys.modules and 'pynput' not in sys.modules, sorted(sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with recent recipes, so starting downloads nothing."""
    app = App(monkeypatch)
    app.config.last_api_update = NOW
    app.write_config()
    return app


def test_run_skips_refresh_when_recent_and_reaches_the_menu(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    refreshed: list[bool] = []
    monkeypatch.setattr(main, "download_from_api", lambda: refreshed.append(True))
    app.input.push(["1", "10"])  # server draco, then "Encerrar"

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 0
    assert refreshed == []


def test_the_program_starts_in_the_language_saved_before_reading_anything(
    app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app.config.interface_language = "fr"
    app.write_config()
    app.input.push(["1", "10"])

    with pytest.raises(SystemExit):
        main.run()

    assert "========== Serveur ==========" in capsys.readouterr().out


def test_a_new_player_starts_in_english(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_config()
    state = get_state_path()
    state.write_text(state.read_text(encoding="utf-8").replace("interface_language: pt\n", ""), encoding="utf-8")
    assert "interface_language" not in state.read_text(encoding="utf-8")  # nothing chosen yet
    app.input.push(["1", "10"])

    with pytest.raises(SystemExit):
        main.run()

    out = capsys.readouterr().out
    assert "========== Server ==========" in out and "10. Quit\n" in out
    assert "Program language: English" in out


def test_a_problem_with_the_files_is_told_in_the_language_saved(
    app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app.config.interface_language = "fr"
    app.write_config()
    (tmp_path / "config" / "config.yaml").unlink()

    with pytest.raises(SystemExit):
        main.main()

    assert "fichier de configuration introuvable" in capsys.readouterr().err


def test_run_refreshes_when_stale_and_records_the_time(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.clock.advance(hours=25)
    refreshed: list[bool] = []
    monkeypatch.setattr(main, "download_from_api", lambda: refreshed.append(True))
    app.input.push(["1", "10"])

    with pytest.raises(SystemExit):
        main.run()

    assert refreshed == [True]
    assert load_config().last_api_update == app.clock.current


def test_run_continues_offline_and_keeps_last_api_update(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app.clock.advance(hours=25)
    app.write_recipes("smith", {"Espada": {"level": 10, "recipe": {"Ferro": 3}}})
    before = get_game_recipes_path("smith").read_bytes()

    def offline(session: object, url: str, params: object) -> None:
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(game_api, "make_session", lambda: object())
    monkeypatch.setattr(game_api, "fetch_json", offline)
    app.input.push(["1", "10"])

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 0  # reached the menu and quit normally
    assert load_config().last_api_update == NOW  # unchanged: retried on the next start
    assert get_game_recipes_path("smith").read_bytes() == before
    assert "não foi possível atualizar as receitas" in capsys.readouterr().out


def test_main_reports_corrupt_data_file_and_exits_without_writing(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    config_file = Path("config/config.yaml")
    config_file.write_text("servers: [draco\n", encoding="utf-8")

    with pytest.raises(SystemExit) as excinfo:
        main.main()

    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "não foi alterado" in err
    assert str(config_file.resolve()) in err
    assert config_file.read_text(encoding="utf-8") == "servers: [draco\n"


def test_main_refuses_to_start_with_data_left_in_the_old_folders(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Prices left in app/servers would not be seen; starting would look like an empty program
    old = Path("app/servers/draco/recursos.json")
    old.parent.mkdir(parents=True)
    old.write_text('{"Ferro": {"price": 10}}', encoding="utf-8")
    monkeypatch.setattr(game_api, "download_from_api", lambda: pytest.fail("nothing may be downloaded"))

    with pytest.raises(SystemExit) as excinfo:
        main.main()

    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "data/" in err and str(Path("app/servers").resolve()) in err
    assert old.read_text(encoding="utf-8") == '{"Ferro": {"price": 10}}'  # left as it was
    assert not Path("data/servers").exists()


def test_ctrl_c_during_an_operation_returns_to_the_menu(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(config: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(main, "option3", interrupted)
    app.input.push(["1", "3", "10"])  # server, "Ver preços de recursos" (interrupted), then "Encerrar"

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 0
    assert main.interrupted_message().strip() in capsys.readouterr().out


def test_closed_input_exits_cleanly(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    def closed(prompt: str) -> str:
        raise EOFError

    app.input.push(["1", closed])

    with pytest.raises(SystemExit) as excinfo:
        main.main()

    assert excinfo.value.code == 130
    assert "Encerrando" in capsys.readouterr().out


def test_automation_abort_returns_to_the_menu(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def aborted(config: object) -> None:
        raise AutomationAborted("tecla F8 pressionada", StopCause.ABORT_KEY)

    monkeypatch.setattr(main, "option5", aborted)
    app.input.push(["1", "5", "10"])

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 0
    assert (
        "Automação interrompida: tecla F8 pressionada. Os preços obtidos até aqui foram salvos."
        in capsys.readouterr().out
    )
