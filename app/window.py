"""The ranking window (Phase 11): option 2 as a desktop window.

Server, profession, sort and level range are chosen at the top; the table updates as soon as
one changes, best item first. Items the chosen sort cannot rank (D-7) and items of unknown
level (D-9) are listed in their own groups, as in the terminal. The results come from
``Profession.ranking``, the same function option 2 uses.

Prices are only read here; they are still updated with the terminal menu (``main.py``).
Texts go through Qt's ``tr`` so they can be translated later (D-20).
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config import Config, load_config
from .io_utils import DataFileError
from .profession import Profession, Ranking, Row
from .ranking import SORTS, Sort
from .render import format_kamas, format_price, missing_inputs

MIN_LEVEL, MAX_LEVEL = 1, 200

# Darker than the terminal's (app/render.py), which are made for a dark background
PROFIT_COLOR, LOSS_COLOR, INCOMPLETE_COLOR = "#1a7f37", "#cf222e", "#b35900"

# Columns of the table
NAME, LEVEL, SELL, COST, PROFIT, ROI, MISSING = range(7)
NUMBER_COLUMNS = (LEVEL, SELL, COST, PROFIT, ROI)

Loader = Callable[[str, str], Profession]  # (server, profession) -> its data


def tr(text: str) -> str:
    """Translate a text outside a widget (D-20)."""
    return QCoreApplication.translate("RankingWindow", text)


class RankingWindow(QMainWindow):
    def __init__(self, config: Config, load: Loader = Profession.load) -> None:
        super().__init__()
        self._config = config
        self._load = load
        self._data: Profession | None = None
        self.setWindowTitle("Dofus Profits")

        self.server = QComboBox()
        for server in config.servers:
            self.server.addItem(server.capitalize(), server)
        self.profession = QComboBox()
        for profession in config.professions:
            self.profession.addItem(profession.capitalize(), profession)
        self.sort = QComboBox()
        for sort in SORTS:
            self.sort.addItem(tr(sort.label), sort.number)
        self.sort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.first_level = self._level_box(MIN_LEVEL)
        self.last_level = self._level_box(MAX_LEVEL)
        self.user_level = self._level_box(MAX_LEVEL)
        self.levels_label = QLabel(self.tr("Níveis"))
        self.to_label = QLabel(self.tr("a"))
        self.user_level_label = QLabel(self.tr("Seu nível na profissão"))
        self.reload = QPushButton(self.tr("Recarregar"))
        self.reload.setToolTip(self.tr("Lê os arquivos de novo, depois de atualizar preços pelo terminal"))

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
        self.table.setUniformRowHeights(True)

        filters = QHBoxLayout()
        for label, widget in (
            (self.tr("Servidor"), self.server),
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
        filters.addWidget(self.reload)

        layout = QVBoxLayout()
        layout.addLayout(filters)
        layout.addWidget(self.table)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.resize(1200, 700)

        self.server.currentIndexChanged.connect(self.load_data)
        self.profession.currentIndexChanged.connect(self.load_data)
        self.reload.clicked.connect(self.load_data)
        self.sort.currentIndexChanged.connect(self.show_ranking)
        for box in (self.first_level, self.last_level, self.user_level):
            box.valueChanged.connect(self.show_ranking)
        self.load_data()

    def _level_box(self, value: int) -> QSpinBox:
        box = QSpinBox()
        box.setRange(MIN_LEVEL, MAX_LEVEL)
        box.setValue(value)
        return box

    # ---- choices
    def chosen_sort(self) -> Sort:
        return SORTS[self.sort.currentIndex()]

    def chosen_levels(self) -> tuple[int, int]:
        """The range typed, in order even if typed backwards."""
        first, last = self.first_level.value(), self.last_level.value()
        return (first, last) if first <= last else (last, first)

    # ---- data
    def load_data(self) -> None:
        """Read the chosen server's and profession's files, then show the ranking."""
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
        self.show_ranking()

    def show_ranking(self) -> None:
        sort = self.chosen_sort()
        for widget in (self.levels_label, self.first_level, self.to_label, self.last_level):
            widget.setVisible(not sort.uses_xp)
        for widget in (self.user_level_label, self.user_level):
            widget.setVisible(sort.uses_xp)

        self.table.clear()
        if self._data is None:
            return
        if sort.uses_xp:
            ranking = self._data.ranking(sort, user_level=self.user_level.value())
        else:
            ranking = self._data.ranking(sort, levels=self.chosen_levels())
        self._fill(ranking)
        self.statusBar().showMessage(
            self.tr("Classificados: {0} · Cálculo incompleto: {1} · Nível desconhecido: {2}").format(
                len(ranking.ranked), len(ranking.incomplete), len(ranking.unknown_level)
            )
        )

    # ---- table
    def _fill(self, ranking: Ranking) -> None:
        # The terminal puts the best item last, next to the prompt; a window shows it first
        self._group(self.tr("Classificação"), list(reversed(ranking.ranked)))
        self._group(self.tr("Cálculo incompleto (fora da classificação)"), ranking.incomplete)
        self._group(self.tr("Nível desconhecido (fora da classificação e do filtro de nível)"), ranking.unknown_level)
        self.table.expandAll()
        for column in range(self.table.columnCount()):
            self.table.resizeColumnToContents(column)

    def _group(self, title: str, rows: Sequence[Row]) -> None:
        if not rows:
            return
        header = QTreeWidgetItem(self.table, [f"{title} ({len(rows)})"])
        header.setFirstColumnSpanned(True)
        font = header.font(NAME)
        font.setBold(True)
        header.setFont(NAME, font)
        for row in rows:
            self._row(header, row)

    def _row(self, parent: QTreeWidgetItem, row: Row) -> None:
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
        for column in NUMBER_COLUMNS:
            item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if profit is None:
            color = INCOMPLETE_COLOR
        else:
            color = PROFIT_COLOR if profit > 0 else LOSS_COLOR
        item.setForeground(PROFIT, QBrush(QColor(color)))

    # ---- what the table shows, for tests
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


def main() -> int:  # pragma: no cover - opens a window; RankingWindow itself is tested
    app = QApplication(sys.argv)
    try:
        config = load_config()
    except DataFileError as error:
        QMessageBox.critical(None, "Dofus Profits", tr("Erro em um arquivo de configuração: {0}").format(error))
        return 1
    window = RankingWindow(config)
    window.show()
    return app.exec()
