"""The window's ranking table: the ranked items, then those that cannot be ranked, each in a group;
in the resources tab, then the ingredients nobody manufactures, with their prices.

The window decides what to rank (``Profession.ranking``); this table shows it, each item's name in
brackets. It keeps the selection while it is filled again, hides what the
search leaves out, and says which items are selected, by their id: two items may have the same name.
With nothing to show, it says why (``explain_empty``) where the rows would be.
"""

from __future__ import annotations

import html
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import (
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFocusEvent,
    QHelpEvent,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolTip,
    QTreeWidget,
    QTreeWidgetItem,
)

from ..models.dofus_types import ItemId
from ..models.i18n import _
from ..models.names import normalize_name
from ..models.numbers import format_decimal, format_kamas
from ..models.profession import Bought, Ranking, Row
from . import icons, theme
from .item_icons import icon_loader
from .texts import (
    UNKNOWN,
    bracketed,
    format_age,
    format_moment,
    format_price,
    hours_since,
    manufactured_inputs,
    missing_inputs,
)

# After a manufacturing cost that counts some ingredients as manufactured, cheaper than buying them; pointing at the
# cell names them. It is drawn as a hammer just before the number, so that the costs still line up (``_CellDelegate``)
MANUFACTURED_MARK = "⚒"

# Columns of the table
NAME, LEVEL, PRICE, PRICE_AGE, COST, COST_AGE, PROFIT, ROI, MISSING = range(9)
# The data each item's name cell keeps besides its text: the item's id (group headers have none), a
# group header's title, the set the item belongs to, normalized for the search ("" for none) and as
# the game names it (for its tooltip), and the id of the item's picture
ITEM_ROLE = Qt.ItemDataRole.UserRole
TITLE_ROLE = Qt.ItemDataRole.UserRole + 1
SET_ROLE = Qt.ItemDataRole.UserRole + 2
SET_NAME_ROLE = Qt.ItemDataRole.UserRole + 3
ICON_ROLE = Qt.ItemDataRole.UserRole + 4
# The size of an item's picture in its name's tooltip, in the screen's pixels (the API's are 64)
TIP_ICON_SIZE = 48
AGE_COLUMNS = (PRICE_AGE, COST_AGE)  # how old the price, and the oldest price in the cost, before them are
NUMBER_COLUMNS = (LEVEL, PRICE, PRICE_AGE, COST, COST_AGE, PROFIT, ROI)
AGES_EVERY_MS = 60_000  # how often the ages shown are counted again: the window may stay open for hours
NUMBERS = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter  # their units over each other's, to be compared
# How the table's width is shared (``RankingTable.fit_columns``): the least each number column takes and
# the name gives way to, in letters, and what the name takes of the room left, the rest being Missing's
NUMBER_LETTERS, NAME_LETTERS, MISSING_LETTERS = 9, 18, 16
NAME_SHARE = 0.4
# These sorts are chosen by clicking the column's header, the others in the window's box.
# The first click shows the best on top; a second click on the same header turns it around.
# Item, Price and the ages sort in the window only (COLUMN_ONLY_SORTS); Missing does not sort.
SORT_COLUMNS = {  # column -> the sort's id
    NAME: "item",
    LEVEL: "level",
    PRICE: "price",
    PRICE_AGE: "price_age",
    COST: "manufacturing_cost",
    COST_AGE: "cost_age",
    PROFIT: "profit",
    ROI: "roi",
}


class _Aged(NamedTuple):
    """An age the table shows, kept to be counted again as time passes."""

    row: QTreeWidgetItem
    column: int
    seen: datetime | None  # None: the price's record does not say when
    old_after: int  # the player's threshold, in hours
    ingredient: str | None  # whose price it is, in a manufacturing cost; None: the row's own


def name_tooltip(set_name: str | None, icon: Path | None) -> str:
    """What pointing at an item's name shows: its picture, once downloaded, beside the name of its
    set; either alone when the other is missing; "" (no tooltip) when both are."""
    if icon is None:
        return set_name or ""
    source = html.escape(QUrl.fromLocalFile(str(icon)).toString())
    picture = f'<img src="{source}" width="{TIP_ICON_SIZE}" height="{TIP_ICON_SIZE}">'
    if not set_name:
        return picture
    return (
        '<table cellspacing="0" cellpadding="0"><tr>'
        f'<td>{picture}</td><td style="vertical-align: middle; padding-left: 8px">{html.escape(set_name)}</td>'
        "</tr></table>"
    )


class _CellDelegate(QStyledItemDelegate):
    """Keeps a cell's own colour (profit, loss, unknown) when its row is selected, where Qt would
    draw it as any selected text; gives the rows room; and draws the mark of a cost that counts
    ingredients as manufactured apart from its number."""

    def __init__(self, parent: QTreeWidget) -> None:
        super().__init__(parent)
        self._drawn_for: tuple[str, int] | None = None
        self._hammer = QPixmap()

    def initStyleOption(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        super().initStyleOption(option, index)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if isinstance(brush, QBrush):
            option.palette.setBrush(QPalette.ColorRole.HighlightedText, brush)
        if self._is_marked(index):
            option.text = option.text.removesuffix(MANUFACTURED_MARK).rstrip()

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        """The cell, and the mark of a cost just before its number, wherever the number starts."""
        super().paint(painter, option, index)
        if not self._is_marked(index):
            return
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        table = self.parent()
        assert isinstance(table, QTreeWidget)
        style = table.style()
        text = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, cell, table)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, cell, table) + 1  # Qt's, beside a text
        number = text.right() + 1 - margin - cell.fontMetrics.horizontalAdvance(cell.text)
        side = icons.icon_size()
        painter.drawPixmap(number - theme.TIGHT - side, text.center().y() - side // 2 + 1, self._mark())

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        """The cell's text with room above and under it, and for the mark of a cost."""
        size = super().sizeHint(option, index)
        mark = icons.icon_size() + theme.TIGHT if self._is_marked(index) else 0
        return QSize(size.width() + mark, size.height() + theme.scaled(theme.NEAR))

    @staticmethod
    def _is_marked(index: QModelIndex | QPersistentModelIndex) -> bool:
        """True for a cost that counts some ingredients as manufactured."""
        return index.column() == COST and str(index.data() or "").endswith(MANUFACTURED_MARK)

    def _mark(self) -> QPixmap:
        """The hammer, drawn again only when the theme or the text's size changed."""
        wanted = (theme.current().ink_muted, icons.icon_size())
        if self._drawn_for != wanted:
            self._drawn_for = wanted
            self._hammer = icons.pixmap("hammer", wanted[0])
        return self._hammer


class _Header(QHeaderView):
    """The columns' titles, the one sorted by with an arrow beside it: before a number's title, which
    ends over the numbers, and after a text's. The style's own arrow would cut the title short.

    With the keyboard, Tab comes here after the table; Left and Right go from title to title, and Enter
    or Space is a click on the one framed."""

    def __init__(self, parent: QTreeWidget) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._at = PROFIT  # the title the keyboard is on
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Another title, or a click on this one."""
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}
        key = Qt.Key(event.key())
        if key in steps:
            self._at = min(max(self._at + steps[key], 0), self.count() - 1)
            self.viewport().update()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.sectionClicked.emit(self._at)
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event: QFocusEvent) -> None:
        """The frame shows on the title sorted by, when there is one."""
        super().focusInEvent(event)
        if self.sortIndicatorSection() in range(self.count()):
            self._at = self.sortIndicatorSection()
        self.viewport().update()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """The frame goes with the keyboard."""
        super().focusOutEvent(event)
        self.viewport().update()

    def paintSection(self, painter: QPainter, rect: QRect, logicalIndex: int) -> None:
        """The title as the style draws it, then the arrow: up when the lowest is on top."""
        painter.save()
        super().paintSection(painter, rect, logicalIndex)
        painter.restore()
        if self.hasFocus() and logicalIndex == self._at:
            painter.setPen(QPen(QColor(theme.current().eye), 2))
            painter.drawRect(rect.adjusted(1, 1, -1, -1))
        if logicalIndex != self.sortIndicatorSection():
            return
        up = self.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
        side = theme.scaled(12)
        arrow = icons.pixmap("chevron-up" if up else "chevron-down", theme.current().eye, side)
        title = self.fontMetrics().horizontalAdvance(str(self.model().headerData(logicalIndex, self.orientation())))
        x = rect.left() + theme.NEAR + title + theme.TIGHT
        if logicalIndex in NUMBER_COLUMNS:
            x = rect.right() - theme.NEAR - title - theme.TIGHT - side
        painter.drawPixmap(x, rect.center().y() - side // 2 + 1, arrow)


class RankingTable(QTreeWidget):
    """The items of a ranking in three groups, with their prices, profit, ROI and what is missing,
    and the ingredients bought in a fourth. With ``buying`` (the resources tab) the price column holds
    the price of what is manufactured and of what is bought."""

    def __init__(self, *, buying: bool = False) -> None:
        super().__init__()
        self._buying = buying
        self.setHeader(_Header(self))
        self.header().setSectionsClickable(True)  # after setHeader, which turns it off
        self.header().setSortIndicatorShown(True)
        self._wanted = dict.fromkeys(range(MISSING + 1), 0)  # the width each column's contents ask for
        self._least = dict(self._wanted)  # and the least that cuts nothing, for a narrow window
        self._kept: tuple[set[ItemId], ItemId | None] = (set(), None)  # the selection, while the table is refilled
        self.bought: set[ItemId] = set()  # the ingredients listed, bought rather than manufactured
        self._aged: list[_Aged] = []  # the ages shown
        self._old_after = (0, 0)  # the thresholds, in hours: of the items' prices, and of what is bought
        self.empty_text = ""  # why there is nothing to show, said while there is nothing
        self.retranslate()
        self.setIndentation(0)  # a group's items under its title, and under the column's
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setItemDelegate(_CellDelegate(self))
        self.set_fonts()
        self.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)  # Ctrl or Shift: several
        header = self.header()
        header.setSectionResizeMode(MISSING, QHeaderView.ResizeMode.Stretch)  # the width the others leave
        header.setMinimumSectionSize(1)  # ``fit_columns`` says how narrow each may be
        icon_loader().ready.connect(self._icon_came)
        self._ageing = QTimer(self)
        self._ageing.timeout.connect(self.show_ages)
        self._ageing.start(AGES_EVERY_MS)

    def set_fonts(self) -> None:
        """The table's font, at the text's size; the rows' own are set once it is filled again."""
        self.setFont(theme.table_font())  # tabular figures: the kamas of a column line up

    def retranslate(self) -> None:
        """The headers in the interface's language; the rows are, once the table is filled again."""
        self.setHeaderLabels(
            [
                _("Item"),
                _("Level"),
                _("Price"),
                _("Age"),
                _("Manufacturing cost"),
                _("Age"),
                _("Profit"),
                _("ROI"),
                _("Missing"),
            ]
        )
        self.setAccessibleName(_("Ranking"))
        header = self.headerItem()
        for column in NUMBER_COLUMNS:  # over their values
            header.setTextAlignment(column, NUMBERS)
        header.setToolTip(PRICE_AGE, _("How long ago the price was read or typed"))
        header.setToolTip(COST_AGE, _("How old the oldest ingredient price in the manufacturing cost is"))

    def clear_keeping_selection(self) -> None:
        """Empty the table; the items selected now are selected again when it is filled."""
        self._kept = set(self.selected_items()), self.selected_item()
        self.bought = set()
        self._aged = []  # before their rows go
        self.clear()

    def fill(self, ranking: Ranking, *, turned: bool, old_after: tuple[int, int] = (12, 2)) -> None:
        """Show the ranked items, then the incomplete ones, then those of unknown level, each in its group.
        ``old_after``: from how many hours on a price is old, an item's and an ingredient's."""
        self._old_after = old_after
        # The best item first, unless its header was clicked twice (``turned``)
        ranked = list(reversed(ranking.ranked)) if turned else ranking.ranked
        self._group(_("Ranking"), ranked)
        self._group(_("Incomplete calculation (not ranked)"), ranking.incomplete)
        self._group(_("Unknown level (not ranked, not filtered by level)"), ranking.unknown_level)
        if ranking.bought:
            header = self._header(_("Ingredients nobody manufactures (bought)"), len(ranking.bought))
            for bought in ranking.bought:
                self._bought_row(header, bought)
        self.show_ages()
        self.expandAll()
        self._measure_columns()
        self.fit_columns()

    def _measure_columns(self) -> None:
        """Keep the width each column's contents ask for, the rows being filled."""
        letter = self.fontMetrics().averageCharWidth()
        arrow = theme.scaled(12) + theme.TIGHT  # the sort's, beside the title of the column sorted by
        self._wanted, self._least = {}, {}
        for column in range(MISSING + 1):
            age = column in AGE_COLUMNS  # short: no wider than it must
            least = letter * NUMBER_LETTERS if column in NUMBER_COLUMNS and not age else 0
            contents, title = self.sizeHintForColumn(column), self.header().sectionSizeHint(column)
            if age:  # Qt's own hint keeps room for an arrow, which is counted below
                title = (
                    self.header().fontMetrics().horizontalAdvance(self.headerItem().text(column)) + 2 * theme.NEAR + 2
                )
            self._wanted[column] = max(contents, title + arrow, least)
            sorted_by = column == self.header().sortIndicatorSection()
            self._least[column] = max(contents, title + (arrow if sorted_by else 0))

    def fit_columns(self) -> None:
        """Share the table's width: the numbers whole, then the names, then what is missing, which is
        cut short when it must be (pointing at it shows it whole). What is left once both are whole, the
        names take part of. When the names and what is missing would be left too little, the numbers give
        up the room they do not need."""
        if not any(self._wanted.values()):
            return  # not filled yet: as Qt made them
        letter = self.fontMetrics().averageCharWidth()
        names, missing = self._wanted[NAME], self._wanted[MISSING]
        numbers = self._wanted
        left = self.viewport().width() - sum(numbers[column] for column in NUMBER_COLUMNS)
        if left < min(names, letter * NAME_LETTERS) + min(missing, letter * MISSING_LETTERS):
            numbers = self._least
            left = self.viewport().width() - sum(numbers[column] for column in NUMBER_COLUMNS)
        if left > names + missing:
            names += round((left - names - missing) * NAME_SHARE)
        else:
            names = max(min(names, left - letter * MISSING_LETTERS), min(names, letter * NAME_LETTERS))
        for column in NUMBER_COLUMNS:
            self.setColumnWidth(column, numbers[column])
        self.setColumnWidth(NAME, names)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Another width: shared again among the columns."""
        super().resizeEvent(event)
        self.fit_columns()

    def explain_empty(self, text: str) -> None:
        """What to say while there is no row to show: its first line is what, the others why or what to do."""
        self.empty_text = text
        self.setAccessibleDescription(text if self.is_empty() else "")
        self.viewport().update()

    def is_empty(self) -> bool:
        """True when no row is in sight: none listed, or the search hides them all."""
        tops = (self.topLevelItem(i) for i in range(self.topLevelItemCount()))
        return all(top is None or top.isHidden() for top in tops)

    def paintEvent(self, event: QPaintEvent) -> None:
        """The rows; with none, why, in the middle."""
        super().paintEvent(event)
        if not self.empty_text or not self.is_empty():
            return
        painter = QPainter(self.viewport())
        palette = theme.current()
        what, _break, why = self.empty_text.partition("\n")
        side = theme.scaled(theme.MARGIN)
        space = self.viewport().rect().adjusted(side, side, -side, -side)
        half = space.height() // 2
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter)
        painter.setFont(theme.title_font(theme.TAB_PT))
        painter.setPen(QColor(palette.ink))
        painter.drawText(space.adjusted(0, 0, 0, -half), flags | int(Qt.AlignmentFlag.AlignBottom), what)
        painter.setFont(theme.text_font())
        painter.setPen(QColor(palette.ink_muted))
        painter.drawText(space.adjusted(0, half + theme.NEAR, 0, 0), flags | int(Qt.AlignmentFlag.AlignTop), why)
        painter.end()

    def _group(self, title: str, rows: Sequence[Row]) -> None:
        """A group of rows under a title with its count; nothing when the group is empty."""
        if not rows:
            return
        header = self._header(title, len(rows))
        for row in rows:
            self._row(header, row)

    def _header(self, title: str, count: int) -> QTreeWidgetItem:
        """A group's title, in bold, with its count, on a band of its own."""
        header = QTreeWidgetItem(self, [f"{title} ({count})"])
        header.setData(NAME, TITLE_ROLE, title)  # the count changes with the search
        header.setFirstColumnSpanned(True)
        header.setFont(NAME, theme.title_font(theme.GROUP_PT, 600))  # carved, as the tabs' titles
        for column in range(self.columnCount()):
            header.setBackground(column, QBrush(QColor(theme.current().page)))
        return header

    def _keep_selected(self, item: QTreeWidgetItem, item_id: ItemId) -> None:
        """Select the row again when its item was selected before the table was filled again."""
        item.setData(NAME, ITEM_ROLE, item_id)  # group headers have none
        selected, current = self._kept
        if item_id == current:  # the item Edit prices acts on, without changing the selection
            self.setCurrentItem(item, NAME, QItemSelectionModel.SelectionFlag.NoUpdate)
        item.setSelected(item_id in selected)  # ranked again after prices change: the selection stays

    def show_ages(self) -> None:
        """Write how old each price is now: muted while recent, and in the text's colour and bolder from the
        player's threshold on. Pointing at one says when it was seen, and of which ingredient it is."""
        palette = theme.current()
        for row, column, seen, old_after, ingredient in self._aged:
            old = seen is None or hours_since(seen) >= old_after
            row.setText(column, _(UNKNOWN) if seen is None else format_age(seen))
            row.setForeground(column, QBrush(QColor(palette.ink if old else palette.ink_muted)))
            row.setFont(column, theme.result_font() if old else theme.table_font())
            when = _("Date not known") if seen is None else format_moment(seen)
            lines = [
                when if ingredient is None else _("Oldest price: {name}, {when}").format(name=ingredient, when=when)
            ]
            if old and seen is not None:
                lines.append(_("Older than your freshness threshold of {hours} h").format(hours=old_after))
            row.setToolTip(column, "\n".join(lines))

    def _bought_row(self, parent: QTreeWidgetItem, bought: Bought) -> None:
        """One ingredient bought: its level and price; nothing is manufactured, so nothing else."""
        cells = [""] * self.columnCount()
        cells[NAME] = bracketed(bought.name)
        cells[LEVEL] = _("unknown") if bought.level is None else str(bought.level)
        cells[PRICE] = format_price(bought.price)
        item = QTreeWidgetItem(parent, cells)
        item.setData(NAME, SET_ROLE, "")
        self._name_tip(item, None, bought.icon)
        self.bought.add(bought.item)
        self._keep_selected(item, bought.item)
        for column in (LEVEL, PRICE, PRICE_AGE):
            item.setTextAlignment(column, NUMBERS)
        if bought.price is not None:
            self._aged.append(_Aged(item, PRICE_AGE, bought.price_seen, self._old_after[1], None))
        self._mute_unknown(item, {LEVEL: bought.level, PRICE: bought.price})

    def _row(self, parent: QTreeWidgetItem, row: Row) -> None:
        """One item's row: level, prices and their ages, profit, ROI and what is missing."""
        level, valuation = row.level, row.valuation
        profit, roi = valuation.profit, valuation.roi
        cells = [""] * self.columnCount()
        cells[NAME] = bracketed(row.name)
        cells[LEVEL] = _("unknown") if level is None else str(level)
        cells[PRICE] = format_price(valuation.price)
        cells[COST] = format_price(valuation.manufacturing_cost)
        if valuation.manufactured_ingredients:
            cells[COST] = f"{cells[COST]} {MANUFACTURED_MARK}"
        cells[PROFIT] = _("incomplete") if profit is None else format_kamas(profit)
        # TRANSLATORS: a percentage; French puts a space before the sign
        cells[ROI] = "" if roi is None else _("{roi}%").format(roi=format_decimal(roi, 2))
        cells[MISSING] = ", ".join(missing_inputs(valuation))
        item = QTreeWidgetItem(parent, cells)
        item.setToolTip(MISSING, cells[MISSING])  # the column may cut it short
        if manufactured := manufactured_inputs(valuation):
            item.setToolTip(COST, manufactured)  # which ingredients the mark stands for
        item.setData(NAME, SET_ROLE, normalize_name(row.set_name or ""))
        self._name_tip(item, row.set_name, row.icon)  # the set: why a search for it shows the item
        self._keep_selected(item, row.item)
        for column in NUMBER_COLUMNS:
            item.setTextAlignment(column, NUMBERS)
        if valuation.price is not None:
            self._aged.append(_Aged(item, PRICE_AGE, row.price_seen, self._old_after[0], None))
        if row.cost_oldest is not None:
            oldest = row.cost_oldest
            self._aged.append(_Aged(item, COST_AGE, oldest.seen, self._old_after[1], bracketed(oldest.name)))
        self._mute_unknown(item, {LEVEL: level, PRICE: valuation.price, COST: valuation.manufacturing_cost})
        palette = theme.current()
        if profit is None:  # unknown: muted and slanted, as nothing is known of it
            color = palette.ink_muted
            font = item.font(PROFIT)
            font.setItalic(True)
            item.setFont(PROFIT, font)
        else:
            color = palette.profit if profit > 0 else palette.loss
            item.setFont(PROFIT, theme.result_font())
        item.setForeground(PROFIT, QBrush(QColor(color)))
        item.setForeground(MISSING, QBrush(QColor(palette.ink_muted)))

    def _mute_unknown(self, item: QTreeWidgetItem, values: Mapping[int, int | None]) -> None:
        """Mute the cells, by column, whose value is not known: they are not read as numbers are."""
        for column, value in values.items():
            if value is None:
                item.setForeground(column, QBrush(QColor(theme.current().ink_muted)))

    def _name_tip(self, item: QTreeWidgetItem, set_name: str | None, icon: int | None) -> None:
        """Keep the set and the picture of the item's row, and show them when its name is pointed at."""
        item.setData(NAME, SET_NAME_ROLE, set_name)
        item.setData(NAME, ICON_ROLE, icon)
        item.setToolTip(NAME, name_tooltip(set_name, None if icon is None else icon_loader().path(icon)))

    def viewportEvent(self, event: QEvent) -> bool:
        """Pointing at an item's name asks for its picture, when it is not on disk yet; the tooltip
        shows what there is meanwhile, and the picture once it has come (``_icon_came``)."""
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            position = event.pos()
            row = self.itemAt(position)
            if row is not None and self.columnAt(position.x()) == NAME:
                icon = row.data(NAME, ICON_ROLE)
                if isinstance(icon, int):
                    icon_loader().ask(icon)
        return super().viewportEvent(event)

    def _icon_came(self, icon: int) -> None:
        """A picture was downloaded: the rows of its items show it, and the tooltip too, when the
        pointer is still on one of their names."""
        path = icon_loader().path(icon)
        for row in self._item_rows():
            if row.data(NAME, ICON_ROLE) == icon:
                row.setToolTip(NAME, name_tooltip(row.data(NAME, SET_NAME_ROLE), path))
        viewport = self.viewport()
        position = viewport.mapFromGlobal(QCursor.pos())
        pointed = self.itemAt(position) if viewport.rect().contains(position) else None
        if pointed is not None and self.columnAt(position.x()) == NAME and pointed.data(NAME, ICON_ROLE) == icon:
            rect = self.visualItemRect(pointed)
            QToolTip.showText(QCursor.pos(), pointed.toolTip(NAME), viewport, rect)

    def _item_rows(self) -> Iterator[QTreeWidgetItem]:
        """Every item's row, in every group, shown or not."""
        for i in range(self.topLevelItemCount()):
            header = self.topLevelItem(i)
            assert header is not None
            for j in range(header.childCount()):
                child = header.child(j)
                assert child is not None
                yield child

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
        self.explain_empty(self.empty_text)  # its rows may all be hidden now, or shown again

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

    def selected_by_source(self) -> tuple[list[ItemId], list[ItemId]]:
        """The items ``selected_items`` gives, in two: those manufactured, and the ingredients bought, these
        as the table lists them."""
        selected = self.selected_items()
        manufactured = [item for item in selected if item not in self.bought]
        chosen = set(selected)  # they may be thousands
        return manufactured, [item for item in self.listed_bought() if item in chosen]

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
                    rows.append((child.text(NAME)[1:-1], child.text(LEVEL), child.text(PRICE)))
        return rows
