"""The window's resources table: every resource of the server with its level and buy price.

Sorted by the headers, as the items: by name from A, or by price from the cheapest (the terminal's
two orders), or by level from the highest, as the items' Nível header; the same header again turns
it around, unknown prices and levels still last. Each row keeps the resource's id, which says which
item it is when two have the same name. Names are shown in brackets, as the terminal shows them.
"""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ..models.dofus_types import ItemId
from ..models.i18n import _
from ..models.names import normalize_name
from ..models.profession import Profession
from .render import UNKNOWN, bracketed, format_price

RESOURCE_NAME, RESOURCE_LEVEL, RESOURCE_PRICE = range(3)  # the columns


class ResourceTable(QTreeWidget):
    """The resources with their levels and buy prices, in the order the headers chose."""

    def __init__(self) -> None:
        super().__init__()
        self._column = RESOURCE_NAME
        self._turned = False
        self.retranslate()
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        header = self.header()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setStretchLastSection(False)  # the price next to its name, not at the far edge

    def retranslate(self) -> None:
        """The headers in the interface's language; the rows are, once the table is filled again."""
        self.setHeaderLabels([_("Recurso"), _("Nível"), _("Preço de compra")])

    def choose_column(self, column: int) -> None:
        """A header clicked: its order, from A, the cheapest or the highest level; the same header
        again: the other way round. The table shows it when it is filled again."""
        self._turned = column == self._column and not self._turned
        self._column = column

    def turned_around(self) -> bool:
        """True when the resources are listed the other way round (a header clicked again)."""
        return self._turned

    def fill(self, data: Profession | None, also: Iterable[ItemId] = ()) -> None:
        """Show every resource of the server ``data`` is on, and the resources ``also`` names (without
        a price yet), with their levels and prices, in the order chosen; empty without data. The
        resources selected stay selected."""
        kept = set(self.selected())
        self.clear()
        if data is None:
            return
        by_level = self._column == RESOURCE_LEVEL
        # The arrow points as the values go down the list: from A or the cheapest, or the highest level
        ascending = self._turned if by_level else not self._turned
        self.header().setSortIndicator(
            self._column, Qt.SortOrder.AscendingOrder if ascending else Qt.SortOrder.DescendingOrder
        )
        book, catalogue = data.resources, data.catalogue
        by_price = self._column == RESOURCE_PRICE
        listed = book.listing(catalogue.order, by_price=by_price, reverse=self._turned and not by_level, also=also)
        if by_level:  # from the alphabetical order: one level's resources from A
            listed = catalogue.by_level(listed, reverse=self._turned)
        for item in listed:
            level = data.level(item)
            cells = [
                bracketed(data.label(item)),
                _(UNKNOWN) if level is None else str(level),
                format_price(book.price(item)),
            ]
            row = QTreeWidgetItem(self, cells)
            row.setData(RESOURCE_NAME, Qt.ItemDataRole.UserRole, item)
            for column in (RESOURCE_LEVEL, RESOURCE_PRICE):
                row.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.setSelected(item in kept)  # shown again after prices change: the selection stays
        for column in range(self.columnCount()):
            self.resizeColumnToContents(column)

    def search(self, text: str) -> None:
        """Show only the resources whose name contains ``text`` (the brackets do not count)."""
        wanted = normalize_name(text)
        for i in range(self.topLevelItemCount()):
            row = self.topLevelItem(i)
            assert row is not None
            row.setHidden(wanted not in normalize_name(row.text(RESOURCE_NAME)))

    def selected(self) -> list[ItemId]:
        """The resources selected and shown, top to bottom (the price form lists them so)."""
        rows = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        items = [
            row.data(RESOURCE_NAME, Qt.ItemDataRole.UserRole)
            for row in rows
            if row is not None and row.isSelected() and not row.isHidden()
        ]
        return [item for item in items if isinstance(item, int)]

    def listed(self) -> list[ItemId]:
        """Every resource listed, top to bottom, whether the search shows it or not."""
        rows = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        items = [row.data(RESOURCE_NAME, Qt.ItemDataRole.UserRole) for row in rows if row is not None]
        return [item for item in items if isinstance(item, int)]

    def shown(self) -> list[tuple[str, str]]:
        """The rows, top to bottom: (name without its brackets, price as shown)."""
        rows = []
        for i in range(self.topLevelItemCount()):
            row = self.topLevelItem(i)
            assert row is not None
            rows.append((row.text(RESOURCE_NAME)[1:-1], row.text(RESOURCE_PRICE)))
        return rows

    def levels(self) -> list[str]:
        """The levels shown, top to bottom ("desconhecido" when unknown)."""
        rows = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        return [row.text(RESOURCE_LEVEL) for row in rows if row is not None]
