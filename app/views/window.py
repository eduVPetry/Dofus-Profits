"""The desktop window: the item ranking, the resource prices and the price updates.

The server is chosen at the top. Below, a tab for each kind of item (``KIND_MARKETS``):
Equipment, Consumables and Resources (``MarketTab``). Each chooses its profession, among those
that list items of its kind, its sort and its level range; its table updates as soon as one
changes, best item first. All professions ranks every profession's items together
(``AllProfessions``), so items of several professions can be updated at once; the XP sorts are
off then, as they need the player's level in one profession. Items the chosen
sort cannot rank (they lack a value it needs) and items of unknown level are listed in their own
groups. The results come from ``Profession.ranking``.
The Resources tab also lists the ingredients nobody manufactures, with their prices, unless Show only
manufacturable is ticked: the profession's ingredients, or with All professions every resource.

The window remembers its size and place, and each tab's profession, sort and level range, for the
next run (state.yaml), with no setting to change.

Prices can be typed here: an item's price and its ingredients' prices (``PriceDialog``), or
the prices of the ingredients selected (``ResourcePriceDialog``), each saved as soon as it is
confirmed. Each tab can also list what has no price yet: every item with a
recipe and, in the Resources tab, every ingredient of the profession's recipes.

Update prices runs the price update for the profession and level range shown in the
tab (``app/controllers/window_update.py``), with the ingredients the Resources tab lists, and
Update selected on what is selected: the items, then their ingredients, market by market, read
from the game in a background thread or typed, as the switch Read prices from the game
automatically says. The switch beside it, Update the ingredients of ingredients, says whether a
manufacturable ingredient's own ingredients are read too, down every recipe whichever profession's, and
whether it costs the cheaper of buying and manufacturing it (``Profession.recursive``). It is never
saved: at start and whenever reading is switched, it goes back to on when prices are read, off when typed. Recent prices read from the game are kept; typed prices are always asked, so
with reading off every price can be typed again (or one at a time with Edit prices). An ingredient nobody manufactures
has only its price read. Prices to type come as one form per list (``PriceListDialog``).
While an update runs, the rest of the window is locked, so only the update writes the price files.

The menu bar's View chooses how the window looks: light (Ivory), dark (Ebony) or as the system
is (``theme.py``). View > Preferences (Ctrl+,) holds how the program looks and speaks: the theme,
the text's size, the program's language and the game's (``PreferencesDialog``). All are saved for
the next runs. The window itself keeps what changes from one use to the next: the server, the tabs
and the switch. Settings opens the freshness thresholds and where
notifications go (``SettingsDialog``), and asks for a recipe update now; a
request is refused while the last download is recent (``recipes_update_wait``).

At start, the recipes are downloaded again from the game's API when the last download is older than the
threshold, with the names in the game's language (``app/controllers/recipes.py``); choosing another
game language in Preferences downloads its names, unless they are already on disk. The window is
locked and empty during either download; then the files are read. A data-file error is shown in the log with the file, the problem and what to do about
it, and the file is left as it is. Any other error is shown too (``app/views/error_reports.py``).

Also at start, the package looks for a newer version of the program in the background
(``app/services/new_version.py``). When there is one, the menu bar gets an entry that opens its download page.

Items are known by their id (two may have the same name); the tables show each by its name in
brackets, with its level when another item of the same market has that name too.

Texts go through ``_`` (``app/models/i18n.py``): the window is in the language
chosen in Preferences' Program language, and changing it there sets every text again at once.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager

import shiboken6
from PySide6.QtCore import QByteArray, QLibraryInfo, QLocale, Qt, QTranslator, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..controllers.recipes import (
    RecipesUpdateTooSoon,
    catalogue_downloaded,
    change_game_language,
    download_game_language,
    duration_label,
    recipes_outdated,
    recipes_update_wait,
    update_recipes,
    update_recipes_on_request,
)
from ..controllers.refresh import PriceRequest
from ..controllers.servers import add_server, remove_server, server_prices_dir
from ..controllers.settings import SettingRefused, change_settings
from ..controllers.updates import (
    Reader,
    UpdateIO,
    game_readers,
    update_profits,
    update_resources,
)
from ..controllers.window_update import (
    Bridge,
    PriceUpdate,
    Prompts,
    View,
    desktop_backend,
)
from ..models.config import (
    THEMES,
    Config,
    NotificationOptions,
    NotificationSettings,
    ReadingOptions,
    Thresholds,
    load_config,
    save_state,
    saved_interface_language,
)
from ..models.dofus_types import KIND_MARKETS, ItemId, market_label
from ..models.game_items import GameItems
from ..models.i18n import _, set_language
from ..models.io_utils import DataFileError, data_file_error_text
from ..models.languages import LANGUAGES
from ..models.path_utils import PROGRAM_ICON
from ..models.profession import AllProfessions, Profession
from ..models.professions import ALL_PROFESSIONS
from ..models.servers import ServerRefused, server_label
from ..services import automation, desktop_entry
from ..services.display_server import gnome_wayland_session
from ..services.game_api import ApiError, download_catalogue, download_from_api
from ..services.new_version import DOWNLOAD_PAGE, newer_version, package_version
from ..services.notifier import wait_for_pending_notifications
from . import icons, theme
from .error_reports import ErrorReports, tell_startup_error
from .header_band import HeaderBand
from .market_tab import RESOURCES, MarketTab
from .parts import make_primary, name_button, with_keys
from .preferences_dialog import PreferencesDialog
from .price_dialogs import PriceDialog, PriceListDialog, ResourcePriceDialog
from .questions import ServerNameDialog, confirm, question_box
from .settings_dialog import (
    NOTIFICATIONS_TAB,
    READING_TAB,
    SALE_TAX_TAB,
    THRESHOLDS_TAB,
    XP_SORTS_TAB,
    SettingsDialog,
)
from .status_bar import StatusBar
from .texts import theme_label
from .tips_dialog import TipsDialog
from .update_log import UpdateLog
from .update_panel import UpdatePanel
from .window_lock import lock_single_window, window_lock_path

logger = logging.getLogger(__name__)

Loader = Callable[[str, str, GameItems], Profession]  # (server, profession, catalogue) -> its data
Starter = Callable[[Callable[[], None]], None]  # runs an update's work (in a background thread)

# Time background notifications get to finish when the window closes
NOTIFY_EXIT_TIMEOUT_SECONDS = 15


# Qt's own texts (the Yes and No of its message boxes), in each interface language: Qt's file names
QT_LOCALES = {"pt": "pt_BR", "en": "en", "fr": "fr", "es": "es", "de": "de"}
_qt_translator: QTranslator | None = None


def translate_qt(language: str) -> None:
    """Qt's own texts in ``language`` too, from the translations Qt comes with; in English, as Qt
    writes them, when they cannot be found."""
    global _qt_translator
    app = QApplication.instance()
    if app is None:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(QLocale(QT_LOCALES[language]), "qtbase", "_", folder):
        app.installTranslator(translator)
        _qt_translator = translator


def in_background(work: Callable[[], None]) -> None:
    """Run ``work`` (a price update, a download) in a background thread, so the window keeps answering."""
    threading.Thread(target=work, name="background-work", daemon=True).start()


@contextmanager
def _destroyed_after[D: QDialog](dialog: D) -> Iterator[D]:
    """Destroy ``dialog`` at the end of the block, also when it raises: read its answers inside.

    Now, not when Python's garbage collector finds it: exec() leaves the dialog to Python, and its
    fields may refer back to it. Collected while Qt goes through the window's children, as when the
    player clicks the game, it crashes the program; never collected, it takes memory and is dressed
    again at each theme change."""
    try:
        yield dialog
    finally:
        shiboken6.delete(dialog)


class RankingWindow(QMainWindow):
    """The main window: a tab for each kind of item, and the price updates.

    ``load``, ``prompts``, ``start``, ``backend`` and ``readers`` default to the real files, dialogs,
    thread, desktop and game; tests pass fakes.
    """

    def __init__(
        self,
        config: Config,
        load: Loader = Profession.load,
        *,
        prompts: Prompts | None = None,
        start: Starter = in_background,
        backend: Callable[[], automation.Backend] = desktop_backend,
        readers: Callable[[str, ReadingOptions], Mapping[str, Reader]] = game_readers,  # by game language
        download: Callable[[str], None] = download_from_api,  # in a game language
        download_names: Callable[[str], None] = download_catalogue,  # the same, without the recipes
    ) -> None:
        super().__init__()
        self._config = config
        self._load = load
        self._loaded: dict[str, Profession] = {}  # each profession read without error, on the server chosen
        self._every: AllProfessions | None = None  # all of them together
        self._manufactured: set[ItemId] = set()  # what some profession manufactures: never listed as bought
        self._load_error: str | None = None  # why a file could not be read, at the last reading
        self._prompts = prompts or Prompts(
            confirm_update=self.confirm_update,
            go_to_market=self.ask_market_open,
            offer_manual_entry=self.offer_typing,
            ask_prices=self.ask_price_list,
        )
        self._start = start
        self._backend = backend
        self._readers = readers
        self._download, self._download_names = download, download_names
        self._bridge = Bridge()
        self.running: PriceUpdate | None = None  # the update running, if any
        self.updating_recipes = False  # the recipes, or a game language's names, being downloaded
        self._recipes_requested = False  # the download running is the player's request
        self._close_when_done = False
        self._shown_theme = config.theme  # the one dressed in: another while Preferences previews it
        self._new_version: str | None = None  # a version newer than this one, once found
        self._typed_server = ""  # the name refused, to be corrected rather than typed again
        self.setWindowTitle("Dofus Profits")

        self._make_widgets()
        self._lay_out()
        self.retranslate()
        self._connect()
        self._restore_layout()
        self.load_data()
        self._enable_for_selection()
        self.tab.item_search.setFocus()  # typing finds an item at once

    def _make_widgets(self) -> None:
        """Create the window's widgets: the choices at the top, the buttons, the tables and the log.
        Their texts are set by ``retranslate``."""
        config = self._config
        self.server = QComboBox()
        for server in config.servers:
            self.server.addItem(server_label(server), server)
        self.server.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)  # a longer name added
        self.add_server_button = QToolButton()
        self.remove_server_button = QToolButton()
        self.server_label = QLabel()
        self.server_label.setObjectName("server")
        self.server_label.setBuddy(self.server)
        self.panel = UpdatePanel(automated=config.automation)
        # The panel's widgets the window acts on
        self.update_prices, self.stop = self.panel.update_prices, self.panel.stop
        self.reading, self.recursive = self.panel.reading, self.panel.recursive
        self.progress, self.log, self.log_toggle = self.panel.progress, self.panel.log, self.panel.log_toggle
        self.status = StatusBar()
        self.setStatusBar(self.status)
        # A tab for each kind of item, in the order the markets are visited
        self.pages = {kind: MarketTab(kind) for kind in KIND_MARKETS}
        self.tabs = QTabWidget()
        # The menu bar: settings, apart from the choices made at every use
        self.settings_menu = self.menuBar().addMenu("")
        self.thresholds_action = QAction(self)
        self.notifications_action = QAction(self)
        self.sale_tax_action = QAction(self)
        self.xp_sorts_action = QAction(self)
        self.reading_action = QAction(self)
        self.recipes_action = QAction(self)
        self.settings_menu.addAction(self.thresholds_action)
        self.settings_menu.addAction(self.notifications_action)
        self.settings_menu.addAction(self.sale_tax_action)
        self.settings_menu.addAction(self.xp_sorts_action)
        self.settings_menu.addAction(self.reading_action)
        self.settings_menu.addSeparator()
        self.settings_menu.addAction(self.recipes_action)
        # How the window looks: light (Ivory), dark (Ebony), or as the system is
        self.view_menu = self.menuBar().addMenu("")
        self.theme_menu = self.view_menu.addMenu("")
        self.theme_actions: dict[str, QAction] = {}
        themes = QActionGroup(self)  # one chosen at a time
        for choice in THEMES:
            action = QAction(self)
            action.setCheckable(True)
            action.setChecked(choice == config.theme)
            themes.addAction(action)
            self.theme_menu.addAction(action)
            self.theme_actions[choice] = action
        self.preferences_action = QAction(self)
        # Stays in View on macOS too, which would else move it for its name
        self.preferences_action.setMenuRole(QAction.MenuRole.NoRole)
        # The system's own key for preferences, where it has one (Cmd+, on macOS), and Ctrl+, too:
        # Linux and Windows have none
        keys = QKeySequence.keyBindings(QKeySequence.StandardKey.Preferences)
        comma = QKeySequence("Ctrl+,")  # Qt's Ctrl is Cmd on macOS
        self.preferences_action.setShortcuts(keys if comma in keys else [*keys, comma])
        self.view_menu.addSeparator()
        self.view_menu.addAction(self.preferences_action)
        # Only in the Linux package: the source code has a script for it, and Windows needs none
        self.menu_entry_action = QAction(self)
        self.menu_entry_action.setCheckable(True)
        self.menu_entry_action.setVisible(desktop_entry.packaged_program() is not None)
        self.view_menu.addAction(self.menu_entry_action)
        # Advice for players: it only reads, so it stays open to them during an update
        self.help_menu = self.menuBar().addMenu("")
        self.tips_action = QAction(self)
        self.help_menu.addAction(self.tips_action)
        # In the menu bar itself, to be seen without opening a menu; only once there is a newer version
        self.new_version_action = QAction(self)
        self.new_version_action.setVisible(False)
        self.menuBar().addAction(self.new_version_action)

    def retranslate(self) -> None:
        """Every text of the window in the interface's language: at start, and when it is changed.
        What the log already says stays as it was written."""
        self.server_label.setText(_("Server"))
        name_button(self.add_server_button, _("Add server"))
        name_button(self.remove_server_button, _("Remove the chosen server from the list; its prices are not deleted"))
        self.panel.retranslate()
        self._explain_update()
        self._explain_reading()
        self._explain_recursive()
        self.log_toggle.setToolTip(
            with_keys(_("Shows or hides the progress of price updates and the errors"), self.log_toggle)
        )
        titles = {"equipment": _("Equipment"), "consumables": _("Consumables"), RESOURCES: _("Resources")}
        for index, kind in enumerate(self.pages):
            self.tabs.setTabText(index, titles[kind])
        self.settings_menu.setTitle(_("&Settings"))
        self.thresholds_action.setText(_("Freshness thresholds…"))
        self.notifications_action.setText(_("Notifications…"))
        self.sale_tax_action.setText(_("Sale tax…"))
        self.xp_sorts_action.setText(_("XP sorts…"))
        self.reading_action.setText(_("Reading from the game…"))
        self.view_menu.setTitle(_("&View"))
        self.theme_menu.setTitle(_("Theme"))
        for choice, action in self.theme_actions.items():
            action.setText(theme_label(choice))
        self.preferences_action.setText(_("Preferences…"))
        self.menu_entry_action.setText(_("Show in the application menu"))
        self.help_menu.setTitle(_("&Help"))
        self.tips_action.setText(_("Tips…"))
        self._show_new_version()
        self._show_recipes_wait()
        for page in self.pages.values():
            page.retranslate()

    def _lay_out(self) -> None:
        """Place the widgets: the band with the server on top, a tab for each
        kind of item, then the update's panel, with the log folded away."""
        self.header = HeaderBand(
            (
                self.server_label,
                self.server,
                self.add_server_button,
                self.remove_server_button,
            )
        )

        for page in self.pages.values():
            self.tabs.addTab(page, "")

        body = QVBoxLayout()
        body.setContentsMargins(theme.MARGIN, theme.NEAR, theme.MARGIN, theme.NEAR)
        body.setSpacing(theme.APART)
        body.addWidget(self.tabs, 1)
        body.addWidget(self.panel)
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)  # the band runs from edge to edge
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addLayout(body)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.resize(1200, 760)
        self.set_icons()

    def set_icons(self) -> None:
        """The band's icons, in the theme's colours and at the text's size."""
        for button, name in ((self.add_server_button, "plus"), (self.remove_server_button, "minus")):
            icons.put(button, name, theme.current().band_ink)

    def _connect(self) -> None:
        """Connect each widget to what it does, and list the widgets locked while an update runs."""
        self.server.currentIndexChanged.connect(self.load_data)
        self.add_server_button.clicked.connect(self.choose_new_server)
        self.remove_server_button.clicked.connect(self.remove_chosen_server)
        for page in self.pages.values():
            self._connect_page(page)
        self.update_prices.clicked.connect(self.start_update)
        self.tabs.currentChanged.connect(self._tab_shown)
        self.stop.clicked.connect(self.stop_update)
        self.reading.toggled.connect(self.switch_reading)
        self.recursive.toggled.connect(self.switch_recursive)
        self.thresholds_action.triggered.connect(lambda: self.open_settings(THRESHOLDS_TAB))
        self.notifications_action.triggered.connect(lambda: self.open_settings(NOTIFICATIONS_TAB))
        self.sale_tax_action.triggered.connect(lambda: self.open_settings(SALE_TAX_TAB))
        self.xp_sorts_action.triggered.connect(lambda: self.open_settings(XP_SORTS_TAB))
        self.reading_action.triggered.connect(lambda: self.open_settings(READING_TAB))
        self.recipes_action.triggered.connect(self.request_recipes_update)
        self.settings_menu.aboutToShow.connect(self._show_recipes_wait)  # the wait left, as of now
        for choice, action in self.theme_actions.items():
            action.triggered.connect(lambda _checked=False, choice=choice: self.choose_theme(choice))
        self.preferences_action.triggered.connect(self.open_preferences)
        self.menu_entry_action.triggered.connect(self.show_in_application_menu)
        self.view_menu.aboutToShow.connect(self._tick_menu_entry)
        self.tips_action.triggered.connect(self.open_tips)
        self.new_version_action.triggered.connect(self.open_download_page)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_scheme_changed)
        QShortcut(QKeySequence.StandardKey.Find, self, lambda: self.tab.start_search())
        for index in range(self.tabs.count()):
            QShortcut(f"Ctrl+{index + 1}", self, lambda index=index: self.tabs.setCurrentIndex(index))
        # Locked while an update runs: they read or write the prices it is writing
        self._locked: tuple[QWidget, ...] = (
            self.server,
            self.add_server_button,
            self.remove_server_button,
            self.update_prices,
            self.reading,
            self.recursive,
            *(widget for page in self.pages.values() for widget in page.locked_widgets()),
        )

    def _connect_page(self, page: MarketTab) -> None:
        """Connect one tab's choices and buttons; each acts on that tab."""
        page.changed.connect(lambda: self.show_ranking(page))
        page.profession_changed.connect(lambda: self._show_profession(page))
        page.edit_prices.clicked.connect(lambda: self.open_price_dialog(page))
        page.table.itemSelectionChanged.connect(self._enable_for_selection)
        page.table.itemDoubleClicked.connect(lambda *_args: self.open_price_dialog(page))
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            enter = QShortcut(key, page.table, lambda: self.open_price_dialog(page))
            enter.setContext(Qt.ShortcutContext.WidgetShortcut)
        page.item_search.textChanged.connect(lambda: self._search_items(page))
        page.update_selected.clicked.connect(lambda: self.start_selected_update(page))

    @property
    def tab(self) -> MarketTab:
        """The tab shown."""
        page = self.tabs.currentWidget()
        assert isinstance(page, MarketTab)
        return page

    # ---- data
    def load_data(self) -> None:
        """Read every profession's files on the chosen server, offer in each tab the professions
        that list items of its kind, and show them. A profession whose file is damaged is said and
        left out; the others are shown."""
        self._loaded = {}
        self._every = None
        self._load_error = None
        server, professions = self.server.currentData(), self._config.professions
        if server is None or not professions:
            self._load_error = _("No server or profession in config/config.yaml.")
        else:
            errors: list[DataFileError] = []
            try:
                catalogue = GameItems.load(self._config.game_language)
            except DataFileError as error:
                errors.append(error)
            else:
                for name in professions:
                    try:
                        self._loaded[name] = self._load(server, name, catalogue)
                    except DataFileError as error:
                        if str(error) not in map(str, errors):  # the resource file: said once
                            errors.append(error)
            for damaged in errors:
                # The file is never written: it may still be recovered
                self.log.appendPlainText(data_file_error_text(damaged, _("The data was not loaded")))
                self._load_error = _("Error in a data file: {0}").format(damaged)
            if self._loaded:
                # The server's resource prices, one book for every profession: a price saved through
                # one is seen by the others
                shared = next(iter(self._loaded.values())).resources
                for data in self._loaded.values():
                    data.resources = shared
                # Offered where it lists more than one profession would (``_offer_professions``)
                self._every = AllProfessions(list(self._loaded.values()))
                self._use_player_settings()
                for data in self._loaded.values():
                    data.everyone = self._every
        self._manufactured = {item for data in self._loaded.values() for item in data.recipes}
        self._offer_professions()
        self.show_prices()
        if self._load_error:  # said last: the tables' counts do not hide it
            self.status.show_error(self._load_error)

    def _use_player_settings(self) -> None:
        """Rank the loaded professions with the player's sale tax, level window and ingredients of ingredients."""
        for data in [*self._loaded.values(), self._every]:
            if data is not None:
                data.tax_percent = self._config.sale_tax_percent
                data.xp_level_window = self._config.xp_level_window
                data.recursive = self.recursive.isChecked()

    def _offer_professions(self) -> None:
        """In each tab, the professions that list items of its kind, and All professions when it
        lists several; in the Resources tab, also when another profession has ingredients to list.
        Each tab is then given the data of the profession chosen."""
        kinds = {name: data.kinds() for name, data in self._loaded.items()}
        for kind, page in self.pages.items():
            offered = [name for name in self._loaded if kind in kinds[name]]
            many = len(offered) > 1 or (kind == RESOURCES and len(offered) < len(self._loaded))
            page.offer_professions(offered, every=self._every is not None and many)
            page.data = self._chosen_data(page)

    def _chosen_data(self, page: MarketTab) -> Profession | None:
        """The data of the profession chosen in ``page``; None when there is none."""
        name = page.profession.currentData()
        return self._every if name == ALL_PROFESSIONS else self._loaded.get(name)

    def _show_profession(self, page: MarketTab) -> None:
        """Another profession chosen in ``page``: its items, already read."""
        page.data = self._chosen_data(page)
        self.show_ranking(page)

    def update_recipes_if_old(self) -> None:
        """At start: download the recipes again when the last download is older
        than the threshold, then read the files again. The window is locked and empty meanwhile,
        so nothing is ranked or saved with the recipes being replaced."""
        if recipes_outdated(self._config):
            self._start_recipes_download(requested=False)

    def request_recipes_update(self) -> None:
        """Settings' "Update the recipes from the API now", as after a game update: refused,
        and said, while the last download is recent; else as the download at start."""
        wait = recipes_update_wait(self._config)
        if wait:
            self._show_recipes_wait()
            self.statusBar().showMessage(
                _("The recipes can be updated from the API again in {wait}.").format(wait=duration_label(wait))
            )
            return
        self._start_recipes_download(requested=True)

    def _show_recipes_wait(self) -> None:
        """The recipe update's menu entry: off, saying how long is left, while the last download is recent."""
        wait = recipes_update_wait(self._config)
        text = _("Update the recipes from the API now")
        if wait:
            text += " " + _("(possible again in {wait})").format(wait=duration_label(wait))
        self.recipes_action.setText(text)
        self.recipes_action.setEnabled(not wait and self.running is None and not self.updating_recipes)

    def _start_recipes_download(self, *, requested: bool) -> None:
        """Download the recipes in the background, the window locked and empty meanwhile."""
        self._recipes_requested = requested
        self._start_download(_("Updating the recipes from the API…"), self._download_recipes)

    def _start_download(self, text: str, work: Callable[[], None]) -> None:
        """Run ``work``, a download ``text`` describes, in the background, the window locked and
        empty until ``_end_download``."""
        self.updating_recipes = True
        for page in self.pages.values():
            page.data = None  # empty until the new files are read
        self.show_prices()
        self._lock(True, stoppable=False)  # not stopped halfway: the files would mix new and old ones
        self.panel.show_busy(text)
        self.log.appendPlainText(text)
        self.statusBar().showMessage(text)
        self._start(work)

    def _end_download(self, text: str) -> None:
        """A download ended, as ``text`` says: unlock the window and read the files again."""
        self.updating_recipes = False
        self._lock(False)
        self.log.appendPlainText(text)
        self.load_data()
        if not self._load_error:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])
        if self._close_when_done:
            self.close()

    def choose_game_language(self, language: str) -> None:
        """Preferences' Game language: another language is saved for the
        next runs (state.yaml) and its names shown, downloaded first unless they are on disk. Prices
        are kept, by item id."""
        if language == self._config.game_language:
            return
        if not catalogue_downloaded(language):
            self._start_download(
                _("Downloading the item names in {0}…").format(LANGUAGES[language]),
                lambda: self._download_language(language),
            )
            return
        try:
            change_game_language(self._config, language)
        except DataFileError as error:
            text = data_file_error_text(error, _("The language change was interrupted"))
            self.log.appendPlainText(text)
        else:
            text = self._language_changed_text(language)
            self.log.appendPlainText(text)
            self.load_data()
        if not self._load_error:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])

    def _language_changed_text(self, language: str) -> str:
        """What is said once the game's language is ``language``."""
        return _("Game language: {0}. The item names are in that language; the prices were kept.").format(
            LANGUAGES[language]
        )

    def _download_language(self, language: str) -> None:
        """The names' download, in the background; its outcome goes back to the window's thread."""
        outcome: Exception | None
        try:
            outcome = download_game_language(self._config, language, self._download, self._download_names)
        except DataFileError as error:
            outcome = error
        except Exception as error:
            logger.exception("the download of the item names failed")
            outcome = error
        self._bridge.post(self._language_downloaded, language, outcome)

    def _language_downloaded(self, language: str, outcome: Exception | None) -> None:
        """Say how the names' download went, and show the items in the game's language."""
        chosen, kept = LANGUAGES[language], LANGUAGES[self._config.game_language]
        if outcome is None:
            text = self._language_changed_text(language)
        elif isinstance(outcome, ApiError):
            text = _("The item names in {0} could not be downloaded: {1}. The language stays {2}.").format(
                chosen, outcome, kept
            )
        elif isinstance(outcome, DataFileError):
            text = data_file_error_text(outcome, _("The language change was interrupted"))
        else:
            text = _(
                "The item names in {0} could not be downloaded: an unexpected error. The language stays {1}."
            ).format(chosen, kept)
        self._end_download(text)

    def choose_interface_language(self, language: str) -> None:
        """Preferences' Program language: every text of the window in the
        language chosen, at once, saved for the next runs (state.yaml). The game's language does not
        change; what the log already says stays as it was written."""
        if language == self._config.interface_language:
            return
        self._config.interface_language = language
        set_language(language)
        translate_qt(language)
        self.retranslate()
        self.show_prices()  # the tables' groups and unknown values, in the new language
        try:
            save_state(self._config)
        except DataFileError as error:
            self.status.show_error(_("The choice was not saved for next time: {0}").format(error))
            return
        self.statusBar().showMessage(_("Program language: {language}.").format(language=LANGUAGES[language]))

    # ---- how the window looks
    def choose_theme(self, choice: str) -> None:
        """View > Theme: the window light (Ivory), dark (Ebony) or as the system is, at once,
        saved for the next runs (state.yaml)."""
        self.theme_actions[choice].setChecked(True)
        if choice == self._config.theme:
            return
        self._config.theme = choice
        self._shown_theme = choice
        self.dress()
        try:
            save_state(self._config)
        except DataFileError as error:
            self.status.show_error(_("The choice was not saved for next time: {0}").format(error))
            return
        self.statusBar().showMessage(_("Theme: {theme}.").format(theme=theme_label(choice)))

    def dress(self) -> None:
        """Dress the application in the theme and text size chosen; the tables' colours and
        fonts are set again."""
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply(app, self._shown_theme, self._config.font_size)
        self.header.set_fonts()
        for page in self.pages.values():
            page.set_fonts()
            page.set_icons()
        self.show_prices()  # the profit column's colours are the rows' own
        self.header.update()
        self.set_icons()
        self.panel.dress()

    def preview_theme(self, choice: str) -> None:
        """Dress the window in ``choice`` without saving it, as Preferences' theme box is changed."""
        if choice != self._shown_theme:
            self._shown_theme = choice
            self.dress()

    def open_preferences(self) -> None:
        """View > Preferences: the theme, shown as it is chosen and put back on Cancel; the text's
        size and the two languages, at once once saved. All kept for the next runs (state.yaml)."""
        config = self._config
        preferences = PreferencesDialog(
            config.theme, config.font_size, config.interface_language, config.game_language, parent=self
        )
        with _destroyed_after(preferences) as dialog:
            dialog.theme_previewed.connect(self.preview_theme)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self.preview_theme(config.theme)
                return
            self.choose_theme(dialog.theme)
            self.choose_font_size(dialog.font_size)
            self.choose_interface_language(dialog.interface_language)  # first: the rest is said in it
            self.choose_game_language(dialog.game_language)

    def _tick_menu_entry(self) -> None:
        """View > Show in the application menu: ticked while the menu has this program."""
        program = desktop_entry.packaged_program()
        self.menu_entry_action.setChecked(program is not None and desktop_entry.installed(program))

    def show_in_application_menu(self, show: bool) -> None:
        """Add the packaged program, with its icon, to the Linux application menu, or take it out."""
        program = desktop_entry.packaged_program()
        if program is None:
            return
        try:
            if show:
                message = _("Added to the application menu: {entry}").format(entry=desktop_entry.install(program))
            else:
                desktop_entry.uninstall()
                message = _("Removed from the application menu.")
        except OSError as error:
            self.status.show_error(_("The application menu's entry was not changed: {error}").format(error=error))
            return
        self.statusBar().showMessage(message)

    def open_tips(self) -> None:
        """Help > Tips: advice for players, in the interface's language."""
        with _destroyed_after(TipsDialog(parent=self)) as dialog:
            dialog.exec()

    def choose_font_size(self, font_size: int) -> None:
        """The window's text at ``font_size`` percent, saved for the next runs (state.yaml)."""
        if font_size == self._config.font_size:
            return
        self._config.font_size = font_size
        self.dress()
        try:
            save_state(self._config)
        except DataFileError as error:
            self.status.show_error(_("The choice was not saved for next time: {0}").format(error))
            return
        # TRANSLATORS: a percentage; French puts a space before the sign
        self.statusBar().showMessage(_("Font size: {size}%.").format(size=font_size))

    def _system_scheme_changed(self) -> None:
        """The desktop turned light or dark: the window follows when its theme is the system's."""
        wanted = theme.chosen_palette(self._shown_theme, theme.system_is_dark())
        if self._shown_theme == "system" and wanted is not theme.current():
            self.dress()

    def choose_new_server(self) -> None:
        """Add a server: a name asked until one can be added, or none is given;
        the server added is chosen, and saved for the next runs (state.yaml)."""
        problem: str | None = None
        while True:
            text = self.ask_server_name(problem)
            if text is None or not text.strip():
                return
            try:
                name = add_server(self._config, text)
            except ServerRefused as refused:
                problem = str(refused)
                continue
            except DataFileError as error:
                self.status.show_error(_("The server list was not saved: {0}").format(error))
                return
            break
        self.server.addItem(server_label(name), name)
        self.server.setCurrentIndex(self.server.count() - 1)  # its prices, if it had some, are shown
        self.statusBar().showMessage(_("Server {0} added.").format(server_label(name)))

    def remove_chosen_server(self) -> None:
        """Remove the server chosen: confirmed, taken off the list and
        saved; its prices are kept. Another server is then shown."""
        server = self.server.currentData()
        if server is None:
            return
        if len(self._config.servers) <= 1:
            self.statusBar().showMessage(_("The only server on the list cannot be removed."))
            return
        question = _(
            "Remove {0} from the list?\n\nIts prices are not deleted: they stay in {1}, and come back if "
            "it is added again."
        ).format(server_label(server), server_prices_dir(server))
        if not self.confirm_server_removal(question):
            return
        try:
            remove_server(self._config, server)
        except (ServerRefused, DataFileError) as error:
            self.status.show_error(_("The server list was not saved: {0}").format(error))
            return
        self.server.removeItem(self.server.currentIndex())  # the next one is chosen and shown
        self.statusBar().showMessage(_("Server {0} removed from the list.").format(server_label(server)))

    # ---- the servers' questions, as dialogs (tests answer them)
    def ask_server_name(self, problem: str | None) -> str | None:
        """Ask a new server's name, with the last one and why it was refused; None when cancelled."""
        typed = self._typed_server if problem else ""
        with _destroyed_after(ServerNameDialog(typed, problem, parent=self)) as dialog:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            self._typed_server = dialog.name
            return dialog.name

    def confirm_server_removal(self, text: str) -> bool:
        """Ask the player to confirm taking a server off the list."""
        return confirm(self, _("Remove server"), text, _("Remove"), safe=False)

    def _download_recipes(self) -> None:
        """The download, in the background; its outcome goes back to the window's thread."""
        outcome: Exception | None
        update = update_recipes_on_request if self._recipes_requested else update_recipes
        try:
            outcome = update(self._config, self._download)
        except DataFileError as error:
            outcome = error
        except Exception as error:
            logger.exception("the recipe update failed")
            outcome = error
        self._bridge.post(self._recipes_updated, outcome)

    def _recipes_updated(self, outcome: Exception | None) -> None:
        """Say how the download went, unlock the window and read the files again."""
        if outcome is None:
            text = _("Recipes updated from the API.")
        elif isinstance(outcome, (ApiError, RecipesUpdateTooSoon)) and self._recipes_requested:
            text = (
                _("The recipes could not be updated from the API: {error}. The local data was kept.").format(
                    error=outcome
                )
                if isinstance(outcome, ApiError)
                else str(outcome)
            )
        elif isinstance(outcome, ApiError):
            text = _(
                "Warning: the recipes could not be updated from the API: {0}.\n"
                "The local data was kept and will be used. It will be tried again next time the program "
                "starts."
            ).format(outcome)
        elif isinstance(outcome, DataFileError):
            text = data_file_error_text(outcome, _("The recipe update was interrupted"))
        else:
            text = _("The recipes could not be updated: an unexpected error. The local data was kept and will be used.")
        self._recipes_requested = False
        self._end_download(text)

    def look_for_new_version(self) -> None:
        """At start: look for a newer version of the program, in the background and without locking
        anything. Only in a package: the source code has no version."""
        current = package_version()
        if current is not None:
            self._start(lambda: self._bridge.post(self._new_version_found, newer_version(current)))

    def _new_version_found(self, version: str | None) -> None:
        """Show the newer version, if there is one."""
        self._new_version = version
        self._show_new_version()

    def _show_new_version(self) -> None:
        """The menu bar's entry for the newer version; hidden while none is known."""
        if self._new_version is not None:
            self.new_version_action.setText(_("Download version {version}").format(version=self._new_version))
        self.new_version_action.setVisible(self._new_version is not None)

    def open_download_page(self) -> None:
        """Open the newer version's page in the browser, or say its address when none opens."""
        if not QDesktopServices.openUrl(QUrl(DOWNLOAD_PAGE)):
            self.status.show_error(_("The browser did not open. The new version is at {url}").format(url=DOWNLOAD_PAGE))

    def open_settings(self, tab: int = THRESHOLDS_TAB) -> None:
        """Settings: the freshness thresholds, where notifications go,
        the sale tax, the XP sorts' level window and the reading from the game, saved together when the dialog is accepted; nothing changes when it is cancelled."""
        chosen = self.ask_settings(tab)
        if chosen is None:
            return
        thresholds, notifications, tax, window, options, reading = chosen
        config = self._config
        ranked_with = (config.sale_tax_percent, config.xp_level_window)
        saved = (config.thresholds, config.window_notifications, *ranked_with)
        unchanged = options == config.notification_options and reading == config.reading_options
        if (thresholds, notifications, tax, window) == saved and unchanged:
            return
        try:
            change_settings(
                config,
                thresholds,
                notifications,
                sale_tax_percent=tax,
                xp_level_window=window,
                notification_options=options,
                reading_options=reading,
            )
        except SettingRefused as refused:
            self.status.show_error(str(refused))
            return
        except DataFileError as error:
            self.status.show_error(_("The settings were not saved: {0}").format(error))
            return
        self._show_recipes_wait()
        if (tax, window) != ranked_with:
            self._use_player_settings()
        if (thresholds, tax, window) != (saved[0], *ranked_with):  # the thresholds say which ages are old
            self.show_prices()
        self.statusBar().showMessage(_("Settings saved."))

    def ask_settings(
        self, tab: int
    ) -> tuple[Thresholds, NotificationSettings | None, int, int, NotificationOptions, ReadingOptions] | None:
        """The settings dialog, opened on ``tab``: the thresholds, the notifications, the
        sale tax, the level window, the notifications' numbers and the reading's options chosen, or None when cancelled."""
        with _destroyed_after(SettingsDialog(self._config, tab=tab, start=self._start, parent=self)) as dialog:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            return (
                dialog.thresholds,
                dialog.notifications,
                dialog.sale_tax_percent,
                dialog.xp_level_window,
                dialog.notification_options,
                dialog.reading_options,
            )

    def show_prices(self) -> None:
        """Show every tab's ranking again: prices were read, saved or typed."""
        for page in self.pages.values():
            self.show_ranking(page)

    def _bought(self, page: MarketTab, data: Profession) -> set[ItemId]:
        """The ingredients nobody manufactures that ``page`` lists, ``data`` being its profession's: those
        of the profession's recipes with a price (with Every item ticked, without one too); with All
        professions, every resource with a price, and every ingredient of the recipes with Every item
        ticked."""
        priced = set(data.resources.ids())
        used = data.used_as_ingredients()
        if data is self._every:
            listed = priced | used if page.every_item.isChecked() else priced
        else:
            listed = used if page.every_item.isChecked() else used & priced
        return listed - self._manufactured

    def show_ranking(self, page: MarketTab) -> None:
        """Rank the items of ``page``'s kind with the choices made in it, and show them."""
        sort = page.chosen_sort()
        page.show_sort_arrow()
        page.show_level_choices()
        page.table.clear_keeping_selection()
        page.summary = ""
        page.table.explain_empty("")
        levels = page.chosen_levels()
        data = page.data
        if data is None:
            if self._loaded and page.profession.count() == 0:
                page.summary = _("None of the professions in config/config.yaml has items of this kind.")
        elif levels is None and not sort.uses_xp:
            page.summary = _("Invalid level range: the first level must be lower than or equal to the last.")
        else:
            bought = self._bought(page, data) if page.lists_bought() else ()
            every, turned = page.every_item.isChecked(), page.turned_around()
            # The XP sorts take the player's level instead of the range
            user_level = page.user_level.value() if sort.uses_xp else None
            ranking = data.ranking(
                sort,
                levels=None if sort.uses_xp else levels,
                user_level=user_level,
                every_recipe=every,
                kind=page.kind,
                bought=bought,
                turned=turned,
            )
            thresholds = self._config.thresholds
            old_after = (thresholds.item_update_hours, thresholds.resource_update_hours)
            page.table.fill(ranking, turned=turned, old_after=old_after)
            self._search_items(page)
            page.summary = _("Ranked: {0} · Incomplete calculation: {1} · Unknown level: {2}").format(
                len(ranking.ranked), len(ranking.incomplete), len(ranking.unknown_level)
            )
            if ranking.bought:
                page.summary += " · " + _("Ingredients bought: {0}").format(len(ranking.bought))
        self._explain_empty(page)
        if page is self.tab and page.summary:
            self.statusBar().showMessage(page.summary)

    def _explain_empty(self, page: MarketTab) -> None:
        """Say in ``page``'s table why it lists nothing, while it does."""
        if self.updating_recipes:
            text = _("Updating the recipes from the API…")
        elif page.data is None:
            text = page.summary or self._load_error or ""
        elif page.table.topLevelItemCount():  # only the search can leave it empty
            text = _("Nothing matches the search.\nClear it to see every item again.")
        elif page.chosen_levels() is None and not page.chosen_sort().uses_xp:
            text = page.summary
        else:
            text = _("No item at these levels.\nChoose other levels, or another profession.")
            if not page.every_item.isChecked():
                text = _("No item here has a price yet.\nTick {every_item} to list them all.").format(
                    every_item=page.every_item.text()
                )
        page.table.explain_empty(text)

    def _tab_shown(self) -> None:
        """Another tab: what Update prices does there, and its counts."""
        self._explain_update()
        if self.tab.summary:
            self.statusBar().showMessage(self.tab.summary)

    # ---- searching and selecting
    def _search_items(self, page: MarketTab) -> None:
        """Hide the items the search leaves out; a selected row may have been hidden."""
        page.table.search(page.item_search.text())
        self._enable_for_selection()

    def _enable_for_selection(self) -> None:
        """Enable the buttons that act on a selection, only when there is one and no update runs."""
        idle = self.running is None
        for page in self.pages.values():
            selected = bool(page.table.selected_items())
            page.edit_prices.setEnabled(idle and (page.table.selected_item() is not None or selected))
            page.update_selected.setEnabled(idle and selected)

    def open_price_dialog(self, page: MarketTab) -> None:
        """Type the selected item's prices, or the prices of the ingredients bought selected; the
        tables are shown again when any was saved."""
        data, table = page.data, page.table
        if data is None or self.running is not None:
            return
        item = table.selected_item()
        selected = set(table.selected_items())
        bought = [listed for listed in table.listed_bought() if listed in selected]  # as the table lists them
        language = self._config.game_language
        dialog: PriceDialog | ResourcePriceDialog
        if item is not None and item not in table.bought:
            dialog = PriceDialog(data, item, game_language=language, parent=self)
        elif bought:
            dialog = ResourcePriceDialog(data, bought, game_language=language, parent=self)
        else:
            return
        with _destroyed_after(dialog):
            dialog.exec()
            saved = bool(dialog.saved)
        if saved:
            self.show_prices()  # prices were saved: rank again, the items that use them too

    # ---- reading prices from the game (the player's choice)
    def _explain_reading(self) -> None:
        """The tooltip says what the switch does as it is now: a single tooltip read as if the
        switch were off even when it was on."""
        if self.reading.isChecked():
            tip = _("On: the program opens the market in the game and reads the prices on screen")
        else:
            tip = _("Off: no click or key is sent to the game; you type the prices")
        self.panel.explain_reading(tip)

    def switch_reading(self, on: bool) -> None:
        """Read prices from the game automatically, saved for the next runs (state.yaml)."""
        self._explain_reading()
        self._config.automation = on
        self._reset_recursive()  # before the status bar says what changed
        try:
            save_state(self._config)
        except DataFileError as error:
            self.status.show_error(_("The choice was not saved for next time: {0}").format(error))
            return
        if on:
            self.statusBar().showMessage(_("Automatic price reading is on: the prices are read from the game."))
        else:
            self.statusBar().showMessage(
                _("Automatic price reading is off: the prices will be typed. No click or key is sent.")
            )

    # ---- the ingredients of ingredients (the player's choice, until reading is switched)
    def _explain_recursive(self) -> None:
        """The tooltip says what the switch does as it is now."""
        if self.recursive.isChecked():
            tip = _(
                "On: an ingredient any profession manufactures has its own ingredients' prices updated too, "
                "down every recipe, and costs the cheaper of buying and manufacturing it"
            )
        else:
            tip = _("Off: only the items' own ingredients are updated, and each ingredient costs its price")
        self.recursive.setToolTip(tip)

    def _reset_recursive(self) -> None:
        """The switch back to its default for the way prices come now: on when read, off when typed;
        the tables ranked with it."""
        self.recursive.blockSignals(True)  # a default, not the player's choice: no message
        self.recursive.setChecked(self._config.automation)
        self.recursive.blockSignals(False)
        self._apply_recursive()

    def _apply_recursive(self) -> None:
        """Rank with the switch as it is now."""
        self._explain_recursive()
        self._use_player_settings()
        self.show_prices()

    def switch_recursive(self, on: bool) -> None:
        """Update the ingredients of ingredients, or not, until reading is switched; never saved."""
        self._apply_recursive()
        if on:
            self.statusBar().showMessage(
                _("The ingredients of ingredients are updated, and manufactured when cheaper.")
            )
        else:
            self.statusBar().showMessage(_("Only the items' own ingredients are updated, each at its price."))

    # ---- updating prices (on what is shown, or selected)
    def _explain_update(self) -> None:
        """The tooltip of Update prices says what it updates in the tab shown."""
        if self.tab.buying:
            tip = _(
                "Updates the prices of the profession's items at the chosen levels, of their ingredients and of "
                "the ingredients listed; recent ones are kept"
            )
        else:
            tip = _("Updates the prices of the profession's items at the chosen levels, and of their ingredients")
        self.update_prices.setToolTip(with_keys(tip, self.update_prices))

    def start_update(self) -> None:
        """Update prices, on the tab shown: confirm with the item count, as for a
        level range, then update in the background. The ingredients bought the tab lists are updated
        with them; the search does not count."""
        page = self.tab
        levels, data = page.update_levels(self._config.xp_level_window), page.data
        if data is None or levels is None or self.running is not None:
            return
        every = data.name == ALL_PROFESSIONS
        profession = page.profession.currentText()
        items, unknown = data.recipes_in_levels(*levels, kind=page.kind)
        bought = page.table.listed_bought()
        if not items and not bought:
            if every:
                text = _("There are no items of level {0}-{1} in any profession.").format(*levels)
            else:
                text = _("There are no {0} items of level {1}-{2}.").format(profession, *levels)
            self.statusBar().showMessage(text)
            return
        if not items:
            question = _("Update the prices of {0} listed resource(s)?").format(len(bought))
        elif every:
            question = _(
                "Update the prices of {0} items of every profession of level {1}-{2} and of their ingredients?"
            )
            question = question.format(len(items), *levels)
        else:
            question = _("Update the prices of {0} {1} items of level {2}-{3} and of their ingredients?").format(
                len(items), profession, *levels
            )
        if items and bought:
            question += "\n\n" + _(
                "The prices of {0} listed ingredient(s) nobody manufactures are updated too."
            ).format(len(bought))
        question += "\n\n" + self._how_prices_come()
        if unknown and items:
            if every:
                left_out = _("{0} recipe(s) without a known level are left out of the range.").format(unknown)
            else:
                left_out = _("{0} {1} recipe(s) without a known level are left out of the range.").format(
                    unknown, profession
                )
            question += "\n\n" + left_out
        if not self._prompts.confirm_update(question) or not self._keep_listed(data, items):
            return
        config = self._config
        if not items:
            self._run(lambda io: self._update_bought(data, bought, io))
            return
        self._run(
            lambda io: update_profits(
                data,
                items,
                thresholds=config.thresholds,
                io=io,
                levels=levels,
                also_bought=bought,
                options=config.notification_options,
            )
        )

    def _update_bought(self, data: Profession, items: list[ItemId], io: UpdateIO) -> None:
        """The prices of ingredients nobody manufactures, read in their markets; recent ones are kept."""
        hours = self._config.thresholds.resource_update_hours
        update_resources(data.resources, items, catalogue=data.catalogue, io=io, max_age_hours=hours)

    def _selected(self, page: MarketTab) -> tuple[list[ItemId], list[ItemId]]:
        """The items selected in ``page`` that are manufactured, and the ingredients bought selected."""
        table = page.table
        selected = table.selected_items()
        return [item for item in selected if item not in table.bought], [
            item for item in selected if item in table.bought
        ]

    def start_selected_update(self, page: MarketTab) -> None:
        """The price update on what is selected (an item chosen by name): the items'
        prices, then their ingredients' prices, with those of the ingredients bought selected;
        recent prices are kept."""
        items, bought = self._selected(page)
        data = page.data
        if data is None or not (items or bought) or self.running is not None:
            return
        if items:
            question = _("Update the prices of {0} selected item(s) and of their ingredients?").format(len(items))
            if bought:
                question += "\n\n" + _("The prices of {0} selected ingredient(s) are updated too.").format(len(bought))
        else:
            question = _("Update the prices of {0} selected resource(s)?").format(len(bought))
        question += "\n\n" + self._how_prices_come()
        if not self._prompts.confirm_update(question) or not self._keep_listed(data, items):
            return
        if not items:
            self._run(lambda io: self._update_bought(data, bought, io))
            return
        config = self._config
        self._run(
            lambda io: update_profits(
                data,
                items,
                thresholds=config.thresholds,
                io=io,
                also_bought=bought,
                options=config.notification_options,
            )
        )

    def _keep_listed(self, data: Profession, items: list[ItemId]) -> bool:
        """Every item updated stays listed, even while its price is unknown.
        False when a file could not be written: the update does not start."""
        try:
            data.items.ensure_records(items)
        except DataFileError as error:
            self.log.appendPlainText(data_file_error_text(error, _("The update did not start")))
            self.status.show_error(_("Error in a data file: {0}").format(error))
            return False
        return True

    def _how_prices_come(self) -> str:
        """What the update confirmation says about how the prices are obtained (read or typed).
        Recent prices are kept only when read: typed prices are always asked."""
        text = _("The program says which market to open in the game.")
        if self._config.automation:
            text = _("Recent prices are kept.") + " " + text
        if self._config.automation and gnome_wayland_session():  # the cursor's position is unknown there
            return (
                text
                + " "
                + _(
                    "The prices are read from the game when you click the Dofus window. To stop: the {key} key, "
                    "a click on another window, or the Stop button."
                ).format(key=self._config.reading_options.abort_key)
            )
        if self._config.automation:
            return (
                text
                + " "
                + _(
                    "The prices are read from the game when you click the Dofus window. To stop: the {key} key, "
                    "the mouse in the top left corner of the screen, a click on another window, or the Stop "
                    "button."
                ).format(key=self._config.reading_options.abort_key)
            )
        return text + " " + _("Automatic reading is off: you type the prices.")

    def _run(self, work: Callable[[UpdateIO], None]) -> None:
        """Run one of the shared update steps in the background, the window locked meanwhile."""
        self.log.clear()
        self.running = PriceUpdate(
            config=self._config,
            work=work,
            prompts=self._prompts,
            view=View(
                say=self.log.appendPlainText,
                event=UpdateLog(self.log.appendPlainText, self._show_progress).show,
                finished=self._update_finished,
            ),
            bridge=self._bridge,
            backend=self._backend,
            readers=self._readers(self._config.game_language, self._config.reading_options),
        )
        self._lock(True)
        self._start(self.running.run)

    def stop_update(self) -> None:
        """Ask the running update to stop at its next step (Stop)."""
        if self.running is not None:
            self.running.stop()
            self.stop.setEnabled(False)
            self.statusBar().showMessage(_("Stopping the update…"))

    def _lock(self, locked: bool, *, stoppable: bool = True) -> None:
        """Lock the window while an update runs, or unlock it; only Stop works meanwhile, when
        the update can be stopped."""
        for widget in self._locked:
            widget.setEnabled(not locked)
        # Preferences too: the game's language cannot change while the prices are written
        for action in (
            self.thresholds_action,
            self.notifications_action,
            self.sale_tax_action,
            self.xp_sorts_action,
            self.reading_action,
            self.preferences_action,
        ):
            action.setEnabled(not locked)
        if locked:
            self.recipes_action.setEnabled(False)
        else:
            self._show_recipes_wait()
        self._enable_for_selection()  # what needs a selection, only when idle
        self.panel.show_running(locked, stoppable=stoppable)

    def _show_progress(self, count: int, total: int, text: str) -> None:
        """Show how far the update is, and its current step."""
        self.panel.show_step(count, total, text)
        self.statusBar().showMessage(text)

    def _update_finished(self, message: str) -> None:
        """Unlock the window, log the result and rank again with the new prices."""
        self.running = None
        self._lock(False)
        self.log.appendPlainText(message)
        self.show_prices()  # prices were saved: rank again
        self.statusBar().showMessage(message.splitlines()[0])
        QApplication.alert(self)  # the player may be in the game window
        if self._close_when_done:
            self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Closing during an update stops it first, so the automation ends cleanly (the clipboard
        restored, the focus tracker released); the window closes when it has stopped. During the
        recipe download, it closes when the download ends, so its files are not left half replaced."""
        if self.updating_recipes:
            self._close_when_done = True
            self.statusBar().showMessage(_("The window closes when the download ends."))
            event.ignore()
            return
        if self.running is None:
            self._remember_layout()
            event.accept()
            return
        self._close_when_done = True
        self.stop_update()
        event.ignore()

    # ---- what the window remembers for the next run
    def _restore_layout(self) -> None:
        """The size, place and tab choices of the last run (state.yaml), where there are any."""
        if self._config.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(self._config.window_geometry.encode("ascii")))
        for kind, page in self.pages.items():
            if kind in self._config.tabs:
                page.restore(self._config.tabs[kind])

    def _remember_layout(self) -> None:
        """Save them as the window closes. A file that cannot be written is logged: it does not keep
        the window open."""
        geometry = bytes(self.saveGeometry().toBase64().data()).decode("ascii")
        tabs = {kind: page.choices() for kind, page in self.pages.items()}
        if (geometry, tabs) == (self._config.window_geometry, self._config.tabs):
            return
        self._config.window_geometry, self._config.tabs = geometry, tabs
        try:
            save_state(self._config)
        except DataFileError as error:
            logger.warning(_("The window's size and choices were not saved for next time: %s"), error)

    # ---- the update's questions, as dialogs (tests answer them through ``prompts``)
    def confirm_update(self, text: str) -> bool:
        """Ask the user to confirm an update before it starts."""
        return confirm(self, _("Update prices"), text, _("Update"))

    def ask_market_open(self, category: str) -> bool:
        """Ask the user to open a market in the game; False when they stop instead."""
        QApplication.alert(self)
        text = _("Open the {0} market in the game and click Ready.").format(market_label(category))
        if self.running is not None and self.running.automated:
            text += " " + _("Then click the Dofus window: the reading starts.")
        box = question_box(self, _("Update prices"), text)
        ready = box.addButton(_("Ready"), QMessageBox.ButtonRole.AcceptRole)
        make_primary(ready)
        box.addButton(_("Stop"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton() is ready
        box.deleteLater()
        return clicked

    def offer_typing(self, category: str) -> bool:
        """Ask whether to type the prices that could not be read."""
        QApplication.alert(self)
        text = _("The prices of some {0} were not read. Type them?").format(market_label(category))
        return confirm(self, _("Update prices"), text, _("Type them"), no=_("Skip"))

    def ask_price_list(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Ask for a list of prices in one form; None for each one left empty."""
        QApplication.alert(self)
        price_list = PriceListDialog(label, category, requests, game_language=self._config.game_language, parent=self)
        with _destroyed_after(price_list) as dialog:
            dialog.exec()
            return dialog.answers


def program_icon() -> QIcon:
    """The program's icon (``app/icons/icon.png``), shown by the window, its dialogs and the taskbar."""
    return QIcon(str(PROGRAM_ICON))


def main() -> int:  # pragma: no cover - opens a window; RankingWindow itself is tested
    """Open the window. Returns the exit code; a bad config file, or any error
    before the window is open, stops it with a message."""
    # The application menu's entry (scripts/install_desktop_entry.py): on Wayland, how the taskbar
    # knows the window as that entry, to show its name and icon and to pin it
    QApplication.setDesktopFileName(desktop_entry.APP_ID)
    if gnome_wayland_session():
        # As a Wayland window, not an X one (Qt's choice on GNOME): the automation's focus check
        # relies on X reporting no window while this program has the focus (app/services/desktop.py)
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    app = QApplication(sys.argv)
    app.setWindowIcon(program_icon())  # every window and dialog, as the application's own
    theme.load_fonts(app)
    try:
        language = saved_interface_language()  # first, so that even a problem with the files is told in it
        set_language(language)
        translate_qt(language)
        lock = lock_single_window(window_lock_path())  # held until the window closes
        if lock is None:
            QMessageBox.information(None, "Dofus Profits", _("Dofus Profits is already open."))
            return 1
        config = load_config()
        theme.apply(app, config.theme, config.font_size)  # before the window shows, so it opens dressed
        window = RankingWindow(config)
        window.show()
    except DataFileError as error:
        QMessageBox.critical(None, "Dofus Profits", data_file_error_text(error, _("The window was not opened")))
        return 1
    except Exception as error:
        tell_startup_error(error)
        return 1
    try:
        with ErrorReports(window, window.log.appendPlainText).installed():
            window.update_recipes_if_old()
            window.look_for_new_version()
            return app.exec()
    finally:
        wait_for_pending_notifications(NOTIFY_EXIT_TIMEOUT_SECONDS)
