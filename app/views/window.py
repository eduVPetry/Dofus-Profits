"""The desktop window: the item ranking, the resource prices and the price updates.

Server, profession, sort and level range are chosen at the top; the table updates as soon as
one changes, best item first. Items the chosen sort cannot rank (they lack a value it needs)
and items of unknown level are listed in their own groups, as in the terminal. The results come
from ``Profession.ranking``, the same function the terminal's ranking uses, so both always agree.

Prices can be typed here: an item's sell price and its ingredients' prices (``PriceDialog``), or
the buy prices of the resources selected (``ResourcePriceDialog``), each saved as soon as it is
confirmed, as in the terminal. Each tab can also list what has no price yet: every item with a
recipe, or every ingredient of every profession's recipes.

Atualizar preços runs the terminal's price update for the profession and level range shown
(``app/controllers/window_update.py``), or in the Recursos tab for every resource listed, and Reler preços rereads the prices of the items or
resources selected: the items, then their ingredients, market by market, read from the game in
a background thread or typed, as the switch Ler preços do jogo automaticamente says (the same
setting as the terminal's). Prices to type come as one form per list (``PriceListDialog``).
While an update runs, the rest of the window is locked, so only the update writes the price files.

At start, as in the terminal, prices still saved by item name are converted to the files by item
id once the player agrees (``app/controllers/conversion.py``): the window opens only after a yes.
Then the recipes are downloaded again from the game's API when the last download is older than the
threshold, with every game language's names (``app/controllers/recipes.py``); choosing another
game language at the top downloads nothing: it reads that language's names. The window is locked and empty meanwhile; then the files
are read. A data-file error is shown in the log with the file, the problem and how to restore a
backup, and the file is left as it is.

Items are known by their id (two may have the same name); the tables show each by its name in
brackets, as the terminal does, with its level when another item of the same market has that name too.

Texts go through ``_`` (``app/models/i18n.py``), as the terminal's: the window is in the language
chosen in Idioma do programa, and changing it there sets every text again at once.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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

from ..controllers.conversion import Conversion, Converted, NeedsInternet, conversion_needed, convert
from ..controllers.recipes import change_game_language, recipes_outdated, update_recipes
from ..controllers.refresh import PriceRequest
from ..controllers.servers import add_server, remove_server, server_prices_dir
from ..controllers.updates import UpdateIO, blacklists, update_items, update_profits, update_resources
from ..controllers.window_update import (
    Bridge,
    PriceUpdate,
    Prompts,
    Reader,
    View,
    data_file_error_text,
    desktop_backend,
    game_readers,
)
from ..models import backup
from ..models.backup import BackupError
from ..models.config import Config, load_config, save_state, saved_interface_language
from ..models.dofus_types import ItemId, market_label
from ..models.english_names import rename_to_english
from ..models.game_items import GameItems
from ..models.game_recipes import every_ingredient
from ..models.i18n import INTERFACE_LANGUAGES, _, set_language
from ..models.io_utils import DataFileError
from ..models.languages import GAME_LANGUAGES
from ..models.path_utils import DataLayoutError, check_data_moved
from ..models.price_copy import CopyError, LeftOut
from ..models.profession import Profession
from ..models.professions import profession_label
from ..models.ranking import SORTS, XP_LEVEL_WINDOW, Sort, sort_by_number
from ..models.servers import ServerRefused, server_label
from ..services import automation
from ..services.game_api import ApiError, download_from_api
from ..services.notifier import wait_for_pending_notifications
from .colors import LOSS_COLOR
from .price_dialogs import PriceDialog, PriceListDialog, ResourcePriceDialog
from .ranking_table import PROFIT, SORT_COLUMNS, RankingTable
from .resource_table import ResourceTable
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


@dataclass(frozen=True)
class StartDialogs:
    """The question and the message of the start, before the window can be used (tests answer them)."""

    convert: Callable[[str], bool]  # convert the prices as this text describes?
    failed: Callable[[str], None]  # the conversion did not happen, for the reason in this text; the window closes


def conversion_text(conversion: Conversion) -> str:
    """What converting the prices means and involves, as the terminal says it."""
    servers = ", ".join(server_label(server) for server in conversion.servers)
    steps = [_("fazer um backup dos seus dados em {0};").format(backup.DEFAULT_BACKUP_ROOT)]
    if conversion.download:
        steps.append(_("baixar o catálogo de itens do jogo pela API (é preciso estar conectado à internet);"))
    steps.append(
        _("copiar os preços para data/prices/. Os arquivos antigos, em data/servers/, não são alterados nem apagados.")
    )
    listed = "\n".join(f"  {number}. {step}" for number, step in enumerate(steps, start=1))
    return _(
        "Os preços agora são guardados pelo código de cada item no jogo, e não mais pelo nome: "
        "dois itens podem ter o mesmo nome, e os nomes mudam com o idioma do jogo.\n"
        "Os preços destes servidores ainda estão guardados pelo nome: {0}.\n"
        "Para continuar, o programa vai:\n{1}\n"
        "Um preço cujo nome não está no catálogo do jogo, ou é o de mais de um item, não é copiado: "
        "o programa diz quais, para você lê-los ou digitá-los de novo."
    ).format(servers, listed)


def _left_out_text(left: LeftOut) -> str:
    """Why a saved price was not copied: its name is no item's, or several items'."""
    if left.matches == 0:
        return _("{0}: [{1}] não está no catálogo do jogo").format(left.file, left.name)
    return _("{0}: [{1}] é o nome de {2} itens").format(left.file, left.name, left.matches)


def converted_text(converted: Converted) -> str:
    """How the conversion went, as the terminal says it: the backup, each server, the prices not copied."""
    lines = [_("Backup feito em {0}.").format(converted.backup)]
    for server, left_out in converted.left_out.items():
        if not left_out:
            lines.append(_("Preços de {0} convertidos.").format(server_label(server)))
            continue
        lines.append(
            _("Preços de {0} convertidos, menos {1} que não puderam ser copiados:").format(
                server_label(server), len(left_out)
            )
        )
        lines.extend(f"  {_left_out_text(left)}" for left in left_out)
    if any(converted.left_out.values()):
        lines.append(_("Leia ou digite esses preços de novo. Eles continuam nos arquivos antigos, em data/servers/."))
    return "\n".join(lines)


def not_converted_text(error: Exception) -> str:
    """Why the prices were not converted, as the terminal says it."""
    if isinstance(error, BackupError):
        return _("Não foi possível fazer o backup: {0}\nNenhum preço foi convertido. Nada foi alterado.").format(error)
    if isinstance(error, NeedsInternet):
        return _(
            "É preciso estar conectado à internet uma vez para converter os preços: o catálogo de itens do jogo "
            "não pôde ser baixado ({0}).\nNenhum preço foi convertido. Tente de novo com acesso à internet."
        ).format(error)
    if isinstance(error, CopyError):
        return _("Não foi possível converter os preços: {0}. A conversão será tentada de novo na próxima vez.").format(
            error
        )
    if isinstance(error, DataFileError):
        return data_file_error_text(error, _("A conversão dos preços foi interrompida"))
    return _("Não foi possível converter os preços: erro inesperado. A conversão será tentada de novo na próxima vez.")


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
        start_dialogs: StartDialogs | None = None,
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
        self._start_dialogs = start_dialogs or StartDialogs(
            convert=self.confirm_conversion, failed=self.conversion_failed
        )
        self._start = start
        self._backend = backend
        self._readers = readers
        self._download = download
        self._bridge = Bridge()
        self.running: PriceUpdate | None = None  # the update running, if any
        self.updating_recipes = False  # the prices being converted, or the recipes downloaded, at start
        self._closing_note = ""  # what closing the window waits for, meanwhile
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
        for language, name in GAME_LANGUAGES.items():
            self.game_language.addItem(name, language)
        self.game_language.setCurrentIndex(self.game_language.findData(config.game_language))
        self.interface_language = QComboBox()
        for language, name in INTERFACE_LANGUAGES.items():
            self.interface_language.addItem(name, language)
        self.interface_language.setCurrentIndex(self.interface_language.findData(config.interface_language))
        self.profession = QComboBox()
        for profession in config.professions:
            self.profession.addItem("", profession)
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

    def retranslate(self) -> None:
        """Every text of the window in the interface's language: at start, and when it is changed.
        What the log already says stays as it was written."""
        self.server_label.setText(_("Servidor"))
        self.add_server_button.setToolTip(_("Adicionar servidor"))
        self.remove_server_button.setToolTip(
            _("Remover o servidor escolhido da lista; os preços dele não são apagados")
        )
        self.game_language_label.setText(_("Idioma do jogo"))
        self.game_language.setToolTip(
            _("O idioma em que você joga: os nomes dos itens são baixados nele. Os preços são mantidos")
        )
        self.interface_language_label.setText(_("Idioma do programa"))
        self.interface_language.setToolTip(_("O idioma dos textos do programa; o do jogo não muda"))
        self.profession_label.setText(_("Profissão"))
        for i in range(self.profession.count()):
            self.profession.setItemText(i, profession_label(self.profession.itemData(i)).capitalize())
        self.sort_label.setText(_("Ordenar por"))
        self._box_labels = [_(sort_by_number(self.sort.itemData(i)).label) for i in range(self.sort.count())]
        self.sort.setToolTip(_("Outras ordenações; para ordenar por uma coluna, clique no título dela"))
        self.levels_label.setText(_("Níveis"))
        self.to_label.setText(_("a"))
        self.user_level_label.setText(_("Seu nível na profissão"))
        self.reload.setText(_("Recarregar"))
        self.reload.setToolTip(_("Lê os arquivos de novo, depois de atualizar preços pelo terminal"))
        self.edit_prices.setText(_("Editar preços…"))
        self.edit_prices.setToolTip(
            _("Preço de venda do item e preços dos ingredientes (ou clique duas vezes no item)")
        )
        self.item_search.setPlaceholderText(_("Buscar item"))
        self.resource_search.setPlaceholderText(_("Buscar recurso"))
        self.every_item.setText(_("Todos os itens da profissão"))
        self.every_item.setToolTip(_("Lista também os itens com receita que ainda não têm preço"))
        self.update_selected.setText(_("Atualizar selecionados"))
        self.update_selected.setToolTip(
            _(
                "Atualiza o preço de venda dos itens selecionados e os preços dos seus ingredientes; os recentes são mantidos"
            )
        )
        self.reread_items.setText(_("Reler preços selecionados"))
        self.reread_items.setToolTip(_("Lê de novo o preço de venda dos itens selecionados, mesmo os recentes"))
        self.every_resource.setText(_("Todos os recursos"))
        self.every_resource.setToolTip(_("Lista também os ingredientes das receitas que ainda não têm preço"))
        self.edit_resources.setText(_("Editar preços…"))
        self.edit_resources.setToolTip(_("Preço de compra dos recursos selecionados (ou clique duas vezes no recurso)"))
        self.reread_resources.setText(_("Reler preços selecionados"))
        self.reread_resources.setToolTip(_("Lê de novo o preço de compra dos recursos selecionados, mesmo os recentes"))
        self.update_prices.setText(_("Atualizar preços…"))
        self._explain_update()
        self.stop.setText(_("Parar"))
        self.reading.setText(_("Ler preços do jogo automaticamente"))
        self._explain_reading()
        self.progress.setFormat(_("%v de %m"))
        self.log.setPlaceholderText(_("O andamento das atualizações de preços aparece aqui."))
        self.tabs.setTabText(0, _("Itens"))
        self.tabs.setTabText(1, _("Recursos"))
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
            self.sort.setItemText(i, label + _(" (invertida)") if turned else label)
        if not self._by_column():
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
            return
        # Every sort ranks the best last (ranking.py); the window shows it first unless turned
        ascending = self.chosen_sort().descending != self.turned_around()
        header.setSortIndicator(
            self._column, Qt.SortOrder.AscendingOrder if ascending else Qt.SortOrder.DescendingOrder
        )

    def chosen_levels(self) -> tuple[int, int] | None:
        """The range chosen, or None when it is backwards: the terminal refuses it too, and both must agree."""
        first, last = self.first_level.value(), self.last_level.value()
        return (first, last) if first <= last else None

    # ---- data
    def load_data(self) -> None:
        """Read the chosen server's and profession's files, then show the ranking and the resources."""
        self._data = None
        self._ingredients = None  # the recipes may have changed too: read again when listed
        server, profession = self.server.currentData(), self.profession.currentData()
        if server is None or profession is None:
            self.statusBar().showMessage(_("Nenhum servidor ou profissão em config/config.yaml."))
        else:
            try:
                self._data = self._load(server, profession, GameItems.load(self._config.game_language))
            except DataFileError as error:
                # The file is never written: it may still be recovered
                self.log.appendPlainText(data_file_error_text(error, _("Os dados não foram carregados")))
                self.statusBar().showMessage(_("Erro em um arquivo de dados: {0}").format(error))
        self.show_prices()

    def start_up(self) -> bool:
        """At start, as in the terminal: convert the prices still saved by item name, once the player
        agrees, then download the recipes when old. False when the player said no: the window is
        not used, and the next start asks again."""
        conversion = conversion_needed()
        if conversion is None:
            self.update_recipes_if_old()
            return True
        if not self._start_dialogs.convert(conversion_text(conversion)):
            return False
        self._busy(_("Convertendo os preços…"), _("A janela fecha quando a conversão dos preços terminar."))
        self._start(partial(self._convert, conversion))
        return True

    def _busy(self, text: str, closing_note: str) -> None:
        """Lock the window, empty, while the prices are converted or the recipes downloaded, so
        nothing is ranked or saved with the files being replaced. ``closing_note`` says, if the
        window is closed meanwhile, that it closes once they are done."""
        self.updating_recipes = True
        self._closing_note = closing_note
        self._data = None
        self.show_prices()
        self._lock(True, stoppable=False)  # not stopped halfway: the files would mix new and old ones
        self.progress.setRange(0, 0)  # busy: there is no count to show
        self.log.appendPlainText(text)
        self.statusBar().showMessage(text)

    def _convert(self, conversion: Conversion) -> None:
        """The conversion, in the background; its outcome goes back to the window's thread."""
        outcome: Converted | Exception
        try:
            outcome = convert(self._config, conversion, self._download)
        except (BackupError, NeedsInternet, CopyError, DataFileError) as error:
            outcome = error
        except Exception as error:
            logger.exception("the conversion of the prices failed")
            outcome = error
        self._bridge.post(self._converted, outcome)

    def _converted(self, outcome: Converted | Exception) -> None:
        """Say how the conversion went. Converted: go on as at any start; not: say why and close, as
        the terminal ends, so the next start tries again."""
        self.updating_recipes = False
        self._lock(False)
        if not isinstance(outcome, Converted):
            text = not_converted_text(outcome)
            self.log.appendPlainText(text)
            self._start_dialogs.failed(text)
            self.close()
            return
        text = converted_text(outcome)
        self.log.appendPlainText(text)
        if self._close_when_done:
            self.close()
            return
        self.load_data()
        if self._data is not None:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])
        self.update_recipes_if_old()

    def update_recipes_if_old(self) -> None:
        """At start, as in the terminal: download the recipes again when the last download is older
        than the threshold, then read the files again. The window is locked and empty meanwhile,
        so nothing is ranked or saved with the recipes being replaced."""
        if not recipes_outdated(self._config):
            return
        self._busy(
            _("Atualizando as receitas pela API…"),
            _("A janela fecha quando a atualização das receitas terminar."),
        )
        self._start(self._download_recipes)

    def choose_game_language(self) -> None:
        """The same setting as the terminal's "Idioma do jogo": another language is saved for the
        next runs (state.yaml) and its names shown. Nothing is downloaded: every language's names
        came with the last download. Prices are kept, by item id."""
        language = self.game_language.currentData()
        if language == self._config.game_language:
            return
        chosen = GAME_LANGUAGES[language]
        changed = False
        try:
            changed = change_game_language(self._config, language)
        except DataFileError as error:
            text = data_file_error_text(error, _("A troca de idioma foi interrompida"))
        else:
            if changed:
                text = _(
                    "Idioma do jogo: {0}. Os nomes dos itens estão nesse idioma; os preços foram mantidos."
                ).format(chosen)
            else:
                text = _(
                    "Os nomes em {0} ainda não foram baixados: eles vêm com a próxima atualização das receitas, "
                    "ao iniciar com internet. O idioma continua {1}."
                ).format(chosen, GAME_LANGUAGES[self._config.game_language])
        # The language saved, or the last one when it could not be
        self.game_language.setCurrentIndex(self.game_language.findData(self._config.game_language))
        self.log.appendPlainText(text)
        if changed:
            self.load_data()
        if self._data is not None:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])

    def choose_interface_language(self) -> None:
        """The same setting as the terminal's "Idioma do programa": every text of the window in the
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
            self.statusBar().showMessage(_("A escolha não foi salva para as próximas vezes: {0}").format(error))
            return
        self.statusBar().showMessage(
            _("Idioma do programa: {language}.").format(language=INTERFACE_LANGUAGES[language])
        )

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
                self.statusBar().showMessage(_("A lista de servidores não foi salva: {0}").format(error))
                return
            break
        self.server.addItem(server_label(name), name)
        self.server.setCurrentIndex(self.server.count() - 1)  # its prices, if it had some, are shown
        self.statusBar().showMessage(_("Servidor {0} adicionado.").format(server_label(name)))

    def remove_chosen_server(self) -> None:
        """The terminal's "Remover servidor", for the server chosen: confirmed, taken off the list and
        saved; its prices are kept. Another server is then shown."""
        server = self.server.currentData()
        if server is None:
            return
        if len(self._config.servers) <= 1:
            self.statusBar().showMessage(_("O único servidor da lista não pode ser removido."))
            return
        question = _(
            "Remover {0} da lista? Os preços dele não são apagados: continuam em {1}, e voltam se ele for "
            "adicionado de novo."
        ).format(server_label(server), server_prices_dir(server))
        if not self.confirm_server_removal(question):
            return
        try:
            remove_server(self._config, server)
        except (ServerRefused, DataFileError) as error:
            self.statusBar().showMessage(_("A lista de servidores não foi salva: {0}").format(error))
            return
        self.server.removeItem(self.server.currentIndex())  # the next one is chosen and shown
        self.statusBar().showMessage(_("Servidor {0} removido da lista.").format(server_label(server)))

    # ---- the servers' questions, as dialogs (tests answer them)
    def ask_server_name(self, problem: str | None) -> str | None:
        """Ask a new server's name, saying first why the last one was refused; None when cancelled."""
        label = _("Nome do servidor:")
        if problem:
            label = problem + "\n\n" + label
        text, given = QInputDialog.getText(self, _("Adicionar servidor"), label)
        return text if given else None

    def confirm_server_removal(self, text: str) -> bool:
        """Ask the player to confirm taking a server off the list."""
        answer = QMessageBox.question(self, _("Remover servidor"), text)
        return answer == QMessageBox.StandardButton.Yes

    def _download_recipes(self) -> None:
        """The download, in the background; its outcome goes back to the window's thread."""
        outcome: Exception | None
        try:
            outcome = update_recipes(self._config, self._download)
        except DataFileError as error:
            outcome = error
        except Exception as error:
            logger.exception("the recipe update failed")
            outcome = error
        self._bridge.post(self._recipes_updated, outcome)

    def _recipes_updated(self, outcome: Exception | None) -> None:
        """Say how the download went, unlock the window and read the files again."""
        if outcome is None:
            text = _("Receitas atualizadas pela API.")
        elif isinstance(outcome, ApiError):
            text = _(
                "Aviso: não foi possível atualizar as receitas pela API: {0}.\n"
                "Os dados locais foram mantidos e serão usados. Uma nova tentativa será feita na próxima execução."
            ).format(outcome)
        elif isinstance(outcome, DataFileError):
            text = data_file_error_text(outcome, _("A atualização das receitas foi interrompida"))
        else:
            text = _(
                "Não foi possível atualizar as receitas: erro inesperado. "
                "Os dados locais foram mantidos e serão usados."
            )
        self.updating_recipes = False
        self._lock(False)
        self.log.appendPlainText(text)
        self.load_data()
        if self._data is not None:  # else the status bar keeps why the files could not be read
            self.statusBar().showMessage(text.splitlines()[0])
        if self._close_when_done:
            self.close()

    def show_prices(self) -> None:
        """Show the ranking and the resources again: prices were read, saved or typed."""
        self.show_ranking()
        self.show_resources()

    def show_resources(self) -> None:
        """Every resource of the server with its buy price, in the order chosen; with Todos os
        recursos, also every ingredient of the recipes that has no price yet."""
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
                self.log.appendPlainText(data_file_error_text(error, _("Os recursos sem preço não foram listados")))
                self.statusBar().showMessage(_("Erro em um arquivo de dados: {0}").format(error))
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
                _("Intervalo de níveis inválido: o primeiro nível deve ser menor ou igual ao último.")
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
            _("Classificados: {0} · Cálculo incompleto: {1} · Nível desconhecido: {2}").format(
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
            tip = _("Ligado: o programa abre o mercado no jogo e lê os preços na tela")
        else:
            tip = _("Desligado: nenhum clique ou tecla é enviado ao jogo; você digita os preços")
        self.reading.setToolTip(tip)

    def switch_reading(self, on: bool) -> None:
        """The same setting as the terminal's "Leitura automática de preços", saved for the next runs (state.yaml)."""
        self._explain_reading()
        self._config.automation = on
        try:
            save_state(self._config)
        except DataFileError as error:
            self.statusBar().showMessage(_("A escolha não foi salva para as próximas vezes: {0}").format(error))
            return
        if on:
            self.statusBar().showMessage(_("Leitura automática de preços ligada: os preços são lidos do jogo."))
        else:
            self.statusBar().showMessage(
                _(
                    "Leitura automática de preços desligada: os preços serão digitados. Nenhum clique ou tecla é enviado."
                )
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
        """True when the Recursos tab is the one shown."""
        return self.tabs.currentIndex() == 1

    def _explain_update(self) -> None:
        """The tooltip of Atualizar preços says what it updates in the tab shown."""
        if self._on_resources_tab():
            tip = _("Atualiza os preços de compra dos recursos listados; os recentes são mantidos")
        else:
            tip = _("Atualiza os preços dos itens da profissão e dos níveis escolhidos, e dos seus ingredientes")
        self.update_prices.setToolTip(tip)

    def start_tab_update(self) -> None:
        """Atualizar preços: the items of the levels shown in the Itens tab, the resources listed in
        the Recursos tab."""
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
            self.statusBar().showMessage(_("Não há recursos listados."))
            return
        question = _("Atualizar os preços de compra de {0} recurso(s) listado(s)?").format(len(items))
        question += "\n\n" + _("Os preços recentes são mantidos.") + " " + self._how_prices_come()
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
        profession = self.profession.currentText()
        items, unknown = data.recipes_in_levels(*levels)
        if not items:
            self.statusBar().showMessage(_("Não há itens de {0} de nível {1}-{2}.").format(profession, *levels))
            return
        question = _("Atualizar os preços de {0} itens de {1} de nível {2}-{3} e dos seus ingredientes?").format(
            len(items), profession, *levels
        )
        question += "\n\n" + _("Os preços recentes são mantidos.") + " " + self._how_prices_come()
        if unknown:
            question += "\n\n" + _("{0} receita(s) de {1} sem nível conhecido não entram no intervalo.").format(
                unknown, profession
            )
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
        question = _("Atualizar os preços de {0} item(ns) selecionado(s) e dos seus ingredientes?").format(len(items))
        question += "\n\n" + _("Os preços recentes são mantidos.") + " " + self._how_prices_come()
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
        question = _("Reler o preço de venda de {0} item(ns) selecionado(s), mesmo os recentes?").format(len(items))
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
        question = _("Reler o preço de compra de {0} recurso(s) selecionado(s), mesmo os recentes?").format(len(items))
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
            self.log.appendPlainText(data_file_error_text(error, _("A atualização não começou")))
            self.statusBar().showMessage(_("Erro em um arquivo de dados: {0}").format(error))
            return False
        return True

    def _how_prices_come(self) -> str:
        """What the update confirmation says about how the prices are obtained (read or typed)."""
        text = _("O programa diz qual mercado abrir no jogo.")
        if self._config.automation:
            return (
                text
                + " "
                + _(
                    "Os preços são lidos do jogo quando você clica na janela do Dofus. Para parar: tecla F8, "
                    "mouse no canto superior esquerdo da tela, clicar em outra janela ou o botão Parar."
                )
            )
        return text + " " + _("A leitura automática está desligada: você digita os preços.")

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
        """Ask the running update to stop at its next step (Parar)."""
        if self.running is not None:
            self.running.stop()
            self.stop.setEnabled(False)
            self.statusBar().showMessage(_("Parando a atualização…"))

    def _lock(self, locked: bool, *, stoppable: bool = True) -> None:
        """Lock the window while an update runs, or unlock it; only Parar works meanwhile, when
        the update can be stopped."""
        for widget in self._locked:
            widget.setEnabled(not locked)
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
        conversion of the prices or the recipe download, it closes when they end, so their files are
        not left half replaced."""
        if self.updating_recipes:
            self._close_when_done = True
            self.statusBar().showMessage(self._closing_note)
            event.ignore()
            return
        if self.running is None:
            event.accept()
            return
        self._close_when_done = True
        self.stop_update()
        event.ignore()

    # ---- the start's question and message, as dialogs (tests answer them through ``start_dialogs``)
    def confirm_conversion(self, text: str) -> bool:
        """Ask the player to convert the prices before the window can be used."""
        answer = QMessageBox.question(self, "Dofus Profits", text + "\n\n" + _("Converter os preços agora?"))
        return answer == QMessageBox.StandardButton.Yes

    def conversion_failed(self, text: str) -> None:
        """Say why the prices were not converted: the window closes after it."""
        QMessageBox.critical(self, "Dofus Profits", text)

    # ---- the update's questions, as dialogs (tests answer them through ``prompts``)
    def confirm_update(self, text: str) -> bool:
        """Ask the user to confirm an update before it starts."""
        answer = QMessageBox.question(self, _("Atualizar preços"), text)
        return answer == QMessageBox.StandardButton.Yes

    def ask_market_open(self, category: str) -> bool:
        """Ask the user to open a market in the game; False when they stop instead."""
        QApplication.alert(self)
        box = QMessageBox(self)
        box.setWindowTitle(_("Atualizar preços"))
        text = _("Abra o mercado de {0} no jogo e clique em Pronto.").format(market_label(category))
        if self.running is not None and self.running.automated:
            text += " " + _("Depois clique na janela do Dofus: a leitura começa.")
        box.setText(text)
        ready = box.addButton(_("Pronto"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(_("Parar"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is ready

    def offer_typing(self, category: str) -> bool:
        """Ask whether to type the prices that could not be read."""
        QApplication.alert(self)
        answer = QMessageBox.question(
            self,
            _("Atualizar preços"),
            _("Os preços de alguns {0} não foram lidos. Deseja digitá-los?").format(market_label(category)),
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
            _("Atualizar preços"),
            _(
                "Neste sistema não é possível verificar qual janela está em foco (por exemplo, em Wayland).\n"
                "A automação enviará cliques e teclas para a janela que estiver em foco. Para interromper: "
                "tecla F8 ou mouse no canto superior esquerdo da tela.\n\nDeseja continuar mesmo assim?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes


def main() -> int:  # pragma: no cover - opens a window; RankingWindow itself is tested
    """Open the window. Returns the exit code; data left in app/ or a bad config file stops it with a message."""
    app = QApplication(sys.argv)
    language = saved_interface_language()  # first, so that even a problem with the files is told in it
    set_language(language)
    translate_qt(language)
    try:
        check_data_moved()  # before anything is read: data left in app/ would not be seen
        rename_to_english()  # files older versions named in Portuguese, before anything reads them
        config = load_config()
    except DataLayoutError as error:
        QMessageBox.critical(None, "Dofus Profits", str(error))
        return 1
    except DataFileError as error:
        QMessageBox.critical(None, "Dofus Profits", data_file_error_text(error, _("A janela não foi aberta")))
        return 1
    window = RankingWindow(config)
    window.show()
    if not window.start_up():  # the player would not convert the prices: nothing was changed
        return 0
    try:
        return app.exec()
    finally:
        wait_for_pending_notifications(NOTIFY_EXIT_TIMEOUT_SECONDS)
