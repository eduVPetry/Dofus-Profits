"""Settings: what is chosen there is saved and used at once, or refused; the dialog's tabs and fields."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
import shiboken6
from fakes import App
from PySide6.QtWidgets import QApplication, QDialog
from window_harness import choose_sort, open_window, table_rows

from app.controllers import settings as settings_controller
from app.models.config import (
    API_COOLDOWN_HOURS,
    NotificationOptions,
    NotificationSettings,
    ReadingOptions,
    Thresholds,
    load_config,
)
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_state_path
from app.views import settings_dialog as settings_dialog_module
from app.views.ranking_table import PRICE_AGE
from app.views.settings_choice import ChosenSettings
from app.views.settings_dialog import NOTIFICATIONS_TAB, READING_TAB, THRESHOLDS_TAB, SettingsDialog
from app.views.update_questions import how_prices_come


# ---------------------------------------------------------------- opened from the window
def test_the_settings_cannot_change_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = open_window(app)

    window._lock(True)
    assert not any(
        a.isEnabled()
        for a in (window.menus.thresholds_action, window.menus.notifications_action, window.menus.recipes_action)
    )
    window._lock(False)
    assert all(
        a.isEnabled()
        for a in (window.menus.thresholds_action, window.menus.notifications_action, window.menus.recipes_action)
    )


def test_settings_chosen_in_the_window_are_saved_and_used(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    tabs: list[int] = []

    def chosen(
        tab: int,
    ) -> ChosenSettings:
        tabs.append(tab)
        return ChosenSettings(
            Thresholds(6, 1, 48),
            None,
            2,
            24,
            NotificationOptions(),
            ReadingOptions(),
        )

    monkeypatch.setattr(window.settings, "ask_settings", chosen)
    window.menus.notifications_action.trigger()

    assert tabs == [NOTIFICATIONS_TAB] and window.statusBar().currentMessage() == "Settings saved."
    loaded = load_config()
    assert loaded.thresholds == Thresholds(6, 1, 48)


def test_settings_cancelled_change_nothing(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_config()
    window = open_window(app)
    monkeypatch.setattr(window.settings, "ask_settings", lambda tab: None)

    window.menus.thresholds_action.trigger()

    assert "thresholds" not in get_state_path().read_text(encoding="utf-8")
    assert app.config.thresholds == Thresholds(12, 2, 24)


def test_settings_that_cannot_be_saved_are_said(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(settings_controller, "save_state", full_disk)
    window = open_window(app)
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(Thresholds(6, 1, 48), None, 2, 24, NotificationOptions(), ReadingOptions()),
    )

    window.settings.open_settings()

    assert window.statusBar().currentMessage().startswith("The settings were not saved:")
    assert app.config.thresholds == Thresholds(12, 2, 24)


def test_settings_accepted_as_they_were_do_nothing(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    monkeypatch.setattr(window.settings, "ask_settings", lambda tab: ChosenSettings.of(app.config))
    window.statusBar().showMessage("before")

    window.settings.open_settings()

    assert window.statusBar().currentMessage() == "before"


def test_a_setting_refused_is_said_and_changes_nothing(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(app)
    before = ChosenSettings.of(app.config)
    monkeypatch.setattr(window.settings, "ask_settings", lambda tab: replace(before, sale_tax_percent=1000))

    window.settings.open_settings()

    assert window.status.shows_error
    assert window.status.currentMessage().startswith("Enter a whole percentage")
    assert ChosenSettings.of(app.config) == before


def test_other_thresholds_say_at_once_which_ages_are_old(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(app)
    config = app.config
    chosen = ChosenSettings(
        Thresholds(1, 1, 24), config.window_notifications, config.sale_tax_percent, config.xp_level_window,
        config.notification_options, config.reading_options,
    )  # fmt: skip
    monkeypatch.setattr(window.settings, "ask_settings", lambda _tab: chosen)

    window.settings.open_settings()

    assert all(
        "threshold of 1 h" in row.toolTip(PRICE_AGE) for row in table_rows(window.tab.table) if row.text(PRICE_AGE)
    )


def test_a_new_sale_tax_changes_the_profits_shown_at_once(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    before = [data.tax_percent for data in window.loaded.by_name.values()]
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(
            app.config.thresholds,
            None,
            10,
            24,
            NotificationOptions(),
            ReadingOptions(),
        ),
    )

    window.menus.sale_tax_action.trigger()

    assert before and set(before) == {2}
    assert {data.tax_percent for data in window.loaded.by_name.values()} == {10}
    assert load_config().sale_tax_percent == 10


def test_a_new_level_window_is_used_at_once(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_config()
    window = open_window(app)
    window.tab.user_level.setValue(100)
    choose_sort(window, "cost_per_xp")
    before = window.tab.update_levels(window._config.xp_level_window)
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(app.config.thresholds, None, 2, 40, NotificationOptions(), ReadingOptions()),
    )

    window.menus.xp_sorts_action.trigger()

    assert before == (76, 100)
    assert window.tab.update_levels(window._config.xp_level_window) == (60, 100)
    assert {data.xp_level_window for data in window.loaded.by_name.values()} == {40}
    assert load_config().xp_level_window == 40


# ---------------------------------------------------------------- the dialog
def _settings_dialog(app: App, tab: int = THRESHOLDS_TAB) -> SettingsDialog:
    """The dialog on the test server."""
    app.write_config()
    return SettingsDialog(app.config, tab=tab)


def _opened_on(qt: QApplication, app: App, tab: int) -> SettingsDialog:
    """The dialog shown, opened on ``tab``."""
    dialog = _settings_dialog(app, tab=tab)
    dialog.show()
    qt.processEvents()
    return dialog


def test_the_dialog_shows_every_tab_and_is_as_tall_as_the_tab_shown(qt: QApplication, app: App) -> None:
    tabs = range(_opened_on(qt, app, THRESHOLDS_TAB).tabs.count())
    sizes = {}  # each tab's size when the dialog opens on it
    for tab in tabs:
        dialog = _opened_on(qt, app, tab)
        bar = dialog.tabs.tabBar()
        assert bar.width() >= bar.sizeHint().width()  # every tab's name in sight, none behind scroll buttons
        sizes[tab] = dialog.size()
        dialog.close()
    assert len({size.width() for size in sizes.values()}) == 1  # one width, the widest tab's
    assert len({size.height() for size in sizes.values()}) > 1  # the tabs are not all as tall

    for first in tabs:  # from any tab to any other, the size it opens with
        dialog = _opened_on(qt, app, first)
        for tab in [*tabs, first]:
            dialog.tabs.setCurrentIndex(tab)
            qt.processEvents()
            assert dialog.size() == sizes[tab], (first, tab)
        dialog.close()


def test_the_dialog_shows_the_thresholds_within_what_may_be_saved(qt: QApplication, app: App) -> None:
    dialog = _settings_dialog(app)

    assert dialog.tabs.currentIndex() == THRESHOLDS_TAB
    assert {key: box.value() for key, box in dialog.hours.items()} == {
        "item_update_hours": 12,
        "resource_update_hours": 2,
        "api_update_hours": 24,
    }
    assert dialog.hours["api_update_hours"].minimum() == API_COOLDOWN_HOURS
    dialog.hours["api_update_hours"].setValue(1)
    assert dialog.thresholds == Thresholds(12, 2, API_COOLDOWN_HOURS)


def test_the_dialogs_restore_defaults_puts_config_yamls_back_in_the_fields(qt: QApplication, app: App) -> None:
    dialog = _settings_dialog(app)
    app.config.thresholds = Thresholds(1, 1, 100)  # as the player saved them
    dialog = SettingsDialog(app.config)

    dialog.restore_defaults()

    assert dialog.thresholds == Thresholds(12, 2, 24)
    assert app.config.thresholds == Thresholds(1, 1, 100)  # nothing saved before Save


# ---------------------------------------------------------------- the notifications
def test_the_notifications_tab_saves_a_topic_made_up(qt: QApplication, app: App) -> None:
    app.config.local_notifications = None
    app.write_config()
    dialog = SettingsDialog(app.config, tab=NOTIFICATIONS_TAB)
    assert dialog.tabs.currentIndex() == NOTIFICATIONS_TAB and dialog.topic.text() == ""

    dialog.generate_button.click()

    settings = dialog.notifications
    assert settings is not None and settings.server == "https://ntfy.sh"
    assert re.fullmatch(r"dofus-profits-[0-9a-f]{16}", settings.topic)


@pytest.mark.parametrize(
    "topic, server, refusal",
    [("meu tópico", "", "A topic is made of"), ("ok", "http://ntfy.sh", "The server must be")],
)
def test_wrong_notification_fields_keep_the_dialog_open(
    qt: QApplication, app: App, topic: str, server: str, refusal: str
) -> None:
    app.config.local_notifications = None
    dialog = SettingsDialog(app.config)
    dialog.topic.setText(topic)
    dialog.server.setText(server)

    dialog.save.click()

    assert dialog.result() == QDialog.DialogCode.Rejected and dialog.tabs.currentIndex() == NOTIFICATIONS_TAB
    assert dialog.outcome.text().startswith(refusal)
    dialog.test_button.click()  # nor is anything sent to them
    assert dialog.outcome.text().startswith(refusal)


@pytest.mark.parametrize("sent, said", [(True, "Sent."), (False, "It could not be sent")])
def test_a_test_notification_goes_to_the_topic_typed_before_it_is_saved(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, sent: bool, said: str
) -> None:
    app.config.local_notifications = None
    sends: list[NotificationSettings] = []

    def send(*, settings: NotificationSettings, title: str, message: str) -> bool:
        sends.append(settings)
        return sent

    monkeypatch.setattr(settings_dialog_module, "send_notification", send)
    dialog = SettingsDialog(app.config, start=lambda work: work())
    dialog.test_button.click()
    assert dialog.outcome.text() == "Enter or generate a topic first." and not sends

    dialog.topic.setText("abc")
    dialog.server.setText("https://ntfy.example.com/")
    dialog.test_button.click()

    assert sends == [NotificationSettings("abc", "https://ntfy.example.com")]
    assert dialog.outcome.text().startswith(said) and dialog.test_button.isEnabled()
    assert app.config.window_notifications is None


def test_local_yamls_topic_is_shown_and_not_changed_in_the_window(qt: QApplication, app: App) -> None:
    app.config.window_notifications = NotificationSettings("saved-before")
    dialog = SettingsDialog(app.config)

    assert dialog.topic.text() == "dofus-profits-teste" and dialog.topic.isReadOnly()
    assert not dialog.generate_button.isEnabled()
    assert dialog.notifications == NotificationSettings("saved-before")


def test_the_settings_saved_include_the_notifications(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    chosen = NotificationSettings("abc")
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(
            app.config.thresholds,
            chosen,
            2,
            24,
            NotificationOptions(),
            ReadingOptions(),
        ),
    )

    window.menus.notifications_action.trigger()

    assert load_config().window_notifications == chosen


def test_the_notifications_numbers_chosen_in_the_dialog_are_saved(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)

    def fill(dialog: SettingsDialog) -> QDialog.DialogCode:
        dialog.after_reads_box.setValue(0)
        dialog.best_items_box.setValue(5)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", fill)
    window.menus.notifications_action.trigger()

    assert load_config().notification_options == NotificationOptions(after_reads=0, best_items=5)
    dialog = _settings_dialog(app)
    assert dialog.notification_options == NotificationOptions(after_reads=0, best_items=5)
    dialog.restore_defaults()
    assert dialog.notification_options == NotificationOptions()


def test_a_test_notification_answered_after_the_settings_closed_is_ignored(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    app.config.local_notifications = None
    monkeypatch.setattr(settings_dialog_module, "send_notification", lambda **_kwargs: True)
    sending: list[Callable[[], None]] = []
    dialog = SettingsDialog(app.config, start=sending.append)
    dialog.topic.setText("abc")
    dialog.test_button.click()
    shiboken6.delete(dialog)  # closed while the server had not answered yet

    sending[0]()

    assert not caplog.records


# ---------------------------------------------------------------- reading from the game
def test_the_stop_key_and_waits_chosen_in_the_dialog_are_saved_and_used(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)

    def fill(dialog: SettingsDialog) -> QDialog.DialogCode:
        assert dialog.tabs.currentIndex() == READING_TAB
        dialog.abort_key_box.setCurrentText("F12")
        dialog.search_wait_box.setValue(10)
        dialog.panel_wait_box.setValue(8)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", fill)
    window.menus.reading_action.trigger()

    chosen = ReadingOptions("F12", 10, 8)
    assert load_config().reading_options == chosen
    assert "F12" in how_prices_come(app.config) or not app.config.automation
    dialog = _settings_dialog(app)
    assert dialog.reading_options == chosen
    dialog.restore_defaults()
    assert dialog.reading_options == ReadingOptions()
