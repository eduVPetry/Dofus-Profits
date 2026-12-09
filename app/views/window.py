"""The desktop window: the item ranking, the resource prices and the price updates.

Server, profession, sort and level range are chosen at the top; the table updates as soon as
one changes, best item first. Items the chosen sort cannot rank (they lack a value it needs)
and items of unknown level are listed in their own groups, as in the terminal. The results come
from ``Profession.ranking``, the same function the terminal's ranking uses, so both always agree.

Prices can be typed here (``PriceDialog``): an item's sell price and its ingredients' prices,
each saved as soon as it is confirmed, as in the terminal.

Atualizar preços runs the terminal's price update for the profession and level range shown
(``app/controllers/window_update.py``), and Reler preços rereads the prices of the items or
resources selected: the items, then their ingredients, market by market, read from the game in
a background thread or typed, as the switch Ler preços do jogo automaticamente says (the same
setting as the terminal's). Prices to type come as one form per list (``PriceListDialog``).
While an update runs, the rest of the window is locked, so only the update writes the price files.

Texts go through Qt's ``tr`` so they can be translated later.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from pyperclip import PyperclipException
from PySide6.QtCore import QCoreApplication, QItemSelectionModel, Qt
from PySide6.QtGui import QBrush, QCloseEvent, QColor, QFocusEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..controllers.refresh import PriceRequest
from ..controllers.updates import UpdateIO, blacklists, update_items, update_profits, update_resources
from ..controllers.window_update import Bridge, PriceUpdate, Prompts, Reader, View, desktop_backend, game_readers
from ..models.config import Config, load_config, save_state
from ..models.io_utils import DataFileError
from ..models.names import normalize_name
from ..models.path_utils import DataNotMovedError, check_data_moved
from ..models.price_book import AnyPriceBook
from ..models.profession import Profession, Ranking, Row
from ..models.ranking import SORTS, XP_LEVEL_WINDOW, Sort, sort_by_number
from ..services import automation, clipboard
from ..services.mailer import wait_for_pending_emails
from .render import format_kamas, format_price, missing_inputs
from .ui import parse_price
from .update_log import UpdateLog

MIN_LEVEL, MAX_LEVEL = 1, 200

# Darker than the terminal's (app/views/render.py), which are made for a dark background
PROFIT_COLOR, LOSS_COLOR, INCOMPLETE_COLOR = "#1a7f37", "#cf222e", "#b35900"

# Columns of the table
NAME, LEVEL, SELL, COST, PROFIT, ROI, MISSING = range(7)
NUMBER_COLUMNS = (LEVEL, SELL, COST, PROFIT, ROI)
RESOURCE_NAME, RESOURCE_PRICE = range(2)  # the resources tab's columns
# These sorts are chosen by clicking the column's header, the others in the box.
# The first click shows the best on top; a second click on the same header turns it around.
# Item and Preço de venda sort in the window only (COLUMN_ONLY_SORTS); Faltando does not sort.
SORT_COLUMNS = {NAME: 8, LEVEL: 2, SELL: 9, COST: 4, PROFIT: 1, ROI: 3}  # column -> the sort's number

Loader = Callable[[str, str], Profession]  # (server, profession) -> its data
Starter = Callable[[Callable[[], None]], None]  # runs an update's work (in a background thread)

# Time background e-mails get to finish when the window closes, as in the terminal
EMAIL_EXIT_TIMEOUT_SECONDS = 15


def in_background(work: Callable[[], None]) -> None:
    """Run a price update in a background thread, so the window keeps answering."""
    threading.Thread(target=work, name="price-update", daemon=True).start()


def tr(text: str) -> str:
    """Translate a text outside a widget."""
    return QCoreApplication.translate("RankingWindow", text)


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
        readers: Callable[[], Mapping[str, Reader]] = game_readers,
    ) -> None:
        super().__init__()
        self._config = config
        self._load = load
        self._data: Profession | None = None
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
        self._bridge = Bridge()
        self.running: PriceUpdate | None = None  # the update running, if any
        self._kept: tuple[set[str], str | None] = (set(), None)  # the selection, while the table is refilled
        self._close_when_done = False
        self.setWindowTitle("Dofus Profits")

        self.server = QComboBox()
        for server in config.servers:
            self.server.addItem(server.capitalize(), server)
        self.profession = QComboBox()
        for profession in config.professions:
            self.profession.addItem(profession.capitalize(), profession)
        self.sort = QComboBox()
        for sort in SORTS:
            if sort.number not in SORT_COLUMNS.values():
                self.sort.addItem(tr(sort.label), sort.number)
        self.sort.setCurrentIndex(-1)  # empty while the table is sorted by a column's header
        self.sort.setToolTip(self.tr("Outras ordenações; para ordenar por uma coluna, clique no título dela"))
        self._column = PROFIT  # the header clicked last; the window opens sorted by profit, best on top
        self._turned = False  # chosen twice (a header or the box): the ranked items worst on top
        self._last_chosen = -1  # the box's entry chosen last, to know when it is chosen again
        self._box_labels = [self.sort.itemText(i) for i in range(self.sort.count())]
        self.sort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.first_level = self._level_box(MIN_LEVEL)
        self.last_level = self._level_box(MAX_LEVEL)
        self.user_level = self._level_box(MAX_LEVEL)
        self.levels_label = QLabel(self.tr("Níveis"))
        self.to_label = QLabel(self.tr("a"))
        self.user_level_label = QLabel(self.tr("Seu nível na profissão"))
        self.reload = QPushButton(self.tr("Recarregar"))
        self.reload.setToolTip(self.tr("Lê os arquivos de novo, depois de atualizar preços pelo terminal"))
        self.edit_prices = QPushButton(self.tr("Editar preços…"))
        self.edit_prices.setToolTip(
            self.tr("Preço de venda do item e preços dos ingredientes (ou clique duas vezes no item)")
        )
        self.edit_prices.setEnabled(False)
        # A search in each tab; case, accents and punctuation do not count
        self.item_search = self._search_box(self.tr("Buscar item"))
        self.resource_search = self._search_box(self.tr("Buscar recurso"))
        # Reread the prices of what is selected, even when recent.
        # Items are chosen by name by listing every item of the profession, then searching and
        # selecting them; a recipe is never typed in the window
        self.every_item = QCheckBox(self.tr("Todos os itens da profissão"))
        self.every_item.setToolTip(self.tr("Lista também os itens com receita que ainda não têm preço"))
        self.update_selected = QPushButton(self.tr("Atualizar selecionados"))
        self.update_selected.setToolTip(
            self.tr(
                "Atualiza o preço de venda dos itens selecionados e os preços dos seus ingredientes; os recentes são mantidos"
            )
        )
        self.reread_items = QPushButton(self.tr("Reler preços selecionados"))
        self.reread_items.setToolTip(self.tr("Lê de novo o preço de venda dos itens selecionados, mesmo os recentes"))
        self.reread_resources = QPushButton(self.tr("Reler preços selecionados"))
        self.reread_resources.setToolTip(
            self.tr("Lê de novo o preço de compra dos recursos selecionados, mesmo os recentes")
        )
        self.update_prices = QPushButton(self.tr("Atualizar preços…"))
        self.update_prices.setToolTip(
            self.tr("Atualiza os preços dos itens da profissão e dos níveis escolhidos, e dos seus ingredientes")
        )
        self.stop = QPushButton(self.tr("Parar"))
        self.stop.setEnabled(False)
        self.reading = QCheckBox(self.tr("Ler preços do jogo automaticamente"))
        self.reading.setChecked(config.automation)
        self._explain_reading()
        self.progress = QProgressBar()
        self.progress.setFormat(self.tr("%v de %m"))
        self.progress.hide()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        self.log.setPlaceholderText(self.tr("O andamento das atualizações de preços aparece aqui."))

        self.table = QTreeWidget()
        self.table.setHeaderLabels(
            [
                self.tr("Item"),
                self.tr("Nível"),
                self.tr("Preço de venda"),
                self.tr("Custo de craft"),
                self.tr("Lucro"),
                self.tr("ROI"),
                self.tr("Faltando"),
            ]
        )
        self.table.setRootIsDecorated(False)
        self.table.header().setSectionsClickable(True)
        self.table.header().setSortIndicatorShown(True)
        self.table.setUniformRowHeights(True)
        self.table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)  # Ctrl or Shift: several

        # The resources' buy prices, in their own tab, as the terminal's "Ver preços de recursos".
        # Sorted by the headers, as the items: by name from A, or by price from the cheapest
        # (the terminal's two orders); the same header again turns it around
        self._resource_column = RESOURCE_NAME
        self._resources_turned = False
        self.resources = QTreeWidget()
        self.resources.setHeaderLabels([self.tr("Recurso"), self.tr("Preço de compra")])
        self.resources.setRootIsDecorated(False)
        self.resources.setUniformRowHeights(True)
        self.resources.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        header = self.resources.header()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setStretchLastSection(False)  # the price next to its name, not at the far edge

        top = QHBoxLayout()
        top.addWidget(QLabel(self.tr("Servidor")))
        top.addWidget(self.server)
        top.addStretch()
        top.addWidget(self.reload)

        filters = QHBoxLayout()
        for label, widget in (
            (self.tr("Profissão"), self.profession),
            (self.tr("Ordenar por"), self.sort),
        ):
            filters.addWidget(QLabel(label))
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
        resource_filters.addStretch()
        resource_filters.addWidget(self.reread_resources)
        resources_tab = QWidget()
        resources_layout = QVBoxLayout(resources_tab)
        resources_layout.addLayout(resource_filters)
        resources_layout.addWidget(self.resources)

        self.tabs = QTabWidget()
        self.tabs.addTab(items_tab, self.tr("Itens"))
        self.tabs.addTab(resources_tab, self.tr("Recursos"))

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

        self.server.currentIndexChanged.connect(self.load_data)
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
        self.table.itemDoubleClicked.connect(lambda *_: self.open_price_dialog())
        self.sort.currentIndexChanged.connect(self._box_changed)
        self.sort.activated.connect(self._box_chosen)
        self.table.header().sectionClicked.connect(self.sort_by_column)
        self.resources.header().sectionClicked.connect(self.sort_resources_by_column)
        for box in (self.first_level, self.last_level, self.user_level):
            box.valueChanged.connect(self.show_ranking)
        self.update_prices.clicked.connect(self.start_update)
        self.stop.clicked.connect(self.stop_update)
        self.reading.toggled.connect(self.switch_reading)
        # Locked while an update runs: they read or write the prices it is writing
        self._locked: tuple[QWidget, ...] = (
            self.server,
            self.profession,
            self.sort,
            self.first_level,
            self.last_level,
            self.user_level,
            self.reload,
            self.update_prices,
            self.reading,
            self.every_item,
        )
        self.load_data()
        self._enable_for_selection()

    def _search_box(self, placeholder: str) -> QLineEdit:
        """A search field of the same width in both tabs."""
        box = QLineEdit()
        box.setPlaceholderText(placeholder)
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
            self.sort.setItemText(i, label + self.tr(" (invertida)") if turned else label)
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
        server, profession = self.server.currentData(), self.profession.currentData()
        if server is None or profession is None:
            self.statusBar().showMessage(self.tr("Nenhum servidor ou profissão em config/config.yaml."))
        else:
            try:
                self._data = self._load(server, profession)
            except DataFileError as error:
                # The file is never written: the terminal explains how to fix it
                self.statusBar().showMessage(self.tr("Erro em um arquivo de dados: {0}").format(error))
        self.show_prices()

    def show_prices(self) -> None:
        """Show the ranking and the resources again: prices were read, saved or typed."""
        self.show_ranking()
        self.show_resources()

    def show_resources(self) -> None:
        """Every resource of the server with its buy price, in the order chosen."""
        kept = set(self.selected_resources())
        self.resources.clear()
        if self._data is None:
            return
        book = self._data.resources
        by_price = self._resource_column == RESOURCE_PRICE
        self.resources.header().setSortIndicator(  # ascending: from A, or the cheapest first
            self._resource_column,
            Qt.SortOrder.DescendingOrder if self._resources_turned else Qt.SortOrder.AscendingOrder,
        )
        for name in book.listing(by_price=by_price, reverse=self._resources_turned):
            row = QTreeWidgetItem(self.resources, [name, format_price(book.price(name))])
            row.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.setSelected(name in kept)  # shown again after prices change: the selection stays
        for column in range(self.resources.columnCount()):
            self.resources.resizeColumnToContents(column)
        self._search_resources()

    def sort_resources_by_column(self, column: int) -> None:
        """A header clicked: its order, from A or the cheapest; the same header again: the other way
        round (unknown prices stay last)."""
        self._resources_turned = column == self._resource_column and not self._resources_turned
        self._resource_column = column
        self.show_resources()

    def resources_turned_around(self) -> bool:
        """True when the resources are listed the other way round (a header clicked again)."""
        return self._resources_turned

    def show_ranking(self) -> None:
        """Rank the profession's items with the choices made at the top, and show them."""
        sort = self.chosen_sort()
        self._show_sort_arrow()
        for widget in (self.levels_label, self.first_level, self.to_label, self.last_level):
            widget.setVisible(not sort.uses_xp)
        for widget in (self.user_level_label, self.user_level):
            widget.setVisible(sort.uses_xp)

        self._kept = set(self.selected_items()), self.selected_item()  # selected again in _row
        self.table.clear()
        levels = self.chosen_levels()
        backwards = levels is None and not sort.uses_xp
        for box in (self.first_level, self.last_level):
            box.setStyleSheet(f"color: {LOSS_COLOR}" if backwards else "")
        if self._data is None:
            return
        if backwards:
            self.statusBar().showMessage(
                self.tr("Intervalo de níveis inválido: o primeiro nível deve ser menor ou igual ao último.")
            )
            return
        every = self.every_item.isChecked()
        if sort.uses_xp:
            ranking = self._data.ranking(sort, user_level=self.user_level.value(), every_recipe=every)
        else:
            ranking = self._data.ranking(sort, levels=levels, every_recipe=every)
        self._fill(ranking)
        self._search_items()
        self.statusBar().showMessage(
            self.tr("Classificados: {0} · Cálculo incompleto: {1} · Nível desconhecido: {2}").format(
                len(ranking.ranked), len(ranking.incomplete), len(ranking.unknown_level)
            )
        )

    # ---- table
    def _fill(self, ranking: Ranking) -> None:
        """Show the ranked items, then the incomplete ones, then those of unknown level, each in its group."""
        # The terminal puts the best item last, next to the prompt; a window shows it first, unless
        # its header was clicked twice
        ranked = ranking.ranked if self.turned_around() else list(reversed(ranking.ranked))
        self._group(self.tr("Classificação"), ranked)
        self._group(self.tr("Cálculo incompleto (fora da classificação)"), ranking.incomplete)
        self._group(self.tr("Nível desconhecido (fora da classificação e do filtro de nível)"), ranking.unknown_level)
        self.table.expandAll()
        for column in range(self.table.columnCount()):
            self.table.resizeColumnToContents(column)

    def _group(self, title: str, rows: Sequence[Row]) -> None:
        """A group of rows under a title with its count; nothing when the group is empty."""
        if not rows:
            return
        header = QTreeWidgetItem(self.table, [f"{title} ({len(rows)})"])
        header.setData(NAME, Qt.ItemDataRole.UserRole + 1, title)  # the count changes with the search
        header.setFirstColumnSpanned(True)
        font = header.font(NAME)
        font.setBold(True)
        header.setFont(NAME, font)
        for row in rows:
            self._row(header, row)

    def _row(self, parent: QTreeWidgetItem, row: Row) -> None:
        """One item's row: level, prices, profit, ROI and what is missing."""
        name, level, valuation = row
        profit, roi = valuation.profit, valuation.roi
        cells = [""] * self.table.columnCount()
        cells[NAME] = name
        cells[LEVEL] = self.tr("desconhecido") if level is None else str(level)
        cells[SELL] = format_price(valuation.sell_price)
        cells[COST] = format_price(valuation.craft_cost)
        cells[PROFIT] = self.tr("incompleto") if profit is None else format_kamas(profit)
        cells[ROI] = "" if roi is None else f"{roi:.2f}%"
        cells[MISSING] = ", ".join(missing_inputs(valuation))
        item = QTreeWidgetItem(parent, cells)
        item.setData(NAME, Qt.ItemDataRole.UserRole, name)  # group headers have none
        selected, current = self._kept
        if name == current:  # the item Editar preços acts on, without changing the selection
            self.table.setCurrentItem(item, NAME, QItemSelectionModel.SelectionFlag.NoUpdate)
        item.setSelected(name in selected)  # ranked again after prices change: the selection stays
        for column in NUMBER_COLUMNS:
            item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if profit is None:
            color = INCOMPLETE_COLOR
        else:
            color = PROFIT_COLOR if profit > 0 else LOSS_COLOR
        item.setForeground(PROFIT, QBrush(QColor(color)))

    # ---- typing prices
    # ---- searching
    def _search_items(self) -> None:
        """Hide the items whose name does not have the text searched; a group without one is hidden,
        and its count says how many are shown. Only what is shown changes, never what is updated."""
        wanted = normalize_name(self.item_search.text())
        for i in range(self.table.topLevelItemCount()):
            header = self.table.topLevelItem(i)
            assert header is not None
            rows = [header.child(j) for j in range(header.childCount())]
            shown = 0
            for row in rows:
                assert row is not None
                row.setHidden(wanted not in normalize_name(row.text(NAME)))
                shown += not row.isHidden()
            header.setHidden(shown == 0)
            title, total = header.data(NAME, Qt.ItemDataRole.UserRole + 1), len(rows)
            header.setText(NAME, f"{title} ({total})" if shown == total else f"{title} ({shown} de {total})")
        self._enable_for_selection()  # a selected row may have been hidden

    def _search_resources(self) -> None:
        """Show only the resources whose name contains the search."""
        wanted = normalize_name(self.resource_search.text())
        for i in range(self.resources.topLevelItemCount()):
            row = self.resources.topLevelItem(i)
            assert row is not None
            row.setHidden(wanted not in normalize_name(row.text(0)))
        self._enable_for_selection()

    def selected_item(self) -> str | None:
        """The item of the selected row, or None (nothing selected, or a group header)."""
        row = self.table.currentItem()
        chosen = row is not None and row.isSelected() and not row.isHidden()
        name = row.data(NAME, Qt.ItemDataRole.UserRole) if row is not None and chosen else None
        return name if isinstance(name, str) else None

    def selected_items(self) -> list[str]:
        """The items of the selected rows that are shown (group headers are not items). A row the search
        hides is left out: nothing hidden is updated."""
        names = [row.data(NAME, Qt.ItemDataRole.UserRole) for row in self.table.selectedItems() if not row.isHidden()]
        return [name for name in names if isinstance(name, str)]

    def selected_resources(self) -> list[str]:
        """The names of the resources selected and shown."""
        return [row.text(0) for row in self.resources.selectedItems() if not row.isHidden()]

    def _enable_for_selection(self) -> None:
        """Enable the buttons that act on a selection, only when there is one and no update runs."""
        idle = self.running is None
        self.edit_prices.setEnabled(idle and self.selected_item() is not None)
        self.reread_items.setEnabled(idle and bool(self.selected_items()))
        self.update_selected.setEnabled(idle and bool(self.selected_items()))
        self.reread_resources.setEnabled(idle and bool(self.selected_resources()))

    def open_price_dialog(self) -> None:
        """Type the selected item's prices; the ranking is shown again when any was saved."""
        name = self.selected_item()
        if self._data is None or name is None or self.running is not None:
            return
        dialog = PriceDialog(self._data, name, self)
        dialog.exec()
        if dialog.saved:
            self.show_prices()  # prices were saved: rank again

    # ---- reading prices from the game (the player's choice)
    def _explain_reading(self) -> None:
        """The tooltip says what the switch does as it is now: a single tooltip read as if the
        switch were off even when it was on."""
        if self.reading.isChecked():
            tip = self.tr("Ligado: o programa abre o mercado no jogo e lê os preços na tela")
        else:
            tip = self.tr("Desligado: nenhum clique ou tecla é enviado ao jogo; você digita os preços")
        self.reading.setToolTip(tip)

    def switch_reading(self, on: bool) -> None:
        """The same setting as the terminal's "Leitura automática de preços", saved for the next runs (state.yaml)."""
        self._explain_reading()
        self._config.automation = on
        try:
            save_state(self._config)
        except DataFileError as error:
            self.statusBar().showMessage(self.tr("A escolha não foi salva para as próximas vezes: {0}").format(error))
            return
        if on:
            self.statusBar().showMessage(self.tr("Leitura automática de preços ligada: os preços são lidos do jogo."))
        else:
            self.statusBar().showMessage(
                self.tr(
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

    def start_update(self) -> None:
        """Confirm with the item count, as the terminal does for a level range, then update in the background."""
        levels = self.update_levels()
        if self._data is None or levels is None or self.running is not None:
            return
        data = self._data
        profession = self.profession.currentText()
        names, unknown = data.recipes_in_levels(*levels)
        if not names:
            self.statusBar().showMessage(self.tr("Não há itens de {0} de nível {1}-{2}.").format(profession, *levels))
            return
        question = self.tr("Atualizar os preços de {0} itens de {1} de nível {2}-{3} e dos seus ingredientes?").format(
            len(names), profession, *levels
        )
        question += "\n\n" + self.tr("Os preços recentes são mantidos.") + " " + self._how_prices_come()
        if unknown:
            question += "\n\n" + self.tr("{0} receita(s) de {1} sem nível conhecido não entram no intervalo.").format(
                unknown, profession
            )
        if not self._prompts.confirm_update(question) or not self._keep_listed(names):
            return
        config = self._config
        self._run(
            lambda io: update_profits(
                data, names, thresholds=config.thresholds, blacklists=blacklists(config), io=io, levels=levels
            )
        )

    def start_selected_update(self) -> None:
        """The price update on the items selected (as the terminal's choice by name): their sell prices, then
        their ingredients' buy prices; recent prices are kept."""
        names = self.selected_items()
        if self._data is None or not names or self.running is not None:
            return
        question = self.tr("Atualizar os preços de {0} item(ns) selecionado(s) e dos seus ingredientes?").format(
            len(names)
        )
        question += "\n\n" + self.tr("Os preços recentes são mantidos.") + " " + self._how_prices_come()
        if not self._prompts.confirm_update(question) or not self._keep_listed(names):
            return
        data, config = self._data, self._config
        self._run(
            lambda io: update_profits(data, names, thresholds=config.thresholds, blacklists=blacklists(config), io=io)
        )

    def start_items_reread(self) -> None:
        """Reread the items selected: their sell prices, read again even when recent."""
        names = self.selected_items()
        if self._data is None or not names or self.running is not None:
            return
        question = self.tr("Reler o preço de venda de {0} item(ns) selecionado(s), mesmo os recentes?").format(
            len(names)
        )
        if not self._prompts.confirm_update(question + "\n\n" + self._how_prices_come()):
            return
        if not self._keep_listed(names):
            return
        data, config = self._data, self._config
        self._run(lambda io: update_items(data, names, blacklists=blacklists(config), io=io))

    def start_resources_reread(self) -> None:
        """Reread the resources selected: their buy prices, read again even when recent."""
        names = self.selected_resources()
        if self._data is None or not names or self.running is not None:
            return
        question = self.tr("Reler o preço de compra de {0} recurso(s) selecionado(s), mesmo os recentes?").format(
            len(names)
        )
        if not self._prompts.confirm_update(question + "\n\n" + self._how_prices_come()):
            return
        book, blacklist = self._data.resources, self._config.resources_blacklist
        self._run(lambda io: update_resources(book, names, blacklist=blacklist, io=io))

    def _keep_listed(self, names: list[str]) -> bool:
        """Every item updated stays listed, even while its price is unknown, as in the terminal.
        False when a file could not be written: the update does not start."""
        assert self._data is not None
        try:
            for name in names:
                self._data.items.ensure_record(name)
        except DataFileError as error:
            self.statusBar().showMessage(self.tr("Erro em um arquivo de dados: {0}").format(error))
            return False
        return True

    def _how_prices_come(self) -> str:
        """What the update confirmation says about how the prices are obtained (read or typed)."""
        text = self.tr("O programa diz qual mercado abrir no jogo.")
        if self._config.automation:
            return (
                text
                + " "
                + self.tr(
                    "Os preços são lidos do jogo quando você clica na janela do Dofus. Para parar: tecla F8, "
                    "mouse no canto superior esquerdo da tela, clicar em outra janela ou o botão Parar."
                )
            )
        return text + " " + self.tr("A leitura automática está desligada: você digita os preços.")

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
            readers=self._readers(),
        )
        self._lock(True)
        self._start(self.running.run)

    def stop_update(self) -> None:
        """Ask the running update to stop at its next step (Parar)."""
        if self.running is not None:
            self.running.stop()
            self.stop.setEnabled(False)
            self.statusBar().showMessage(self.tr("Parando a atualização…"))

    def _lock(self, locked: bool) -> None:
        """Lock the window while an update runs, or unlock it; only Parar works meanwhile."""
        for widget in self._locked:
            widget.setEnabled(not locked)
        self._enable_for_selection()  # what needs a selection, only when idle
        self.stop.setEnabled(locked)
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
        restored, the focus tracker released); the window closes when it has stopped."""
        if self.running is None:
            event.accept()
            return
        self._close_when_done = True
        self.stop_update()
        event.ignore()

    # ---- the update's questions, as dialogs (tests answer them through ``prompts``)
    def confirm_update(self, text: str) -> bool:
        """Ask the user to confirm an update before it starts."""
        answer = QMessageBox.question(self, self.tr("Atualizar preços"), text)
        return answer == QMessageBox.StandardButton.Yes

    def ask_market_open(self, category: str) -> bool:
        """Ask the user to open a market in the game; False when they stop instead."""
        QApplication.alert(self)
        box = QMessageBox(self)
        box.setWindowTitle(self.tr("Atualizar preços"))
        text = self.tr("Abra o mercado de {0} no jogo e clique em Pronto.").format(category)
        if self.running is not None and self.running.automated:
            text += " " + self.tr("Depois clique na janela do Dofus: a leitura começa.")
        box.setText(text)
        ready = box.addButton(self.tr("Pronto"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self.tr("Parar"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is ready

    def offer_typing(self, category: str) -> bool:
        """Ask whether to type the prices that could not be read."""
        QApplication.alert(self)
        answer = QMessageBox.question(
            self,
            self.tr("Atualizar preços"),
            self.tr("Os preços de alguns {0} não foram lidos. Deseja digitá-los?").format(category),
        )
        return answer == QMessageBox.StandardButton.Yes

    def ask_price_list(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Ask for a list of prices in one form; None for each one left empty."""
        QApplication.alert(self)
        dialog = PriceListDialog(label, category, requests, self)
        dialog.exec()
        return dialog.answers

    def confirm_unverifiable_focus(self) -> bool:
        """Warn that the focused window cannot be checked here, and ask whether to go on."""
        answer = QMessageBox.warning(
            self,
            self.tr("Atualizar preços"),
            self.tr(
                "Neste sistema não é possível verificar qual janela está em foco (por exemplo, em Wayland).\n"
                "A automação enviará cliques e teclas para a janela que estiver em foco. Para interromper: "
                "tecla F8 ou mouse no canto superior esquerdo da tela.\n\nDeseja continuar mesmo assim?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ---- what the tables show, for tests
    def shown_resources(self) -> list[tuple[str, str]]:
        """The resources tab, top to bottom: (name, price as shown)."""
        rows = []
        for i in range(self.resources.topLevelItemCount()):
            row = self.resources.topLevelItem(i)
            assert row is not None
            rows.append((row.text(0), row.text(1)))
        return rows

    def shown(self) -> dict[str, list[str]]:
        """Each group's title (without its count) -> the item names in it, top to bottom."""
        groups: dict[str, list[str]] = {}
        for i in range(self.table.topLevelItemCount()):
            header = self.table.topLevelItem(i)
            assert header is not None
            names: list[str] = []
            for j in range(header.childCount()):
                child = header.child(j)
                assert child is not None
                names.append(child.text(NAME))
            groups[header.text(NAME).rsplit(" (", 1)[0]] = names
        return groups


class _PriceEdit(QLineEdit):
    """A price field that says when it gets the focus."""

    def __init__(self, on_focus: Callable[[], None]) -> None:
        super().__init__()
        self._on_focus = on_focus

    def focusInEvent(self, event: QFocusEvent) -> None:
        """Tell the dialog this field now has the focus."""
        super().focusInEvent(event)
        self._on_focus()


@dataclass
class PriceField:
    """One price in the dialog: where it is saved, its name, its field and what became of it."""

    book: AnyPriceBook
    name: str
    edit: QLineEdit
    status: QLabel
    handled: str = ""  # the text last saved, refused or left empty: confirming it again does nothing
    ok: bool = True  # False: that text was refused or could not be saved


class PriceDialog(QDialog):
    """Type an item's sell price and its ingredients' prices, as in the terminal.

    Each price is saved as soon as it is confirmed, with Enter or by leaving its field, so nothing
    is lost if the window closes; Enter then goes to the next price, as the terminal asks for the
    next one. An empty field keeps the price (a price is never erased). An invalid price is refused with a message and the
    field keeps the focus; the other prices are not affected. Closing saves what was typed and not
    yet confirmed: nothing typed is thrown away. If that refuses a price, the dialog stays open
    once so the message is seen. As in the terminal's manual entry, the name of the price whose
    turn it is goes to the clipboard, for the market search."""

    def __init__(self, data: Profession, item: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Preços de {0}").format(item))
        self.fields: list[PriceField] = []
        self.saved: list[str] = []  # names whose price was saved, in order
        self._copied: PriceField | None = None
        self._error_of: PriceField | None = None
        form = QFormLayout()
        form.addRow(QLabel(self.tr("Enter (ou passar a outro campo) salva o preço. Vazio mantém o preço atual.")))
        self._add(form, data.items, item, self.tr("Preço de venda de {0}").format(item))
        recipe = data.recipe(item)
        if recipe:
            form.addRow(QLabel(self.tr("Ingredientes (preço de compra por unidade)")))
        for resource, quantity in recipe.items():
            self._add(form, data.resources, resource, f"{resource} ×{quantity}")
        self.error = QLabel()
        self.error.setStyleSheet(f"color: {LOSS_COLOR}")
        self.error.setWordWrap(True)
        self.error.hide()
        close = QPushButton(self.tr("Fechar"))
        close.setAutoDefault(False)  # Enter confirms a price; it does not close the dialog
        close.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _add(self, form: QFormLayout, book: AnyPriceBook, name: str, label: str) -> None:
        """Add a price field for ``name`` to the form, with its current price and status."""
        status = QLabel()
        status.setMinimumWidth(status.fontMetrics().horizontalAdvance(self.tr("inválido, não salvo")))
        field = PriceField(book, name, _PriceEdit(lambda: self._turn_of(field)), status)
        self._show_current(field)
        field.edit.textEdited.connect(lambda _: self._say(field, "", None))
        field.edit.returnPressed.connect(lambda: self._enter(field))
        field.edit.editingFinished.connect(lambda: self.confirm(field))
        row = QHBoxLayout()
        row.addWidget(field.edit)
        row.addWidget(status)
        form.addRow(label, row)
        self.fields.append(field)

    # ---- one price at a time, as in the terminal
    def _turn_of(self, field: PriceField) -> None:
        """A field got the focus: copy its name, once per turn (not again when the player comes
        back from the game to the same field)."""
        if field is self._copied:
            return
        self._copied = field
        try:
            clipboard.copy(field.name)
        except PyperclipException as error:
            self._show_error(
                field, self.tr("Não foi possível copiar o nome para a área de transferência: {0}").format(error)
            )

    def _enter(self, field: PriceField) -> None:
        """Enter in a field: confirm it, then go to the next field."""
        if self.confirm(field):
            self.focusNextChild()

    def confirm(self, field: PriceField) -> bool:
        """Handle the text typed in ``field``, as when Enter is pressed in the terminal: save it,
        keep the price if it is empty, or refuse it. False when it was refused or not saved."""
        text = field.edit.text()
        if text != field.handled:
            field.handled = text
            field.ok = self._store(field, text)
        return field.ok

    def _store(self, field: PriceField, text: str) -> bool:
        """Save the typed price, keep the stored one for an empty field, or refuse an invalid one.
        True unless refused.
        """
        if not text.strip():
            self._say(field, "", None)  # the stored price is kept
            self._clear_error(field)
            return True
        try:
            price = parse_price(text)
        except ValueError:
            self._say(field, self.tr("inválido, não salvo"), LOSS_COLOR)
            self._show_error(
                field,
                self.tr(
                    "Preço inválido para {0}: informe um inteiro positivo (ex.: 1500 ou 1.500) "
                    "ou deixe vazio para manter o preço atual."
                ).format(field.name),
            )
            return False
        try:
            field.book.set_price(field.name, price)
        except DataFileError as error:
            self._say(field, self.tr("não salvo"), LOSS_COLOR)
            self._show_error(
                field,
                self.tr(
                    "Não foi possível salvar o preço de {0}. O arquivo abaixo não foi alterado.\n"
                    "Arquivo: {1}\nProblema: {2}\n"
                    "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)."
                ).format(field.name, error.path, error.detail),
            )
            return False
        self.saved.append(field.name)
        self._say(field, self.tr("salvo"), PROFIT_COLOR)
        self._show_current(field)
        self._clear_error(field)
        return True

    def done(self, result: int) -> None:
        """Closing (Fechar, Esc or the window's button) confirms what was not confirmed yet."""
        pending = [field for field in self.fields if field.edit.text() != field.handled]
        if all([self.confirm(field) for field in pending]):  # a list: every field is confirmed
            super().done(result)

    # ---- what the dialog says
    def _show_current(self, field: PriceField) -> None:
        """Show the stored price as the empty field's placeholder."""
        field.edit.setPlaceholderText(self.tr("atual: {0}").format(format_price(field.book.price(field.name))))

    def _say(self, field: PriceField, text: str, color: str | None) -> None:
        """Set the status next to a field (saved, refused…)."""
        field.status.setText(text)
        field.status.setStyleSheet(f"color: {color}" if color else "")

    def _show_error(self, field: PriceField, text: str) -> None:
        """Show an error under the form, belonging to ``field``."""
        self._error_of = field
        self.error.setText(text)
        self.error.show()

    def _clear_error(self, field: PriceField) -> None:
        """Hide the error, if it belongs to ``field``."""
        if self._error_of is field:
            self._error_of = None
            self.error.hide()


class PriceListDialog(QDialog):
    """The prices of one list in an update, typed together in one form: a market's
    blacklisted names, the names that could not be read, or a whole market with reading off.

    A field per name, its current price shown; clicking a field (or reaching it with Enter or Tab)
    puts its name on the clipboard for the market search. Empty keeps the price. Salvar,
    Esc and closing the dialog all keep what was typed: nothing typed is thrown away. An invalid
    price is refused with a message and the dialog stays open. The update saves the answers."""

    def __init__(self, label: str, category: str, requests: Sequence[PriceRequest], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("{0} — {1}").format(label, category))
        self.requests = list(requests)
        self.answers: list[int | None] = [None] * len(self.requests)
        self.edits: list[QLineEdit] = []
        self._copied: str | None = None
        form = QFormLayout()
        form.addRow(
            QLabel(
                self.tr(
                    "Digite os preços. Vazio mantém o preço atual. Cada campo copia o nome para a busca no mercado."
                )
            )
        )
        for request in self.requests:
            edit = _PriceEdit(partial(self._turn_of, request.name))
            edit.setPlaceholderText(self.tr("atual: {0}").format(format_price(request.current)))
            edit.returnPressed.connect(self.focusNextChild)  # Enter: the next price, then Salvar
            form.addRow(request.name, edit)
            self.edits.append(edit)
        self.error = QLabel()
        self.error.setStyleSheet(f"color: {LOSS_COLOR}")
        self.error.setWordWrap(True)
        self.error.hide()
        self.save = QPushButton(self.tr("Salvar"))
        self.save.setAutoDefault(False)  # Enter goes to the next price; it does not close the dialog
        self.save.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.save)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _turn_of(self, name: str) -> None:
        """A field's turn has come: put its name on the clipboard for the market search, once."""
        if name == self._copied:
            return  # not again when the player comes back from the game to the same field
        self._copied = name
        try:
            clipboard.copy(name)
        except PyperclipException as error:
            self._show_error(self.tr("Não foi possível copiar o nome para a área de transferência: {0}").format(error))

    def done(self, result: int) -> None:
        """Salvar, Esc or closing: keep the answers if every price is valid; otherwise stay open."""
        answers: list[int | None] = []
        for request, edit in zip(self.requests, self.edits, strict=True):
            text = edit.text()
            if not text.strip():
                answers.append(None)
                continue
            try:
                answers.append(parse_price(text))
            except ValueError:
                edit.setFocus()
                self._show_error(
                    self.tr(
                        "Preço inválido para {0}: informe um inteiro positivo (ex.: 1500 ou 1.500) "
                        "ou deixe vazio para manter o preço atual."
                    ).format(request.name)
                )
                return
        self.answers = answers
        super().done(result)

    def _show_error(self, text: str) -> None:
        """Show an error under the form."""
        self.error.setText(text)
        self.error.show()


def main() -> int:  # pragma: no cover - opens a window; RankingWindow itself is tested
    """Open the window. Returns the exit code; data left in app/ or a bad config file stops it with a message."""
    app = QApplication(sys.argv)
    try:
        check_data_moved()  # before anything is read: data left in app/ would not be seen
        config = load_config()
    except DataNotMovedError as error:
        QMessageBox.critical(None, "Dofus Profits", str(error))
        return 1
    except DataFileError as error:
        QMessageBox.critical(None, "Dofus Profits", tr("Erro em um arquivo de configuração: {0}").format(error))
        return 1
    window = RankingWindow(config)
    window.show()
    try:
        return app.exec()
    finally:
        wait_for_pending_emails(EMAIL_EXIT_TIMEOUT_SECONDS)
