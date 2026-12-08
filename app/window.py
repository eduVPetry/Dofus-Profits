"""The ranking window (Phase 11): option 2 as a desktop window.

Server, profession, sort and level range are chosen at the top; the table updates as soon as
one changes, best item first. Items the chosen sort cannot rank (D-7) and items of unknown
level (D-9) are listed in their own groups, as in the terminal. The results come from
``Profession.ranking``, the same function option 2 uses.

Prices can be typed here (``PriceDialog``): an item's sell price and its ingredients' prices,
each saved as soon as it is confirmed, as in the terminal. Reading them from the game is still
done with the terminal menu (``main.py``). Texts go through Qt's ``tr`` so they can be
translated later (D-20).
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pyperclip import PyperclipException
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QBrush, QColor, QFocusEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import clipboard
from .config import Config, load_config
from .io_utils import DataFileError
from .price_book import PriceBook
from .profession import Profession, Ranking, Row
from .ranking import SORTS, Sort
from .render import format_kamas, format_price, missing_inputs
from .ui import parse_price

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
        self.edit_prices = QPushButton(self.tr("Editar preços…"))
        self.edit_prices.setToolTip(
            self.tr("Preço de venda do item e preços dos ingredientes (ou clique duas vezes no item)")
        )
        self.edit_prices.setEnabled(False)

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
        filters.addWidget(self.edit_prices)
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
        self.edit_prices.clicked.connect(self.open_price_dialog)
        self.table.itemSelectionChanged.connect(lambda: self.edit_prices.setEnabled(self.selected_item() is not None))
        self.table.itemDoubleClicked.connect(lambda *_: self.open_price_dialog())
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

    def chosen_levels(self) -> tuple[int, int] | None:
        """The range chosen, or None when it is backwards: the terminal refuses it too (D-23)."""
        first, last = self.first_level.value(), self.last_level.value()
        return (first, last) if first <= last else None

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
        if sort.uses_xp:
            ranking = self._data.ranking(sort, user_level=self.user_level.value())
        else:
            ranking = self._data.ranking(sort, levels=levels)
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
        item.setData(NAME, Qt.ItemDataRole.UserRole, name)  # group headers have none
        for column in NUMBER_COLUMNS:
            item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if profit is None:
            color = INCOMPLETE_COLOR
        else:
            color = PROFIT_COLOR if profit > 0 else LOSS_COLOR
        item.setForeground(PROFIT, QBrush(QColor(color)))

    # ---- typing prices
    def selected_item(self) -> str | None:
        """The item of the selected row, or None (nothing selected, or a group header)."""
        row = self.table.currentItem()
        name = row.data(NAME, Qt.ItemDataRole.UserRole) if row is not None and row.isSelected() else None
        return name if isinstance(name, str) else None

    def open_price_dialog(self) -> None:
        name = self.selected_item()
        if self._data is None or name is None:
            return
        dialog = PriceDialog(self._data, name, self)
        dialog.exec()
        if dialog.saved:
            self.show_ranking()  # prices were saved: rank again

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


class _PriceEdit(QLineEdit):
    """A price field that says when it gets the focus."""

    def __init__(self, on_focus: Callable[[], None]) -> None:
        super().__init__()
        self._on_focus = on_focus

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self._on_focus()


@dataclass
class PriceField:
    """One price in the dialog: where it is saved, its name, its field and what became of it."""

    book: PriceBook
    name: str
    edit: QLineEdit
    status: QLabel
    handled: str = ""  # the text last saved, refused or left empty: confirming it again does nothing
    ok: bool = True  # False: that text was refused or could not be saved


class PriceDialog(QDialog):
    """Type an item's sell price and its ingredients' prices, as in the terminal (owner, 2026-12-07).

    Each price is saved as soon as it is confirmed, with Enter or by leaving its field (REL-02);
    Enter then goes to the next price, as the terminal asks for the next one. An empty field keeps
    the price (a price is never erased, Q-01). An invalid price is refused with a message and the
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

    def _add(self, form: QFormLayout, book: PriceBook, name: str, label: str) -> None:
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
        field.edit.setPlaceholderText(self.tr("atual: {0}").format(format_price(field.book.price(field.name))))

    def _say(self, field: PriceField, text: str, color: str | None) -> None:
        field.status.setText(text)
        field.status.setStyleSheet(f"color: {color}" if color else "")

    def _show_error(self, field: PriceField, text: str) -> None:
        self._error_of = field
        self.error.setText(text)
        self.error.show()

    def _clear_error(self, field: PriceField) -> None:
        if self._error_of is field:
            self._error_of = None
            self.error.hide()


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
