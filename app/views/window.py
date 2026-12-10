"""The desktop window: the item ranking, the resource prices and the price updates.

Server, profession, sort and level range are chosen at the top; the table updates as soon as
one changes, best item first. All professions ranks every profession's items together
(``AllProfessions``), so items of several professions can be updated at once; the XP sorts are
off then, as they need the player's level in one profession. Items the chosen
sort cannot rank (they lack a value it needs) and items of unknown level are listed in their own
groups, as in the terminal. The results come
from ``Profession.ranking``, the same function the terminal's ranking uses, so both always agree.

Prices can be typed here: an item's sell price and its ingredients' prices (``PriceDialog``), or
the buy prices of the resources selected (``ResourcePriceDialog``), each saved as soon as it is
confirmed, as in the terminal. Each tab can also list what has no price yet: every item with a
recipe, or every ingredient of every profession's recipes.

Update prices runs the terminal's price update for the profession and level range shown
(``app/controllers/window_update.py``), or in the Resources tab for every resource listed, and Reread selected prices rereads the prices of the items or
resources selected: the items, then their ingredients, market by market, read from the game in
a background thread or typed, as the switch Read prices from the game automatically says (the same
setting as the terminal's). Prices to type come as one form per list (``PriceListDialog``).
While an update runs, the rest of the window is locked, so only the update writes the price files.

The menu bar's Settings opens the freshness thresholds and the game language's blacklist
(``SettingsDialog``), and asks for a recipe update now, as the terminal's Settings menu does; a
request is refused while the last download is recent (``recipes_update_wait``), as there.

At start, as in the terminal, the recipes are downloaded again from the game's API when the last download is older than the
threshold, with every game language's names (``app/controllers/recipes.py``); choosing another
game language at the top downloads nothing: it reads that language's names. The window is locked and empty meanwhile; then the files
are read. A data-file error is shown in the log with the file, the problem and how to restore a
backup, and the file is left as it is.

Items are known by their id (two may have the same name); the tables show each by its name in
brackets, as the terminal does, with its level when another item of the same market has that name too.

Texts go through ``_`` (``app/models/i18n.py``), as the terminal's: the window is in the language
chosen in Program language, and changing it there sets every text again at once.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QAction, QCloseEvent, QIcon, QKeySequence, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..controllers.recipes import (
    RecipesUpdateTooSoon,
    change_game_language,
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
    blacklists,
    game_readers,
    update_items,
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
from ..models.config import Blacklists, Config, Thresholds, load_config, save_state, saved_interface_language
from ..models.dofus_types import ItemId, market_label
from ..models.game_items import GameItems
from ..models.game_recipes import every_ingredient
from ..models.i18n import _, set_language
from ..models.io_utils import DataFileError, data_file_error_text
from ..models.languages import LANGUAGES
from ..models.path_utils import PROGRAM_ICON
from ..models.profession import AllProfessions, Profession
from ..models.professions import ALL_PROFESSIONS, profession_label
from ..models.ranking import SORTS, XP_LEVEL_WINDOW, Sort, sort_by_number
from ..models.servers import ServerRefused, server_label
from ..services import automation
from ..services.desktop_entry import APP_ID
from ..services.game_api import ApiError, download_from_api
from ..services.notifier import wait_for_pending_notifications
from .colors import LOSS_COLOR
from .price_dialogs import PriceDialog, PriceListDialog, ResourcePriceDialog
from .ranking_table import PROFIT, SORT_COLUMNS, RankingTable
from .resource_table import ResourceTable
from .settings_dialog import BLACKLIST_TAB, THRESHOLDS_TAB, SettingsDialog
from .update_log import UpdateLog

logger = logging.getLogger(__name__)

MIN_LEVEL, MAX_LEVEL = 1, 200

Loader = Callable[[str, str, GameItems], Profession]  # (server, profession, catalogue) -> its data
Starter = Callable[[Callable[[], None]], None]  # runs an update's work (in a background thread)

# Time background notifications get to finish when the window closes, as in the terminal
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
    """Run a price update in a background thread, so the window keeps answering."""
    threading.Thread(target=work, name="price-update", daemon=True).start()


class RankingWindow(QMainWindow):
    """The main window: the ranking tab, the resources tab, and the price updates.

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
        readers: Callable[[str], Mapping[str, Reader]] = game_readers,  # by game language
        download: Callable[[], None] = download_from_api,
    ) -> None:
        super().__init__()
        self._config = config
        self._load = load
        self._data: Profession | None = None
        self._ingredients: set[ItemId] | None = None  # every recipe's ingredients, read when first listed
        self._prompts = prompts or Prompts(
            confirm_update=self.confirm_update,
            go_to_market=self.ask_market_open,
            offer_manual_entry=self.offer_typing,
            ask_prices=self.ask_price_list,
            confirm_unverifiable=self.confirm_unverifiable_focus,
        )
        self._start = start
        self._backend = backend
        self._readers = readers
        self._download = download
        self._bridge = Bridge()
        self.running: PriceUpdate | None = None  # the update running, if any
        self.updating_recipes = False  # the recipes being downloaded, at start or on request
        self._recipes_requested = False  # the download running is the player's request
        self._close_when_done = False
        self.setWindowTitle("Dofus Profits")

        self._make_widgets()
        self._lay_out()
        self.retranslate()
        self._connect()
        self.load_data()
        self._enable_for_selection()

    def _make_widgets(self) -> None:
        """Create the window's widgets: the choices at the top, the buttons, the tables and the log.
        Their texts are set by ``retranslate``."""
        config = self._config
        self.server = QComboBox()
        for server in config.servers:
            self.server.addItem(server_label(server), server)
        self.server.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)  # a longer name added
        self.add_server_button = QToolButton()
        self.add_server_button.setText("+")
        self.remove_server_button = QToolButton()
        self.remove_server_button.setText("−")
        self.game_language = QComboBox()
        for language, name in LANGUAGES.items():
            self.game_language.addItem(name, language)
        self.game_language.setCurrentIndex(self.game_language.findData(config.game_language))
        self.interface_language = QComboBox()
        for language, name in LANGUAGES.items():
            self.interface_language.addItem(name, language)
        self.interface_language.setCurrentIndex(self.interface_language.findData(config.interface_language))
        self.profession = QComboBox()
        for profession in config.professions:
            self.profession.addItem("", profession)
        if len(config.professions) > 1:
            self.profession.addItem("", ALL_PROFESSIONS)  # every profession's items together
        # Named in the interface's language: the box follows a longer name after a change
        self.profession.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.sort = QComboBox()
        for sort in SORTS:
            if sort.number not in SORT_COLUMNS.values():
                self.sort.addItem("", sort.number)
        self.sort.setCurrentIndex(-1)  # empty while the table is sorted by a column's header
        self._column = PROFIT  # the header clicked last; the window opens sorted by profit, best on top
        self._turned = False  # chosen twice (a header or the box): the ranked items worst on top
        self._last_chosen = -1  # the box's entry chosen last, to know when it is chosen again
        self._box_labels: list[str] = []
        self.sort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.first_level = self._level_box(MIN_LEVEL)
        self.last_level = self._level_box(MAX_LEVEL)
        self.user_level = self._level_box(MAX_LEVEL)
        self.server_label = QLabel()
        self.game_language_label = QLabel()
        self.interface_language_label = QLabel()
        self.profession_label = QLabel()
        self.sort_label = QLabel()
        self.levels_label = QLabel()
        self.to_label = QLabel()
        self.user_level_label = QLabel()
        self.reload = QPushButton()
        self.edit_prices = QPushButton()
        self.edit_prices.setEnabled(False)
        # A search in each tab; case, accents and punctuation do not count
        self.item_search = self._search_box()
        self.resource_search = self._search_box()
        # Reread the prices of what is selected, even when recent.
        # Items are chosen by name by listing every item of the profession, then searching and
        # selecting them; a recipe is never typed in the window
        self.every_item = QCheckBox()
        self.every_item.setChecked(True)  # every item, priced or not, unless the player hides them
        self.update_selected = QPushButton()
        self.reread_items = QPushButton()
        self.every_resource = QCheckBox()
        self.edit_resources = QPushButton()
        self.edit_resources.setEnabled(False)
        self.reread_resources = QPushButton()
        self.update_prices = QPushButton()
        self.stop = QPushButton()
        self.stop.setEnabled(False)
        self.reading = QCheckBox()
        self.reading.setChecked(config.automation)
        self.progress = QProgressBar()
        self.progress.hide()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        self.table = RankingTable()
        self.resources = ResourceTable()
        self.tabs = QTabWidget()
        # The menu bar: settings, apart from the choices made at every use
        self.settings_menu = self.menuBar().addMenu("")
        self.thresholds_action = QAction(self)
        self.thresholds_action.setShortcut(QKeySequence.StandardKey.Preferences)
        self.blacklist_action = QAction(self)
        self.recipes_action = QAction(self)
        self.settings_menu.addAction(self.thresholds_action)
        self.settings_menu.addAction(self.blacklist_action)
        self.settings_menu.addSeparator()
        self.settings_menu.addAction(self.recipes_action)

    def retranslate(self) -> None:
        """Every text of the window in the interface's language: at start, and when it is changed.
        What the log already says stays as it was written."""
        self.server_label.setText(_("Server"))
        self.add_server_button.setToolTip(_("Add server"))
        self.remove_server_button.setToolTip(_("Remove the chosen server from the list; its prices are not deleted"))
        self.game_language_label.setText(_("Game language"))
        self.game_language.setToolTip(
            _("The language you play in: the item names are downloaded in it. The prices are kept")
        )
        self.interface_language_label.setText(_("Program language"))
        self.interface_language.setToolTip(_("The language of the program's texts; the game's does not change"))
        self.profession_label.setText(_("Profession"))
        for i in range(self.profession.count()):
            label = profession_label(self.profession.itemData(i))
            # The first letter only: capitalize() would lower German nouns ("alle Berufe")
            self.profession.setItemText(i, label[:1].upper() + label[1:])
        self.sort_label.setText(_("Sort by"))
        self._box_labels = [_(sort_by_number(self.sort.itemData(i)).label) for i in range(self.sort.count())]
        self.sort.setToolTip(_("Other orders; to sort by a column, click its title"))
        self._offer_xp_sorts()
        self.levels_label.setText(_("Levels"))
        self.to_label.setText(_("to"))
        self.user_level_label.setText(_("Your level in the profession"))
        self.reload.setText(_("Reload"))
        self.reload.setToolTip(_("Reads the files again, after updating prices in the terminal"))
        self.edit_prices.setText(_("Edit prices…"))
        self.edit_prices.setToolTip(_("The item's sell price and its ingredients' prices (or double-click the item)"))
        self.item_search.setPlaceholderText(_("Search item or set"))
        self.resource_search.setPlaceholderText(_("Search resource"))
        self.every_item.setText(_("Every item of the profession"))
        self.every_item.setToolTip(_("Also lists the items with a recipe that have no price yet"))
        self.update_selected.setText(_("Update selected"))
        self.update_selected.setToolTip(
            _("Updates the sell price of the selected items and the prices of their ingredients; recent ones are kept")
        )
        self.reread_items.setText(_("Reread selected prices"))
        self.reread_items.setToolTip(_("Reads the sell price of the selected items again, even recent ones"))
        self.every_resource.setText(_("Every resource"))
        self.every_resource.setToolTip(_("Also lists the recipes' ingredients that have no price yet"))
        self.edit_resources.setText(_("Edit prices…"))
        self.edit_resources.setToolTip(_("Buy price of the selected resources (or double-click the resource)"))
        self.reread_resources.setText(_("Reread selected prices"))
        self.reread_resources.setToolTip(_("Reads the buy price of the selected resources again, even recent ones"))
        self.update_prices.setText(_("Update prices…"))
        self._explain_update()
        self.stop.setText(_("Stop"))
        self.reading.setText(_("Read prices from the game automatically"))
        self._explain_reading()
        self.progress.setFormat(_("%v of %m"))
        self.log.setPlaceholderText(_("The progress of price updates shows here."))
        self.tabs.setTabText(0, _("Items"))
        self.tabs.setTabText(1, _("Resources"))
        self.settings_menu.setTitle(_("&Settings"))
        self.thresholds_action.setText(_("Freshness thresholds…"))
        self.blacklist_action.setText(_("Blacklist…"))
        self._show_recipes_wait()
        self.table.retranslate()
        self.resources.retranslate()
        self._show_sort_arrow()  # the box's entries, one of them maybe marked as turned around

    def _lay_out(self) -> None:
        """Place the widgets: the server on top, a tab for the items and one for the resources, then
        the update buttons and the log."""
        top = QHBoxLayout()
        top.addWidget(self.server_label)
        top.addWidget(self.server)
        top.addWidget(self.add_server_button)
        top.addWidget(self.remove_server_button)
        top.addWidget(self.game_language_label)
        top.addWidget(self.game_language)
        top.addWidget(self.interface_language_label)
        top.addWidget(self.interface_language)
        top.addStretch()
        top.addWidget(self.reload)

        filters = QHBoxLayout()
        for label, widget in ((self.profession_label, self.profession), (self.sort_label, self.sort)):
            filters.addWidget(label)
            filters.addWidget(widget)
        level_widgets: tuple[QWidget, ...] = (
            self.levels_label,
            self.first_level,
            self.to_label,
            self.last_level,
            self.user_level_label,
            self.user_level,
        )
        for level_widget in level_widgets:
            filters.addWidget(level_widget)
        filters.addStretch()
        # A second row, so the window fits a 1366-pixel screen: what is listed, then what to do with it
        choosing = QHBoxLayout()
        choosing.addWidget(self.item_search)
        choosing.addWidget(self.every_item)
        choosing.addStretch()
        choosing.addWidget(self.edit_prices)
        choosing.addWidget(self.update_selected)
        choosing.addWidget(self.reread_items)
        items_tab = QWidget()
        items_layout = QVBoxLayout(items_tab)
        items_layout.addLayout(filters)
        items_layout.addLayout(choosing)
        items_layout.addWidget(self.table)

        resource_filters = QHBoxLayout()
        resource_filters.addWidget(self.resource_search)
        resource_filters.addWidget(self.every_resource)
        resource_filters.addStretch()
        resource_filters.addWidget(self.edit_resources)
        resource_filters.addWidget(self.reread_resources)
        resources_tab = QWidget()
        resources_layout = QVBoxLayout(resources_tab)
        resources_layout.addLayout(resource_filters)
        resources_layout.addWidget(self.resources)

        self.tabs.addTab(items_tab, "")
        self.tabs.addTab(resources_tab, "")

        updates = QHBoxLayout()
        updates.addWidget(self.update_prices)
        updates.addWidget(self.stop)
        updates.addWidget(self.reading)
        updates.addWidget(self.progress, 1)
        updates.addStretch()  # the buttons keep their size while the bar is hidden

        layout = QVBoxLayout()
        layout.addLayout(top)
        layout.addWidget(self.tabs)
        layout.addLayout(updates)
        layout.addWidget(self.log)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.resize(1200, 700)

    def _connect(self) -> None:
        """Connect each widget to what it does, and list the widgets locked while an update runs."""
        self.server.currentIndexChanged.connect(self.load_data)
        self.add_server_button.clicked.connect(self.choose_new_server)
        self.remove_server_button.clicked.connect(self.remove_chosen_server)
        self.profession.currentIndexChanged.connect(self.load_data)
        self.reload.clicked.connect(self.load_data)
        self.edit_prices.clicked.connect(self.open_price_dialog)
        self.table.itemSelectionChanged.connect(self._enable_for_selection)
        self.resources.itemSelectionChanged.connect(self._enable_for_selection)
        self.item_search.textChanged.connect(self._search_items)
        self.resource_search.textChanged.connect(self._search_resources)
        self.reread_items.clicked.connect(self.start_items_reread)
        self.update_selected.clicked.connect(self.start_selected_update)
        self.every_item.toggled.connect(self.show_ranking)
        self.reread_resources.clicked.connect(self.start_resources_reread)
        self.every_resource.toggled.connect(self.show_resources)
        self.edit_resources.clicked.connect(self.open_resource_dialog)
        self.table.itemDoubleClicked.connect(lambda *_args: self.open_price_dialog())
        self.resources.itemDoubleClicked.connect(lambda *_args: self.open_resource_dialog())
        self.sort.currentIndexChanged.connect(self._box_changed)
        self.sort.activated.connect(self._box_chosen)
        self.table.header().sectionClicked.connect(self.sort_by_column)
        self.resources.header().sectionClicked.connect(self.sort_resources_by_column)
        for box in (self.first_level, self.last_level, self.user_level):
            box.valueChanged.connect(self.show_ranking)
        self.update_prices.clicked.connect(self.start_tab_update)
        self.tabs.currentChanged.connect(self._explain_update)
        self.stop.clicked.connect(self.stop_update)
        self.reading.toggled.connect(self.switch_reading)
        self.game_language.activated.connect(self.choose_game_language)  # chosen by the player only
        self.interface_language.activated.connect(self.choose_interface_language)
        self.thresholds_action.triggered.connect(lambda: self.open_settings(THRESHOLDS_TAB))
        self.blacklist_action.triggered.connect(lambda: self.open_settings(BLACKLIST_TAB))
        self.recipes_action.triggered.connect(self.request_recipes_update)
        self.settings_menu.aboutToShow.connect(self._show_recipes_wait)  # the wait left, as of now
        # Locked while an update runs: they read or write the prices it is writing
        self._locked: tuple[QWidget, ...] = (
            self.server,
            self.add_server_button,
            self.remove_server_button,
            self.profession,
            self.sort,
            self.first_level,
            self.last_level,
            self.user_level,
            self.reload,
            self.update_prices,
            self.reading,
            self.game_language,
            self.interface_language,
            self.every_item,
            self.every_resource,
        )

    def _search_box(self) -> QLineEdit:
        """A search field of the same width in both tabs."""
        box = QLineEdit()
        box.setClearButtonEnabled(True)
        box.setFixedWidth(box.fontMetrics().averageCharWidth() * 32)  # the same in both tabs, about 30 letters
        return box

    def _level_box(self, value: int) -> QSpinBox:
        """A level field limited to the game's levels."""
        box = QSpinBox()
        box.setRange(MIN_LEVEL, MAX_LEVEL)
        box.setValue(value)
        return box

    # ---- choices
    def chosen_sort(self) -> Sort:
        """The sort in use: the header clicked, or the box's entry."""
        return sort_by_number(SORT_COLUMNS[self._column] if self._by_column() else self.sort.currentData())

    def _by_column(self) -> bool:
        """True when a column's header chose the sort (the box then shows nothing)."""
        return self.sort.currentIndex() < 0

    def sort_by_column(self, column: int) -> None:
        """A header clicked: its sort, best on top; the same header again: the other way round.
        A column without a sort keeps the order."""
        if column not in SORT_COLUMNS:
            self._show_sort_arrow()  # Qt moved the arrow on the click: put it back
            return
        by_column = self._by_column()
        turned = by_column and column == self._column and not self._turned
        self._column = column
        self._last_chosen = -1
        if not by_column:
            self.sort.setCurrentIndex(-1)  # the box empty again; shows the ranking, best on top
        self._turned = turned
        self.show_ranking()

    def _box_changed(self) -> None:
        """Another sort in the box (or the box emptied by a header): best on top."""
        self._turned = False
        self.show_ranking()

    def _box_chosen(self, index: int) -> None:
        """The user chose an entry of the box; the one already chosen: the other way round, as a
        header clicked again. Qt says so only through ``activated``."""
        if index == self._last_chosen:
            self._turned = not self._turned
            self.show_ranking()
        self._last_chosen = index

    def turned_around(self) -> bool:
        """The ranked items worst on top: the header or the box's entry sorted by was chosen again."""
        return self._turned

    def _show_sort_arrow(self) -> None:
        """The arrow on the header sorted by, pointing as the numbers go down the ranking; none for
        the sorts of the box."""
        header = self.table.header()
        for i, label in enumerate(self._box_labels):  # a box's sort has no arrow: its text says it
            turned = i == self.sort.currentIndex() and self._turned
            self.sort.setItemText(i, label + _(" (reversed)") if turned else label)
        if not self._by_column():
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
            return
        # Every sort ranks the best last (ranking.py); the window shows it first unless turned
        ascending = self.chosen_sort().descending != self.turned_around()
        header.setSortIndicator(
            self._column, Qt.SortOrder.AscendingOrder if ascending else Qt.SortOrder.DescendingOrder
        )

    def _offer_xp_sorts(self) -> None:
        """The XP sorts on, but off with All professions: they need the player's level in one
        profession. One chosen then gives way to the ranking by profit, as the window opens."""
        every = self.profession.currentData() == ALL_PROFESSIONS
        model = self.sort.model()
        assert isinstance(model, QStandardItemModel)  # a QComboBox's own model
        why = _("Needs your level in one profession: choose a single profession")
        for i in range(self.sort.count()):
            if sort_by_number(self.sort.itemData(i)).uses_xp:
                entry = model.item(i)
                entry.setEnabled(not every)
                entry.setToolTip(why if every else "")
        if every and not self._by_column() and self.chosen_sort().uses_xp:
            self._column = PROFIT
            self.sort.setCurrentIndex(-1)

    def chosen_levels(self) -> tuple[int, int] | None:
        """The range chosen, or None when it is backwards: the terminal refuses it too, and both must agree."""
        first, last = self.first_level.value(), self.last_level.value()
        return (first, last) if first <= last else None

    # ---- data
    def load_data(self) -> None:
        """Read the chosen server's and profession's files, then show the ranking and the resources."""
        self._data = None
        self._ingredients = None  # the recipes may have changed too: read again when listed
        self._offer_xp_sorts()
        server, profession = self.server.currentData(), self.profession.currentData()
        if server is None or profession is None:
            self.statusBar().showMessage(_("No server or profession in config/config.yaml."))
        else:
            try:
                catalogue = GameItems.load(self._config.game_language)
                if profession == ALL_PROFESSIONS:
                    self._data = AllProfessions([self._load(server, p, catalogue) for p in self._config.professions])
                else:
                    self._data = self._load(server, profession, catalogue)
            except DataFileError as error:
                # The file is never written: it may still be recovered
                self.log.appendPlainText(data_file_error_text(error, _("The data was not loaded")))
                self.statusBar().showMessage(_("Error in a data file: {0}").format(error))
        self.show_prices()

    def update_recipes_if_old(self) -> None:
        """At start, as in the terminal: download the recipes again when the last download is older
        than the threshold, then read the files again. The window is locked and empty meanwhile,
        so nothing is ranked or saved with the recipes being replaced."""
        if recipes_outdated(self._config):
            self._start_recipes_download(requested=False)

    def request_recipes_update(self) -> None:
        """The terminal's "Update the recipes from the API now", as after a game update: refused,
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
        text = _("Updating the recipes from the API…")
        self.updating_recipes = True
        self._recipes_requested = requested
        self._data = None
        self.show_prices()
        self._lock(True, stoppable=False)  # not stopped halfway: the files would mix new and old ones
        self.progress.setRange(0, 0)  # busy: there is no count to show
        self.log.appendPlainText(text)
        self.statusBar().showMessage(text)
        self._start(self._download_recipes)

    def choose_game_language(self) -> None:
        """The same setting as the terminal's "Game language": another language is saved for the
        next runs (state.yaml) and its names shown. Nothing is downloaded: every language's names
        came with the last download. Prices are kept, by item id."""
        language = self.game_language.currentData()
        if language == self._config.game_language:
            return
        chosen = LANGUAGES[language]
        changed = False
        try:
            changed = change_game_language(self._config, language)
        except DataFileError as error:
            text = data_file_error_text(error, _("The language change was interrupted"))
        else:
            if changed:
                text = _("Game language: {0}. The item names are in that language; the prices were kept.").format(
                    chosen
                )
            else:
                text = _(
                    "The names in {0} have not been downloaded yet: they come with the next recipe update, when "
                    "starting with internet. The language stays {1}."
                ).format(chosen, LANGUAGES[self._config.game_language])
        # The language saved, or the last one when it could not be
        self.game_language.setCurrentIndex(self.game_language.findData(self._config.game_language))
        self.log.appendPlainText(text)
        if changed:
            self.load_data()
        if self._data is not None:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])

    def choose_interface_language(self) -> None:
        """The same setting as the terminal's "Program language": every text of the window in the
        language chosen, at once, saved for the next runs (state.yaml). The game's language does not
        change; what the log already says stays as it was written."""
        language = self.interface_language.currentData()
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
            self.statusBar().showMessage(_("The choice was not saved for next time: {0}").format(error))
            return
        self.statusBar().showMessage(_("Program language: {language}.").format(language=LANGUAGES[language]))

    def choose_new_server(self) -> None:
        """The terminal's "Adicionar servidor": a name asked until one can be added, or none is given;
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
                self.statusBar().showMessage(_("The server list was not saved: {0}").format(error))
                return
            break
        self.server.addItem(server_label(name), name)
        self.server.setCurrentIndex(self.server.count() - 1)  # its prices, if it had some, are shown
        self.statusBar().showMessage(_("Server {0} added.").format(server_label(name)))

    def remove_chosen_server(self) -> None:
        """The terminal's "Remover servidor", for the server chosen: confirmed, taken off the list and
        saved; its prices are kept. Another server is then shown."""
        server = self.server.currentData()
        if server is None:
            return
        if len(self._config.servers) <= 1:
            self.statusBar().showMessage(_("The only server on the list cannot be removed."))
            return
        question = _(
            "Remove {0} from the list? Its prices are not deleted: they stay in {1}, and come back if "
            "it is added again."
        ).format(server_label(server), server_prices_dir(server))
        if not self.confirm_server_removal(question):
            return
        try:
            remove_server(self._config, server)
        except (ServerRefused, DataFileError) as error:
            self.statusBar().showMessage(_("The server list was not saved: {0}").format(error))
            return
        self.server.removeItem(self.server.currentIndex())  # the next one is chosen and shown
        self.statusBar().showMessage(_("Server {0} removed from the list.").format(server_label(server)))

    # ---- the servers' questions, as dialogs (tests answer them)
    def ask_server_name(self, problem: str | None) -> str | None:
        """Ask a new server's name, saying first why the last one was refused; None when cancelled."""
        label = _("Server name:")
        if problem:
            label = problem + "\n\n" + label
        text, given = QInputDialog.getText(self, _("Add server"), label)
        return text if given else None

    def confirm_server_removal(self, text: str) -> bool:
        """Ask the player to confirm taking a server off the list."""
        answer = QMessageBox.question(self, _("Remove server"), text)
        return answer == QMessageBox.StandardButton.Yes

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
        self.updating_recipes = False
        self._recipes_requested = False
        self._lock(False)
        self.log.appendPlainText(text)
        self.load_data()
        if self._data is not None:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])
        if self._close_when_done:
            self.close()

    def open_settings(self, tab: int = THRESHOLDS_TAB) -> None:
        """The terminal's Settings: the freshness thresholds and the game language's blacklist, saved
        together when the dialog is accepted; nothing changes when it is cancelled."""
        chosen = self.ask_settings(tab)
        if chosen is None:
            return
        thresholds, blacklist = chosen
        if thresholds == self._config.thresholds and blacklist == self._config.blacklist:
            return
        try:
            change_settings(self._config, thresholds, blacklist)
        except SettingRefused as refused:
            self.statusBar().showMessage(str(refused))
            return
        except DataFileError as error:
            self.statusBar().showMessage(_("The settings were not saved: {0}").format(error))
            return
        self._show_recipes_wait()
        self.statusBar().showMessage(_("Settings saved."))

    def ask_settings(self, tab: int) -> tuple[Thresholds, Blacklists] | None:
        """The settings dialog, opened on ``tab``: the thresholds and the blacklist chosen, or None when cancelled."""
        try:
            catalogue = GameItems.load(self._config.game_language)
        except DataFileError:
            catalogue = GameItems({})  # no name can be added: the log already says why the files were not read
        dialog = SettingsDialog(self._config, catalogue, tab=tab, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.thresholds, dialog.blacklist

    def show_prices(self) -> None:
        """Show the ranking and the resources again: prices were read, saved or typed."""
        self.show_ranking()
        self.show_resources()

    def show_resources(self) -> None:
        """Every resource of the server with its buy price, in the order chosen; with Every
        resource ticked, also every ingredient of the recipes that has no price yet."""
        every = self._data is not None and self.every_resource.isChecked()
        self.resources.fill(self._data, self._every_ingredient() if every else ())
        if self._data is not None:
            self._search_resources()

    def _every_ingredient(self) -> set[ItemId]:
        """Every ingredient of every profession's recipes, read once until the files are read again.
        A damaged recipe file is said as any other and lists none of them; the rest is shown."""
        if self._ingredients is None:
            try:
                self._ingredients = every_ingredient()
            except DataFileError as error:
                self.log.appendPlainText(data_file_error_text(error, _("Resources without a price were not listed")))
                self.statusBar().showMessage(_("Error in a data file: {0}").format(error))
                self._ingredients = set()
        return self._ingredients

    def sort_resources_by_column(self, column: int) -> None:
        """A header clicked: its order, from A or the cheapest; the same header again: the other way
        round (unknown prices stay last)."""
        self.resources.choose_column(column)
        self.show_resources()

    def show_ranking(self) -> None:
        """Rank the profession's items with the choices made at the top, and show them."""
        sort = self.chosen_sort()
        self._show_sort_arrow()
        for widget in (self.levels_label, self.first_level, self.to_label, self.last_level):
            widget.setVisible(not sort.uses_xp)
        for widget in (self.user_level_label, self.user_level):
            widget.setVisible(sort.uses_xp)

        self.table.clear_keeping_selection()
        levels = self.chosen_levels()
        backwards = levels is None and not sort.uses_xp
        for box in (self.first_level, self.last_level):
            box.setStyleSheet(f"color: {LOSS_COLOR}" if backwards else "")
        if self._data is None:
            return
        if backwards:
            self.statusBar().showMessage(
                _("Invalid level range: the first level must be lower than or equal to the last.")
            )
            return
        every = self.every_item.isChecked()
        if sort.uses_xp:
            ranking = self._data.ranking(sort, user_level=self.user_level.value(), every_recipe=every)
        else:
            ranking = self._data.ranking(sort, levels=levels, every_recipe=every)
        self.table.fill(ranking, turned=self.turned_around())
        self._search_items()
        self.statusBar().showMessage(
            _("Ranked: {0} · Incomplete calculation: {1} · Unknown level: {2}").format(
                len(ranking.ranked), len(ranking.incomplete), len(ranking.unknown_level)
            )
        )

    # ---- searching and selecting
    def _search_items(self) -> None:
        """Hide the items the search leaves out; a selected row may have been hidden."""
        self.table.search(self.item_search.text())
        self._enable_for_selection()

    def _search_resources(self) -> None:
        """Show only the resources whose name contains the search."""
        self.resources.search(self.resource_search.text())
        self._enable_for_selection()

    def _enable_for_selection(self) -> None:
        """Enable the buttons that act on a selection, only when there is one and no update runs."""
        idle = self.running is None
        self.edit_prices.setEnabled(idle and self.table.selected_item() is not None)
        self.reread_items.setEnabled(idle and bool(self.table.selected_items()))
        self.update_selected.setEnabled(idle and bool(self.table.selected_items()))
        self.edit_resources.setEnabled(idle and bool(self.resources.selected()))
        self.reread_resources.setEnabled(idle and bool(self.resources.selected()))

    def open_price_dialog(self) -> None:
        """Type the selected item's prices; the ranking is shown again when any was saved."""
        item = self.table.selected_item()
        if self._data is None or item is None or self.running is not None:
            return
        dialog = PriceDialog(self._data, item, game_language=self._config.game_language, parent=self)
        dialog.exec()
        if dialog.saved:
            self.show_prices()  # prices were saved: rank again

    def open_resource_dialog(self) -> None:
        """Type the buy prices of the resources selected; the tables are shown again when any was saved."""
        resources = self.resources.selected()
        if self._data is None or not resources or self.running is not None:
            return
        dialog = ResourcePriceDialog(self._data, resources, game_language=self._config.game_language, parent=self)
        dialog.exec()
        if dialog.saved:
            self.show_prices()  # the items that use them are worth something else now

    # ---- reading prices from the game (the player's choice)
    def _explain_reading(self) -> None:
        """The tooltip says what the switch does as it is now: a single tooltip read as if the
        switch were off even when it was on."""
        if self.reading.isChecked():
            tip = _("On: the program opens the market in the game and reads the prices on screen")
        else:
            tip = _("Off: no click or key is sent to the game; you type the prices")
        self.reading.setToolTip(tip)

    def switch_reading(self, on: bool) -> None:
        """The same setting as the terminal's "Automatic price reading", saved for the next runs (state.yaml)."""
        self._explain_reading()
        self._config.automation = on
        try:
            save_state(self._config)
        except DataFileError as error:
            self.statusBar().showMessage(_("The choice was not saved for next time: {0}").format(error))
            return
        if on:
            self.statusBar().showMessage(_("Automatic price reading is on: the prices are read from the game."))
        else:
            self.statusBar().showMessage(
                _("Automatic price reading is off: the prices will be typed. No click or key is sent.")
            )

    # ---- updating prices (the terminal's price update, on what is shown)
    def update_levels(self) -> tuple[int, int] | None:
        """The levels an update covers: the range chosen, or with an XP sort the items within reach
        of the player's level. None when the range is backwards."""
        if self.chosen_sort().uses_xp:
            user = self.user_level.value()
            return max(MIN_LEVEL, user - XP_LEVEL_WINDOW), user
        return self.chosen_levels()

    def _on_resources_tab(self) -> bool:
        """True when the Resources tab is the one shown."""
        return self.tabs.currentIndex() == 1

    def _explain_update(self) -> None:
        """The tooltip of Update prices says what it updates in the tab shown."""
        if self._on_resources_tab():
            tip = _("Updates the buy prices of the resources listed; recent ones are kept")
        else:
            tip = _("Updates the prices of the profession's items at the chosen levels, and of their ingredients")
        self.update_prices.setToolTip(tip)

    def start_tab_update(self) -> None:
        """Update prices: the items of the levels shown in the Items tab, the resources listed in
        the Resources tab."""
        if self._on_resources_tab():
            self.start_resources_update()
        else:
            self.start_update()

    def start_resources_update(self) -> None:
        """The price update on every resource listed (the search does not count): their buy prices,
        recent ones kept."""
        items = self.resources.listed()
        if self._data is None or self.running is not None:
            return
        if not items:
            self.statusBar().showMessage(_("No resources are listed."))
            return
        question = _("Update the buy prices of {0} listed resource(s)?").format(len(items))
        question += "\n\n" + _("Recent prices are kept.") + " " + self._how_prices_come()
        if not self._prompts.confirm_update(question):
            return
        book, catalogue = self._data.resources, self._data.catalogue
        blacklist, hours = self._config.blacklist.resources, self._config.thresholds.resource_update_hours
        self._run(
            lambda io: update_resources(
                book, items, catalogue=catalogue, blacklist=blacklist, io=io, max_age_hours=hours
            )
        )

    def start_update(self) -> None:
        """Confirm with the item count, as the terminal does for a level range, then update in the background."""
        levels = self.update_levels()
        if self._data is None or levels is None or self.running is not None:
            return
        data = self._data
        every = data.name == ALL_PROFESSIONS
        profession = self.profession.currentText()
        items, unknown = data.recipes_in_levels(*levels)
        if not items:
            if every:
                text = _("There are no items of level {0}-{1} in any profession.").format(*levels)
            else:
                text = _("There are no {0} items of level {1}-{2}.").format(profession, *levels)
            self.statusBar().showMessage(text)
            return
        if every:
            question = _(
                "Update the prices of {0} items of every profession of level {1}-{2} and of their ingredients?"
            )
            question = question.format(len(items), *levels)
        else:
            question = _("Update the prices of {0} {1} items of level {2}-{3} and of their ingredients?").format(
                len(items), profession, *levels
            )
        question += "\n\n" + _("Recent prices are kept.") + " " + self._how_prices_come()
        if unknown:
            if every:
                left_out = _("{0} recipe(s) without a known level are left out of the range.").format(unknown)
            else:
                left_out = _("{0} {1} recipe(s) without a known level are left out of the range.").format(
                    unknown, profession
                )
            question += "\n\n" + left_out
        if not self._prompts.confirm_update(question) or not self._keep_listed(items):
            return
        config = self._config
        self._run(
            lambda io: update_profits(
                data, items, thresholds=config.thresholds, blacklists=blacklists(config), io=io, levels=levels
            )
        )

    def start_selected_update(self) -> None:
        """The price update on the items selected (as the terminal's choice by name): their sell prices, then
        their ingredients' buy prices; recent prices are kept."""
        items = self.table.selected_items()
        if self._data is None or not items or self.running is not None:
            return
        question = _("Update the prices of {0} selected item(s) and of their ingredients?").format(len(items))
        question += "\n\n" + _("Recent prices are kept.") + " " + self._how_prices_come()
        if not self._prompts.confirm_update(question) or not self._keep_listed(items):
            return
        data, config = self._data, self._config
        self._run(
            lambda io: update_profits(data, items, thresholds=config.thresholds, blacklists=blacklists(config), io=io)
        )

    def start_items_reread(self) -> None:
        """Reread the items selected: their sell prices, read again even when recent."""
        items = self.table.selected_items()
        if self._data is None or not items or self.running is not None:
            return
        question = _("Read the sell price of {0} selected item(s) again, even recent ones?").format(len(items))
        if not self._prompts.confirm_update(question + "\n\n" + self._how_prices_come()):
            return
        if not self._keep_listed(items):
            return
        data, config = self._data, self._config
        self._run(lambda io: update_items(data, items, blacklists=blacklists(config), io=io))

    def start_resources_reread(self) -> None:
        """Reread the resources selected: their buy prices, read again even when recent."""
        items = self.resources.selected()
        if self._data is None or not items or self.running is not None:
            return
        question = _("Read the buy price of {0} selected resource(s) again, even recent ones?").format(len(items))
        if not self._prompts.confirm_update(question + "\n\n" + self._how_prices_come()):
            return
        book, catalogue, blacklist = self._data.resources, self._data.catalogue, self._config.blacklist.resources
        self._run(lambda io: update_resources(book, items, catalogue=catalogue, blacklist=blacklist, io=io))

    def _keep_listed(self, items: list[ItemId]) -> bool:
        """Every item updated stays listed, even while its price is unknown, as in the terminal.
        False when a file could not be written: the update does not start."""
        assert self._data is not None
        try:
            for item in items:
                self._data.items.ensure_record(item)
        except DataFileError as error:
            self.log.appendPlainText(data_file_error_text(error, _("The update did not start")))
            self.statusBar().showMessage(_("Error in a data file: {0}").format(error))
            return False
        return True

    def _how_prices_come(self) -> str:
        """What the update confirmation says about how the prices are obtained (read or typed)."""
        text = _("The program says which market to open in the game.")
        if self._config.automation:
            return (
                text
                + " "
                + _(
                    "The prices are read from the game when you click the Dofus window. To stop: the F8 key, "
                    "the mouse in the top left corner of the screen, a click on another window, or the Stop "
                    "button."
                )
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
            readers=self._readers(self._config.game_language),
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
        for action in (self.thresholds_action, self.blacklist_action):
            action.setEnabled(not locked)
        if locked:
            self.recipes_action.setEnabled(False)
        else:
            self._show_recipes_wait()
        self._enable_for_selection()  # what needs a selection, only when idle
        self.stop.setEnabled(locked and stoppable)
        self.progress.setVisible(locked)
        self.progress.reset()

    def _show_progress(self, count: int, total: int, text: str) -> None:
        """Show how far the update is, and its current step."""
        self.progress.setRange(0, total)
        self.progress.setValue(count)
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
            self.statusBar().showMessage(_("The window closes when the recipe update ends."))
            event.ignore()
            return
        if self.running is None:
            event.accept()
            return
        self._close_when_done = True
        self.stop_update()
        event.ignore()

    # ---- the update's questions, as dialogs (tests answer them through ``prompts``)
    def confirm_update(self, text: str) -> bool:
        """Ask the user to confirm an update before it starts."""
        answer = QMessageBox.question(self, _("Update prices"), text)
        return answer == QMessageBox.StandardButton.Yes

    def ask_market_open(self, category: str) -> bool:
        """Ask the user to open a market in the game; False when they stop instead."""
        QApplication.alert(self)
        box = QMessageBox(self)
        box.setWindowTitle(_("Update prices"))
        text = _("Open the {0} market in the game and click Ready.").format(market_label(category))
        if self.running is not None and self.running.automated:
            text += " " + _("Then click the Dofus window: the reading starts.")
        box.setText(text)
        ready = box.addButton(_("Ready"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(_("Stop"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is ready

    def offer_typing(self, category: str) -> bool:
        """Ask whether to type the prices that could not be read."""
        QApplication.alert(self)
        answer = QMessageBox.question(
            self,
            _("Update prices"),
            _("The prices of some {0} were not read. Type them?").format(market_label(category)),
        )
        return answer == QMessageBox.StandardButton.Yes

    def ask_price_list(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Ask for a list of prices in one form; None for each one left empty."""
        QApplication.alert(self)
        dialog = PriceListDialog(label, category, requests, game_language=self._config.game_language, parent=self)
        dialog.exec()
        return dialog.answers

    def confirm_unverifiable_focus(self) -> bool:
        """Warn that the focused window cannot be checked here, and ask whether to go on."""
        answer = QMessageBox.warning(
            self,
            _("Update prices"),
            _(
                "On this system the window in focus cannot be checked (on Wayland, for example).\n"
                "The automation will send clicks and keys to whichever window is in focus. To stop it: the "
                "F8 key, or the mouse in the top left corner of the screen.\n"
                "\n"
                "Continue anyway?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes


def program_icon() -> QIcon:
    """The program's icon (``app/icons/icon.png``), shown by the window, its dialogs and the taskbar."""
    return QIcon(str(PROGRAM_ICON))


def main() -> int:  # pragma: no cover - opens a window; RankingWindow itself is tested
    """Open the window. Returns the exit code; a bad config file stops it with a message."""
    # The application menu's entry (scripts/install_desktop_entry.py): on Wayland, how the taskbar
    # knows the window as that entry, to show its name and icon and to pin it
    QApplication.setDesktopFileName(APP_ID)
    app = QApplication(sys.argv)
    app.setWindowIcon(program_icon())  # every window and dialog, as the application's own
    language = saved_interface_language()  # first, so that even a problem with the files is told in it
    set_language(language)
    translate_qt(language)
    try:
        config = load_config()
    except DataFileError as error:
        QMessageBox.critical(None, "Dofus Profits", data_file_error_text(error, _("The window was not opened")))
        return 1
    window = RankingWindow(config)
    window.show()
    window.update_recipes_if_old()
    try:
        return app.exec()
    finally:
        wait_for_pending_notifications(NOTIFY_EXIT_TIMEOUT_SECONDS)
