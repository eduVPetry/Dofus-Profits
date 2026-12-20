"""What the window downloads: the recipes, at start or when the player asks, and the names in another
game language."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fakes import NOW, SERVER, App
from PySide6.QtWidgets import QApplication
from window_harness import RANKED, cost_shown, language_code, starting_window, window_rows

from app.controllers import recipes
from app.models.config import load_config
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_game_items_path, get_item_prices_path
from app.services.game_api import ApiError
from app.views.window import RankingWindow


# ---------------------------------------------------------------- the recipe update at start
def test_recent_recipes_are_not_downloaded_again(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window.downloads.update_recipes_if_old()

    assert not window.updating_recipes and window.panel.log.toPlainText() == ""
    assert window.servers.server.isEnabled() and cost_shown(window, "A") == 400


def test_old_recipes_are_downloaded_with_the_window_locked_and_empty(qt: QApplication, app: App) -> None:
    app.write_config()  # state.yaml is written next to it
    app.clock.advance(hours=1)
    seen: dict[str, object] = {}

    def download() -> None:
        # Nothing is ranked or typed while the recipes are replaced, and a download is not stopped
        seen["locked"] = not (
            window.servers.server.isEnabled() or window.panel.update_prices.isEnabled() or window.panel.stop.isEnabled()
        )
        seen["shown"] = window.tab.table.shown()
        app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Ferro": 100}}})

    window = starting_window(app, download)
    window.downloads.update_recipes_if_old()

    assert seen == {"locked": True, "shown": {}}
    assert not window.updating_recipes and window.servers.server.isEnabled() and not window.panel.stop.isEnabled()
    assert cost_shown(window, "A") == 100  # the files were read again
    assert window.panel.log.toPlainText() == "Updating the recipes from the API…\nRecipes updated from the API."
    assert load_config().last_api_update == app.clock.current


def test_an_unreachable_api_keeps_the_local_recipes(qt: QApplication, app: App) -> None:
    def offline() -> None:
        raise ApiError("failed to download equipamentos (ConnectionError: sem rede)")

    window = starting_window(app, offline)
    window.downloads.update_recipes_if_old()

    # The warning, word for word
    assert window.panel.log.toPlainText().splitlines()[1:] == [
        "Warning: the recipes could not be updated from the API: failed to download equipamentos "
        "(ConnectionError: sem rede).",
        "The local data was kept and will be used. It will be tried again next time the program starts.",
    ]
    assert window.statusBar().currentMessage().startswith("Warning: the recipes could not be updated")
    assert cost_shown(window, "A") == 400 and window.servers.server.isEnabled()
    assert app.config.last_api_update is None  # the next start tries again


def test_a_state_file_that_cannot_be_written_is_explained(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)
    window = starting_window(app, lambda: None)

    window.downloads.update_recipes_if_old()

    assert window.panel.log.toPlainText().splitlines()[1:] == [
        "Error in a data file. The recipe update was interrupted, and the file below was not changed.",
        f"File: {Path('config/state.yaml')}",
        "Problem: disco cheio",
        "Fix the file, or put back a copy of it if you kept one.",
    ]
    assert cost_shown(window, "A") == 400 and window.servers.server.isEnabled()


def test_an_unexpected_error_in_the_download_unlocks_the_window(
    qt: QApplication, app: App, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise RuntimeError("C:\\Users\\jogador\\segredo")

    window = starting_window(app, broken)
    window.downloads.update_recipes_if_old()

    log = window.panel.log.toPlainText()
    assert "an unexpected error" in log and "segredo" not in log  # the details are only logged (see error_reports.py)
    assert "the recipe update failed" in caplog.text
    assert cost_shown(window, "A") == 400 and window.servers.server.isEnabled()
    assert app.config.last_api_update is None


def test_closing_during_the_download_waits_for_it(qt: QApplication, app: App) -> None:
    app.write_config()
    pending: list[Callable[[], None]] = []
    window = starting_window(app, lambda: None, pending)
    window.show()
    window.downloads.update_recipes_if_old()

    assert not window.close() and window.isVisible()
    assert window.statusBar().currentMessage() == "The window closes when the download ends."

    pending.pop()()  # the download ends

    assert not window.isVisible()
    assert load_config().last_api_update == app.clock.current


def test_a_broken_data_file_after_the_download_stays_in_the_status_bar(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "smith")

    def download() -> None:
        path.write_text("{not json", encoding="utf-8")

    window = starting_window(app, download)
    window.downloads.update_recipes_if_old()

    assert window.panel.log.toPlainText().splitlines()[1:3] == [
        "Recipes updated from the API.",
        "Error in a data file. The data was not loaded, and the file below was not changed.",
    ]
    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert window.tab.table.shown() == {RANKED: ["Chapéu"]} and window.servers.server.isEnabled()  # the tailor's


# ---------------------------------------------------------------- the recipe update asked for
def test_a_recipe_update_is_refused_while_the_last_download_is_recent(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    app.write_config()
    app.clock.advance(hours=2)
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window.menus.settings_menu.aboutToShow.emit()

    assert window.menus.recipes_action.text() == "Update the recipes from the API now (possible again in 10 h 00 min)"
    assert not window.menus.recipes_action.isEnabled()
    window.downloads.request_recipes_update()  # as from a shortcut, or a menu left open past the end of the wait
    assert window.statusBar().currentMessage() == "The recipes can be updated from the API again in 10 h 00 min."
    assert not window.updating_recipes


def test_a_recipe_update_asked_for_runs_as_at_start(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    app.write_config()
    app.clock.advance(hours=12)
    pending: list[Callable[[], None]] = []
    window = starting_window(
        app, lambda: app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Ferro": 7}}}), pending
    )
    window.menus.settings_menu.aboutToShow.emit()
    assert window.menus.recipes_action.isEnabled()

    window.menus.recipes_action.trigger()

    # Locked and empty meanwhile, the settings too
    assert window.updating_recipes and window.tab.table.shown() == {}
    assert window.tab.table.empty_text == "Updating the recipes from the API…"
    assert not (
        window.servers.server.isEnabled()
        or window.menus.thresholds_action.isEnabled()
        or window.menus.recipes_action.isEnabled()
    )
    pending.pop()()
    assert window.panel.log.toPlainText() == "Updating the recipes from the API…\nRecipes updated from the API."
    assert cost_shown(window, "A") == 7 and window.menus.thresholds_action.isEnabled()
    assert load_config().last_api_update == app.clock.current
    assert not window.menus.recipes_action.isEnabled()  # until the cooldown is over again


def test_a_failed_recipe_update_asked_for_says_why(qt: QApplication, app: App) -> None:
    def offline() -> None:
        raise ApiError("sem rede")

    window = starting_window(app, offline)
    window.downloads.request_recipes_update()

    assert window.panel.log.toPlainText().splitlines()[1:] == [
        "The recipes could not be updated from the API: sem rede. The local data was kept."
    ]
    assert window.menus.recipes_action.text() == "Update the recipes from the API now (possible again in 30 minutes)"


# ---------------------------------------------------------------- the game's language
def _choose_language(window: RankingWindow, name: str) -> None:
    """Choose a game language by its name, as Preferences' Save does."""
    window.downloads.choose_game_language(language_code(name))


def test_choosing_another_game_language_shows_its_names_and_keeps_the_prices(qt: QApplication, app: App) -> None:
    app.write_config()
    app.name_in("en", {"A": "A in English"})  # on disk since an earlier change
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))
    before = window_rows(window)

    _choose_language(window, "English")

    assert window.panel.log.toPlainText() == (
        "Game language: English. The item names are in that language; the prices were kept."
    )
    assert app.config.game_language == "en" and window.servers.server.isEnabled()
    renamed = {
        group: [("[A in English]", *row[1:]) if row[0] == "[A]" else row for row in rows]
        for group, rows in before.items()
    }
    assert window_rows(window) == renamed  # the same prices, by the new name
    assert load_config().game_language == "en"

    _choose_language(window, "Português")  # and back

    assert window_rows(window) == before


def test_choosing_the_same_game_language_changes_nothing(qt: QApplication, app: App) -> None:
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    _choose_language(window, "Português")

    assert window.panel.log.toPlainText() == "" and window.servers.server.isEnabled()


def test_a_game_language_not_on_disk_is_downloaded_with_the_window_locked(qt: QApplication, app: App) -> None:
    app.write_config()
    get_game_items_path("es").unlink()
    pending: list[Callable[[], None]] = []
    asked: list[str] = []

    def names(language: str) -> None:
        asked.append(language)
        app.name_in(language, {"A": "A en español"})

    window = starting_window(app, lambda: pytest.fail("the recipes may not be downloaded"), pending, names)

    _choose_language(window, "Español")

    assert window.updating_recipes and window.tab.table.shown() == {}
    assert {page.table.empty_text for page in window.pages.values()} == {"Downloading the item names in Español…"}
    assert not (
        window.servers.server.isEnabled()
        or window.panel.stop.isEnabled()
        or window.menus.preferences_action.isEnabled()
    )
    pending.pop()()
    assert asked == ["es"]
    assert window.panel.log.toPlainText() == (
        "Downloading the item names in Español…\n"
        "Game language: Español. The item names are in that language; the prices were kept."
    )
    assert window.servers.server.isEnabled() and window.menus.preferences_action.isEnabled()
    assert load_config().game_language == "es" and cost_shown(window, "A en español") == 400

    _choose_language(window, "Português")
    _choose_language(window, "Español")  # both on disk now

    assert asked == ["es"] and not pending


@pytest.mark.parametrize(
    "error, said",
    [
        (
            ApiError("sem rede"),
            "The item names in Español could not be downloaded: sem rede. The language stays Português.",
        ),
        (
            RuntimeError("segredo"),
            "The item names in Español could not be downloaded: an unexpected error. The language stays Português.",
        ),
        (
            DataFileWriteError(Path("data/game/items.es.json"), "disco cheio"),
            "Error in a data file. The language change was interrupted, and the file below was not changed.",
        ),
    ],
    ids=["offline", "unexpected", "full-disk"],
)
def test_a_game_language_that_cannot_be_downloaded_is_not_chosen(
    qt: QApplication, app: App, error: Exception, said: str
) -> None:
    get_game_items_path("es").unlink()

    def names(language: str) -> None:
        raise error

    window = starting_window(app, lambda: pytest.fail("the recipes may not be downloaded"), names=names)

    _choose_language(window, "Español")

    assert window.panel.log.toPlainText().splitlines()[1] == said and "segredo" not in window.panel.log.toPlainText()
    assert window.statusBar().currentMessage() == said
    assert app.config.game_language == "pt" and cost_shown(window, "A") == 400 and window.servers.server.isEnabled()


def test_a_game_language_that_cannot_be_saved_is_not_shown_as_chosen(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    _choose_language(window, "Français")

    assert app.config.game_language == "pt"
    assert window.panel.log.toPlainText().splitlines()[0] == (
        "Error in a data file. The language change was interrupted, and the file below was not changed."
    )
    assert "Problem: disco cheio" in window.panel.log.toPlainText()
    assert window.servers.server.isEnabled()


def test_the_game_language_cannot_change_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window._lock(True)
    assert not window.menus.preferences_action.isEnabled()  # where the game's language is chosen
    window._lock(False)
    assert window.menus.preferences_action.isEnabled()
