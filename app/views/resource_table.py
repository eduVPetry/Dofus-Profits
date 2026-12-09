"""The window's resources table: every resource of the server with its buy price.

Sorted by the headers, as the items: by name from A, or by price from the cheapest (the terminal's
two orders); the same header again turns it around, unknown prices still last. Each row keeps the
resource's id, which says which item it is when two have the same name.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ..models.dofus_types import ItemId
from ..models.names import normalize_name
from ..models.profession import Profession
from .render import format_price

RESOURCE_NAME, RESOURCE_PRICE = range(2)  # the columns


class ResourceTable(QTreeWidget):
    """The resources and their buy prices, in the order the headers chose."""

    def __init__(self) -> None:
        super().__init__()
        self._column = RESOURCE_NAME
        self._turned = False
        self.setHeaderLabels([self.tr("Recurso"), self.tr("Preço de compra")])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        header = self.header()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setStretchLastSection(False)  # the price next to its name, not at the far edge

    def choose_column(self, column: int) -> None:
        """A header clicked: its order, from A or the cheapest; the same header again: the other way round.
        The table shows it when it is filled again."""
        self._turned = column == self._column and not self._turned
        self._column = column

    def turned_around(self) -> bool:
        """True when the resources are listed the other way round (a header clicked again)."""
        return self._turned

    def fill(self, data: Profession | None) -> None:
        """Show every resource of the server ``data`` is on, with its price, in the order chosen; empty
        without data. The resources selected stay selected."""
        kept = set(self.selected())
        self.clear()
        if data is None:
            return
        self.header().setSortIndicator(  # ascending: from A, or the cheapest first
            self._column,
            Qt.SortOrder.DescendingOrder if self._turned else Qt.SortOrder.AscendingOrder,
        )
        book = data.resources
        order = data.catalogue.order
        for item in book.listing(order, by_price=self._column == RESOURCE_PRICE, reverse=self._turned):
            row = QTreeWidgetItem(self, [data.label(item), format_price(book.price(item))])
            row.setData(RESOURCE_NAME, Qt.ItemDataRole.UserRole, item)
            row.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.setSelected(item in kept)  # shown again after prices change: the selection stays
        for column in range(self.columnCount()):
            self.resizeColumnToContents(column)

    def search(self, text: str) -> None:
        """Show only the resources whose name contains ``text``."""
        wanted = normalize_name(text)
        for i in range(self.topLevelItemCount()):
            row = self.topLevelItem(i)
            assert row is not None
            row.setHidden(wanted not in normalize_name(row.text(0)))

    def selected(self) -> list[ItemId]:
        """The resources selected and shown."""
        items = [
            row.data(RESOURCE_NAME, Qt.ItemDataRole.UserRole) for row in self.selectedItems() if not row.isHidden()
        ]
        return [item for item in items if isinstance(item, int)]

    def shown(self) -> list[tuple[str, str]]:
        """The rows, top to bottom: (name, price as shown)."""
        rows = []
        for i in range(self.topLevelItemCount()):
            row = self.topLevelItem(i)
            assert row is not None
            rows.append((row.text(0), row.text(1)))
        return rows
