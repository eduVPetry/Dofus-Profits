"""The window's ranking table: the ranked items, then those that cannot be ranked, each in a group;
in the resources tab, then the ingredients nobody crafts, with their buy prices.

The window decides what to rank (``Profession.ranking``); this table shows it, each item's name in
brackets. It keeps the selection while it is filled again, hides what the
search leaves out, and says which items are selected, by their id: two items may have the same name.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import QStyledItemDelegate, QStyleOptionViewItem, QTreeWidget, QTreeWidgetItem

from ..models.dofus_types import ItemId
from ..models.i18n import _
from ..models.names import normalize_name
from ..models.numbers import format_decimal, format_kamas
from ..models.profession import Bought, Ranking, Row
from . import theme
from .texts import bracketed, crafted_inputs, format_price, missing_inputs

# After a craft cost that counts some ingredients as crafted, cheaper than buying them; pointing at the
# cell names them
CRAFTED_MARK = "⚒"

# Columns of the table
NAME, LEVEL, SELL, COST, PROFIT, ROI, MISSING = range(7)
# The data each item's name cell keeps besides its text: the item's id (group headers have none), a
# group header's title, and the set the item belongs to, normalized for the search ("" for none)
ITEM_ROLE = Qt.ItemDataRole.UserRole
TITLE_ROLE = Qt.ItemDataRole.UserRole + 1
SET_ROLE = Qt.ItemDataRole.UserRole + 2
NUMBER_COLUMNS = (LEVEL, SELL, COST, PROFIT, ROI)
# These sorts are chosen by clicking the column's header, the others in the window's box.
# The first click shows the best on top; a second click on the same header turns it around.
# Item and Sell price sort in the window only (COLUMN_ONLY_SORTS); Missing does not sort.
SORT_COLUMNS = {  # column -> the sort's id
    NAME: "item",
    LEVEL: "level",
    SELL: "sell_price",
    COST: "craft_cost",
    PROFIT: "profit",
    ROI: "roi",
}


class _OwnColourDelegate(QStyledItemDelegate):
    """Keeps a cell's own colour (profit, loss, unknown) when its row is selected, where Qt would
    draw it as any selected text."""

    def initStyleOption(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        super().initStyleOption(option, index)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if isinstance(brush, QBrush):
            option.palette.setBrush(QPalette.ColorRole.HighlightedText, brush)


class RankingTable(QTreeWidget):
    """The items of a ranking in three groups, with their prices, profit, ROI and what is missing,
    and the ingredients bought in a fourth. With ``buying`` (the resources tab) the price column holds
    the sell price of what is crafted and the buy price of what is bought."""

    def __init__(self, *, buying: bool = False) -> None:
        super().__init__()
        self._buying = buying
        self._kept: tuple[set[ItemId], ItemId | None] = (set(), None)  # the selection, while the table is refilled
        self.bought: set[ItemId] = set()  # the ingredients listed, bought rather than crafted
        self.retranslate()
        self.setRootIsDecorated(False)
        self.header().setSectionsClickable(True)
        self.header().setSortIndicatorShown(True)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setItemDelegate(_OwnColourDelegate(self))
        self.set_fonts()
        self.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)  # Ctrl or Shift: several

    def set_fonts(self) -> None:
        """The table's font, at the text's size; the rows' own are set once it is filled again."""
        self.setFont(theme.table_font())  # tabular figures: the kamas of a column line up

    def retranslate(self) -> None:
        """The headers in the interface's language; the rows are, once the table is filled again."""
        self.setHeaderLabels(
            [
                _("Item"),
                _("Level"),
                _("Price") if self._buying else _("Sell price"),
                _("Craft cost"),
                _("Profit"),
                _("ROI"),
                _("Missing"),
            ]
        )
        header = self.headerItem()
        for column in NUMBER_COLUMNS:  # over their values
            header.setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)
        header.setToolTip(SELL, _("Sell price of what is crafted, buy price of what is bought") if self._buying else "")

    def clear_keeping_selection(self) -> None:
        """Empty the table; the items selected now are selected again when it is filled."""
        self._kept = set(self.selected_items()), self.selected_item()
        self.bought = set()
        self.clear()

    def fill(self, ranking: Ranking, *, turned: bool) -> None:
        """Show the ranked items, then the incomplete ones, then those of unknown level, each in its group."""
        # The best item first, unless its header was clicked twice (``turned``)
        ranked = list(reversed(ranking.ranked)) if turned else ranking.ranked
        self._group(_("Ranking"), ranked)
        self._group(_("Incomplete calculation (not ranked)"), ranking.incomplete)
        self._group(_("Unknown level (not ranked, not filtered by level)"), ranking.unknown_level)
        if ranking.bought:
            header = self._header(_("Ingredients nobody crafts (bought)"), len(ranking.bought))
            for bought in ranking.bought:
                self._bought_row(header, bought)
        self.expandAll()
        for column in range(self.columnCount()):
            self.resizeColumnToContents(column)

    def _group(self, title: str, rows: Sequence[Row]) -> None:
        """A group of rows under a title with its count; nothing when the group is empty."""
        if not rows:
            return
        header = self._header(title, len(rows))
        for row in rows:
            self._row(header, row)

    def _header(self, title: str, count: int) -> QTreeWidgetItem:
        """A group's title, in bold, with its count."""
        header = QTreeWidgetItem(self, [f"{title} ({count})"])
        header.setData(NAME, TITLE_ROLE, title)  # the count changes with the search
        header.setFirstColumnSpanned(True)
        header.setFont(NAME, theme.title_font(theme.GROUP_PT, 600))  # carved, as the tabs' titles
        return header

    def _keep_selected(self, item: QTreeWidgetItem, item_id: ItemId) -> None:
        """Select the row again when its item was selected before the table was filled again."""
        item.setData(NAME, ITEM_ROLE, item_id)  # group headers have none
        selected, current = self._kept
        if item_id == current:  # the item Edit prices acts on, without changing the selection
            self.setCurrentItem(item, NAME, QItemSelectionModel.SelectionFlag.NoUpdate)
        item.setSelected(item_id in selected)  # ranked again after prices change: the selection stays

    def _bought_row(self, parent: QTreeWidgetItem, bought: Bought) -> None:
        """One ingredient bought: its level and buy price; nothing is crafted, so nothing else."""
        cells = [""] * self.columnCount()
        cells[NAME] = bracketed(bought.name)
        cells[LEVEL] = _("unknown") if bought.level is None else str(bought.level)
        cells[SELL] = format_price(bought.price)
        item = QTreeWidgetItem(parent, cells)
        item.setData(NAME, SET_ROLE, "")
        self.bought.add(bought.item)
        self._keep_selected(item, bought.item)
        for column in (LEVEL, SELL):
            item.setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)

    def _row(self, parent: QTreeWidgetItem, row: Row) -> None:
        """One item's row: level, prices, profit, ROI and what is missing."""
        level, valuation = row.level, row.valuation
        profit, roi = valuation.profit, valuation.roi
        cells = [""] * self.columnCount()
        cells[NAME] = bracketed(row.name)
        cells[LEVEL] = _("unknown") if level is None else str(level)
        cells[SELL] = format_price(valuation.sell_price)
        cells[COST] = format_price(valuation.craft_cost)
        if valuation.crafted_ingredients:
            cells[COST] = f"{cells[COST]} {CRAFTED_MARK}"
        cells[PROFIT] = _("incomplete") if profit is None else format_kamas(profit)
        # TRANSLATORS: a percentage; French puts a space before the sign
        cells[ROI] = "" if roi is None else _("{roi}%").format(roi=format_decimal(roi, 2))
        cells[MISSING] = ", ".join(missing_inputs(valuation))
        item = QTreeWidgetItem(parent, cells)
        if crafted := crafted_inputs(valuation):
            item.setToolTip(COST, crafted)  # which ingredients the mark stands for
        item.setData(NAME, SET_ROLE, normalize_name(row.set_name or ""))
        if row.set_name:
            item.setToolTip(NAME, row.set_name)  # why a search for the set shows it
        self._keep_selected(item, row.item)
        for column in NUMBER_COLUMNS:
            item.setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)
        palette = theme.current()
        if profit is None:  # unknown: muted and slanted, as nothing is known of it
            color = palette.ink_muted
            font = item.font(PROFIT)
            font.setItalic(True)
            item.setFont(PROFIT, font)
        else:
            color = palette.profit if profit > 0 else palette.loss
        item.setForeground(PROFIT, QBrush(QColor(color)))

    def search(self, text: str) -> None:
        """Hide the items whose name does not have ``text`` (the brackets do not count), unless the name
        of their set has it: a set's name, or part of it, shows the set's items. A group without one is
        hidden, and its count says how many are shown. Only what is shown changes, never what is
        updated."""
        wanted = normalize_name(text)
        for i in range(self.topLevelItemCount()):
            header = self.topLevelItem(i)
            assert header is not None
            rows = [header.child(j) for j in range(header.childCount())]
            shown = 0
            for row in rows:
                assert row is not None
                row.setHidden(wanted not in normalize_name(row.text(NAME)) and wanted not in row.data(NAME, SET_ROLE))
                shown += not row.isHidden()
            header.setHidden(shown == 0)
            title, total = header.data(NAME, TITLE_ROLE), len(rows)
            count = str(total) if shown == total else _("{shown} of {total}").format(shown=shown, total=total)
            header.setText(NAME, f"{title} ({count})")

    def selected_item(self) -> ItemId | None:
        """The item of the selected row, or None (nothing selected, or a group header)."""
        row = self.currentItem()
        chosen = row is not None and row.isSelected() and not row.isHidden()
        item = row.data(NAME, ITEM_ROLE) if row is not None and chosen else None
        return item if isinstance(item, int) else None

    def selected_items(self) -> list[ItemId]:
        """The items of the selected rows that are shown (group headers are not items). A row the search
        hides is left out: nothing hidden is updated."""
        items = [row.data(NAME, ITEM_ROLE) for row in self.selectedItems() if not row.isHidden()]
        return [item for item in items if isinstance(item, int)]

    def listed_bought(self) -> list[ItemId]:
        """Every ingredient bought listed, top to bottom, whether the search shows it or not."""
        items: list[ItemId] = []
        for i in range(self.topLevelItemCount()):
            header = self.topLevelItem(i)
            assert header is not None
            for j in range(header.childCount()):
                child = header.child(j)
                assert child is not None
                item = child.data(NAME, ITEM_ROLE)
                if item in self.bought:
                    items.append(item)
        return items

    def shown(self) -> dict[str, list[str]]:
        """Each group's title (without its count) -> the item names in it (without their brackets), top to
        bottom."""
        groups: dict[str, list[str]] = {}
        for i in range(self.topLevelItemCount()):
            header = self.topLevelItem(i)
            assert header is not None
            names: list[str] = []
            for j in range(header.childCount()):
                child = header.child(j)
                assert child is not None
                names.append(child.text(NAME)[1:-1])
            groups[header.text(NAME).rsplit(" (", 1)[0]] = names
        return groups

    def bought_shown(self) -> list[tuple[str, str, str]]:
        """The ingredients bought, top to bottom, shown or not: (name without its brackets, level, price), as shown."""
        rows: list[tuple[str, str, str]] = []
        for i in range(self.topLevelItemCount()):
            header = self.topLevelItem(i)
            assert header is not None
            for j in range(header.childCount()):
                child = header.child(j)
                assert child is not None
                if child.data(NAME, ITEM_ROLE) in self.bought:
                    rows.append((child.text(NAME)[1:-1], child.text(LEVEL), child.text(SELL)))
        return rows
