"""One tab of the window: the items of one kind (``KIND_MARKETS``), ranked by ``Profession.ranking``.

The Equipment, Consumables and Resources tabs each choose their own profession, sort and level
range, and keep their own search and selection. A tab's profession box offers only the professions
that list items of its kind (``offer_professions``), with All professions when it lists several.
The Resources tab also lists the ingredients nobody manufactures, with their prices, unless Show only
manufacturable is ticked.

The window loads the data and ``PriceUpdates`` runs the updates; the tab holds the choices, ranks the
data with them (``show_ranking``) and says, through ``changed``, when it must be asked to again. It opens
the dialog that types the prices of what is selected in it (``open_price_dialog``), and says, through
``prices_saved``, when any was saved. Its buttons act on a selection, so they are on only when there is
one, and only while the window is idle (``set_idle``). ``choices`` and ``restore`` give and take what the
window remembers for the next run.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics, QShortcut, QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..controllers.loaded_professions import LoadedProfessions
from ..models.config import LEVEL_MAX, LEVEL_MIN, Config, TabChoices
from ..models.i18n import _
from ..models.names import name_order
from ..models.profession import Profession, Ranking
from ..models.professions import ALL_PROFESSIONS, profession_label
from ..models.ranking import SORTS, Sort, sort_named
from . import icons, theme
from .flow import FlowLayout
from .parts import destroyed_after, field_group, with_keys
from .price_dialogs import PriceDialog, ResourcePriceDialog
from .ranking_table import AGE_COLUMNS, PROFIT, SORT_COLUMNS, RankingTable
from .theme import set_tone

RESOURCES = "resources"  # the kind whose tab also lists the ingredients bought


class MarketTab(QWidget):
    """The widgets of one kind's tab, and the sort, levels and profession chosen in it."""

    changed = Signal()  # a choice changed what the tab lists: the window ranks again
    profession_changed = Signal()  # another profession chosen: the window gives the tab its data
    prices_saved = Signal()  # prices were typed and saved: the window ranks every tab again

    def __init__(self, kind: str, config: Config) -> None:
        super().__init__()
        self.kind = kind
        self._config = config
        self._idle = True  # no update or download runs
        self.data: Profession | None = None  # the profession chosen, as the window loaded it
        self.summary = ""  # what the status bar says of the tab's table, when it is shown
        self._make_widgets()
        self._lay_out()
        self.retranslate()
        self._connect()

    @property
    def buying(self) -> bool:
        """True for the Resources tab: it lists the ingredients bought too."""
        return self.kind == RESOURCES

    def _make_widgets(self) -> None:
        """The tab's widgets; their texts are set by ``retranslate``."""
        self.profession = QComboBox()
        # Named in the interface's language: the box follows a longer name after a change
        self.profession.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.sort = QComboBox()
        for sort in SORTS:
            if sort.id not in SORT_COLUMNS.values():
                self.sort.addItem("", sort.id)
        self.sort.setCurrentIndex(-1)  # empty while the table is sorted by a column's header
        self._column = PROFIT  # the header clicked last; the tab opens sorted by profit, best on top
        self._turned = False  # chosen twice (a header or the box): the ranked items worst on top
        self._last_chosen = -1  # the box's entry chosen last, to know when it is chosen again
        self._box_labels: list[str] = []
        self._preferred: str | None = None  # the profession the player chose, offered or not for now
        self.sort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.first_level = _level_box(LEVEL_MIN)
        self.last_level = _level_box(LEVEL_MAX)
        self.user_level = _level_box(LEVEL_MAX)
        self.profession_label = QLabel()
        self.sort_label = QLabel()
        self.levels_label = QLabel()
        self.to_label = QLabel()
        self.user_level_label = QLabel()
        # Case, accents and punctuation do not count
        self.item_search = QLineEdit()
        self.item_search.setClearButtonEnabled(True)
        self._search_icon = self.item_search.addAction(icons.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        # Every item, priced or not, unless the player hides them
        self.every_item = QCheckBox()
        self.every_item.setChecked(True)
        self.only_manufacturable = QCheckBox()  # the Resources tab only: hides the ingredients bought
        self.only_manufacturable.setVisible(self.buying)
        self.edit_prices = QPushButton()
        self.edit_prices.setEnabled(False)
        self.update_selected = QPushButton()
        self.table = RankingTable(buying=self.buying)
        self.set_fonts()
        self.set_icons()

    def set_fonts(self) -> None:
        """What follows the text's size: the table's font and the search field's width."""
        self.table.set_fonts()
        # The same in every tab, about 30 letters; measured with the text's font, which the field
        # itself may not have been handed yet
        self.item_search.setFixedWidth(QFontMetrics(theme.text_font()).averageCharWidth() * 32)

    def set_icons(self) -> None:
        """The icons, in the theme's colours and at the text's size."""
        self._search_icon.setIcon(icons.icon("search", theme.current().ink_muted))
        icons.put(self.edit_prices, "edit")
        icons.put(self.update_selected, "update")

    def _lay_out(self) -> None:
        """The choices, then what to do with what is listed, then the table. What does not fit in a
        row goes to the next line."""
        filters = FlowLayout()
        self._levels = field_group(self.levels_label, self.first_level, self.to_label, self.last_level)
        self._user_level = field_group(self.user_level_label, self.user_level)
        filters.addWidget(field_group(self.profession_label, self.profession))
        filters.addWidget(field_group(self.sort_label, self.sort))
        filters.addWidget(self._levels)
        filters.addWidget(self._user_level)
        listed = FlowLayout()
        for widget in (self.item_search, self.every_item, self.only_manufacturable):
            listed.addWidget(widget)
        choosing = QHBoxLayout()
        choosing.setSpacing(theme.NEAR)
        choosing.addLayout(listed, 1)
        choosing.addWidget(self.edit_prices, 0, Qt.AlignmentFlag.AlignTop)  # on the first line
        choosing.addWidget(self.update_selected, 0, Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, theme.APART, 0, 0)
        layout.setSpacing(theme.NEAR)
        layout.addLayout(filters)
        layout.addLayout(choosing)
        layout.addWidget(self.table, 1)

    def _connect(self) -> None:
        """Each choice ranks again, and what is selected has its prices typed; the window connects Update
        selected."""
        self.profession.currentIndexChanged.connect(self._profession_chosen)
        self.sort.currentIndexChanged.connect(self._box_changed)
        self.sort.activated.connect(self._box_chosen)
        self.table.header().sectionClicked.connect(self.sort_by_column)
        for box in (self.first_level, self.last_level, self.user_level):
            box.valueChanged.connect(self.changed)
        self.every_item.toggled.connect(self.changed)
        self.only_manufacturable.toggled.connect(self.changed)
        self.item_search.textChanged.connect(self.table.search)
        self.item_search.textChanged.connect(self._enable_for_selection)  # the search may hide a row selected
        self.table.itemSelectionChanged.connect(self._enable_for_selection)
        self.edit_prices.clicked.connect(self.open_price_dialog)
        self.table.itemDoubleClicked.connect(self.open_price_dialog)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            enter = QShortcut(key, self.table, self.open_price_dialog)
            enter.setContext(Qt.ShortcutContext.WidgetShortcut)

    def retranslate(self) -> None:
        """Every text of the tab in the interface's language."""
        self.profession_label.setText(_("Profession"))
        # Another language names them differently, so their order changes too
        self._fill_professions(_in_order(self._offered()), self.profession.currentData())
        self.sort_label.setText(_("Sort by"))
        self._box_labels = [_(sort_named(self.sort.itemData(i)).label) for i in range(self.sort.count())]
        self.sort.setToolTip(_("Other orders; to sort by a column, click its title"))
        self.offer_xp_sorts()
        self.levels_label.setText(_("Levels"))
        self.to_label.setText(_("to"))
        self.user_level_label.setText(_("Your level in the profession"))
        self.edit_prices.setText(_("Edit prices…"))
        self.item_search.setPlaceholderText(_("Search item or set"))
        self.item_search.setAccessibleName(_("Search item or set"))
        self.every_item.setText(_("Every item of the profession"))
        self.only_manufacturable.setText(_("Show only manufacturable"))
        self.only_manufacturable.setToolTip(_("Hides the ingredients nobody manufactures, which are bought"))
        self.update_selected.setText(_("Update selected"))
        self.update_selected.setShortcut("Ctrl+Shift+R")  # after the text, which takes the keys away
        if self.buying:
            self.edit_prices.setToolTip(
                _(
                    "The item's price and its ingredients' prices, or the price of the selected ingredients "
                    "(or double-click the row)"
                )
            )
            self.every_item.setToolTip(
                _("Also lists the items with a recipe and the profession's ingredients that have no price yet")
            )
            self.update_selected.setToolTip(
                _(
                    "Updates the prices of the selected items, of their ingredients and of the selected "
                    "ingredients; recent ones are kept"
                )
            )
        else:
            self.edit_prices.setToolTip(_("The item's price and its ingredients' prices (or double-click the item)"))
            self.every_item.setToolTip(_("Also lists the items with a recipe that have no price yet"))
            self.update_selected.setToolTip(
                _("Updates the prices of the selected items and of their ingredients; recent ones are kept")
            )
        self.update_selected.setToolTip(with_keys(self.update_selected.toolTip(), self.update_selected))
        self.table.retranslate()
        self.show_sort_arrow()  # the box's entries, one of them maybe marked as turned around

    def locked_widgets(self) -> tuple[QWidget, ...]:
        """The choices locked while an update runs: they read the prices it is writing."""
        return (
            self.profession,
            self.sort,
            self.first_level,
            self.last_level,
            self.user_level,
            self.every_item,
            self.only_manufacturable,
        )

    def start_search(self) -> None:
        """Put the cursor in the search, on what it has, to be typed over (Ctrl+F)."""
        self.item_search.setFocus()
        self.item_search.selectAll()

    # ---- the professions
    def offer_professions(self, professions: Sequence[str], *, every: bool) -> None:
        """Offer ``professions`` (those listing items of the tab's kind) in alphabetical order, and
        All professions with ``every``. The profession chosen stays chosen when it is still offered;
        else the first is."""
        chosen = self.profession.currentData()
        offered = _in_order([*professions, *([ALL_PROFESSIONS] if every else [])])
        if self._preferred in offered:
            chosen = self._preferred
        unchanged = chosen == self.profession.currentData()
        if unchanged and offered == self._offered():
            return
        self._fill_professions(offered, chosen)
        self.offer_xp_sorts()

    def _offered(self) -> list[str]:
        """The professions in the box, as they are listed."""
        return [self.profession.itemData(i) for i in range(self.profession.count())]

    def _fill_professions(self, offered: Sequence[str], chosen: str | None) -> None:
        """List ``offered`` under their names in the interface's language, with ``chosen`` chosen."""
        self.profession.blockSignals(True)  # the window gives the data once the box is filled
        self.profession.clear()
        for profession in offered:
            label = profession_label(profession)
            # The first letter only: capitalize() would lower German nouns ("alle Berufe")
            self.profession.addItem(label[:1].upper() + label[1:], profession)
        index = self.profession.findData(chosen) if chosen is not None else -1
        self.profession.setCurrentIndex(max(index, 0) if offered else -1)
        self.profession.blockSignals(False)

    def _profession_chosen(self) -> None:
        """Another profession: the XP sorts follow, and the window gives the tab its data."""
        self._preferred = self.profession.currentData()
        self.offer_xp_sorts()
        self.profession_changed.emit()

    # ---- what is remembered for the next run
    def choices(self) -> TabChoices:
        """The profession, sort and levels chosen. A profession not offered for now is kept."""
        return TabChoices(
            profession=self._preferred or self.profession.currentData(),
            sort=self.chosen_sort().id,
            turned=self._turned,
            first_level=self.first_level.value(),
            last_level=self.last_level.value(),
            user_level=self.user_level.value(),
        )

    def restore(self, choices: TabChoices) -> None:
        """Put back what ``choices`` gave. Called before the professions are offered: the profession
        is chosen once it is."""
        self._preferred = choices.profession
        for box, level in (
            (self.first_level, choices.first_level),
            (self.last_level, choices.last_level),
            (self.user_level, choices.user_level),
        ):
            box.setValue(level)
        columns = {sort: column for column, sort in SORT_COLUMNS.items()}
        self.sort.blockSignals(True)
        if choices.sort in columns:
            self._column = columns[choices.sort]
            self.sort.setCurrentIndex(-1)
        else:
            self.sort.setCurrentIndex(self.sort.findData(choices.sort))
        self.sort.blockSignals(False)
        self._last_chosen = self.sort.currentIndex()  # chosen again, it turns around
        self._turned = choices.turned

    # ---- the sort
    def chosen_sort(self) -> Sort:
        """The sort in use: the header clicked, or the box's entry."""
        return sort_named(SORT_COLUMNS[self._column] if self._by_column() else self.sort.currentData())

    def _by_column(self) -> bool:
        """True when a column's header chose the sort (the box then shows nothing)."""
        return self.sort.currentIndex() < 0

    def sort_by_column(self, column: int) -> None:
        """A header clicked: its sort, best on top; the same header again: the other way round.
        A column without a sort keeps the order."""
        if column not in SORT_COLUMNS:
            self.show_sort_arrow()  # Qt moved the arrow on the click: put it back
            return
        by_column = self._by_column()
        turned = by_column and column == self._column and not self._turned
        self._column = column
        self._last_chosen = -1
        if not by_column:
            self.sort.blockSignals(True)  # ranked once, below
            self.sort.setCurrentIndex(-1)  # the box empty again
            self.sort.blockSignals(False)
        self._turned = turned
        self.changed.emit()

    def _box_changed(self) -> None:
        """Another sort in the box (or the box emptied by a header): best on top."""
        self._turned = False
        self.changed.emit()

    def _box_chosen(self, index: int) -> None:
        """The user chose an entry of the box; the one already chosen: the other way round, as a
        header clicked again. Qt says so only through ``activated``."""
        if index == self._last_chosen:
            self._turned = not self._turned
            self.changed.emit()
        self._last_chosen = index

    def turned_around(self) -> bool:
        """The ranked items worst on top: the header or the box's entry sorted by was chosen again."""
        return self._turned

    def show_sort_arrow(self) -> None:
        """The arrow on the header sorted by, pointing up when the lowest is on top; none for the sorts
        of the box. The box, empty while a header sorts, names the header instead."""
        header = self.table.header()
        for i, label in enumerate(self._box_labels):  # a box's sort has no arrow: its text says it
            turned = i == self.sort.currentIndex() and self._turned
            self.sort.setItemText(i, label + _(" (reversed)") if turned else label)
        title = self.table.headerItem().text(self._column)
        if self._column in AGE_COLUMNS:  # both are titled Age: say which
            title = _(sort_named(SORT_COLUMNS[self._column]).label)
        self.sort.setPlaceholderText(title + _(" (reversed)") if self._turned else title)
        if not self._by_column():
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
            return
        # The best first: the numbers go up down the ranking when the lowest is best, unless turned
        ascending = (not self.chosen_sort().highest_first) != self.turned_around()
        header.setSortIndicator(
            self._column, Qt.SortOrder.AscendingOrder if ascending else Qt.SortOrder.DescendingOrder
        )

    def offer_xp_sorts(self) -> None:
        """The XP sorts on, but off with All professions: they need the player's level in one
        profession. One chosen then gives way to the ranking by profit, as the tab opens."""
        every = self.profession.currentData() == ALL_PROFESSIONS
        model = self.sort.model()
        assert isinstance(model, QStandardItemModel)  # a QComboBox's own model
        why = _("Needs your level in one profession: choose a single profession")
        for i in range(self.sort.count()):
            if sort_named(self.sort.itemData(i)).uses_xp:
                entry = model.item(i)
                entry.setEnabled(not every)
                entry.setToolTip(why if every else "")
        if every and not self._by_column() and self.chosen_sort().uses_xp:
            self._column = PROFIT
            self.sort.setCurrentIndex(-1)

    def show_level_choices(self) -> None:
        """The level range, or with an XP sort the player's level; the range in red when backwards."""
        uses_xp = self.chosen_sort().uses_xp
        self._levels.setVisible(not uses_xp)
        self._user_level.setVisible(uses_xp)
        backwards = self.chosen_levels() is None and not uses_xp
        for box in (self.first_level, self.last_level):
            set_tone(box, "loss" if backwards else None)

    # ---- the levels
    def chosen_levels(self) -> tuple[int, int] | None:
        """The range chosen, or None when it is backwards."""
        first, last = self.first_level.value(), self.last_level.value()
        return (first, last) if first <= last else None

    def update_levels(self, xp_level_window: int) -> tuple[int, int] | None:
        """The levels an update covers: the range chosen, or with an XP sort the items within reach
        of the player's level (``xp_level_window`` levels below it). None when the range is backwards."""
        if self.chosen_sort().uses_xp:
            user = self.user_level.value()
            return max(LEVEL_MIN, user - xp_level_window), user
        return self.chosen_levels()

    def lists_bought(self) -> bool:
        """True when the tab lists the ingredients bought: the Resources tab, unless Show only manufacturable is ticked."""
        return self.buying and not self.only_manufacturable.isChecked()

    def update_tip(self) -> str:
        """What Update prices updates while this tab is shown."""
        if self.buying:
            return _(
                "Updates the prices of the profession's items at the chosen levels, of their ingredients and of "
                "the ingredients listed; recent ones are kept"
            )
        return _("Updates the prices of the profession's items at the chosen levels, and of their ingredients")

    # ---- what is selected
    def set_idle(self, idle: bool) -> None:
        """While an update or a download runs (not ``idle``), nothing acts on what is selected."""
        self._idle = idle
        self._enable_for_selection()

    def _enable_for_selection(self) -> None:
        """Enable the buttons that act on a selection, only when there is one and the window is idle."""
        enabled = self._idle and bool(self.table.selected_items())
        self.edit_prices.setEnabled(enabled)
        self.update_selected.setEnabled(enabled)

    def open_price_dialog(self) -> None:
        """Type the selected item's prices, or the prices of the ingredients bought selected."""
        data, item = self.data, self.table.selected_item()
        if data is None or not self._idle:
            return
        _manufactured, bought = self.table.selected_by_source()
        language, window = self._config.game_language, self.window()
        dialog: PriceDialog | ResourcePriceDialog
        if item is not None and item not in self.table.bought:
            dialog = PriceDialog(data, item, game_language=language, parent=window)
        elif bought:
            dialog = ResourcePriceDialog(data, bought, game_language=language, parent=window)
        else:
            return
        with destroyed_after(dialog):
            dialog.exec()
            saved = bool(dialog.saved)
        if saved:
            self.prices_saved.emit()

    # ---- the ranking
    def show_ranking(self, loaded: LoadedProfessions) -> None:
        """Rank the tab's items with the choices made in it, show them, and say in ``summary`` what is
        listed, or why nothing is. ``loaded``: every profession read, of which ``data`` is the one
        chosen."""
        self.show_sort_arrow()
        self.show_level_choices()
        self.table.clear_keeping_selection()
        self.table.explain_empty("")
        self.summary = self._fill(loaded)
        self._enable_for_selection()  # a row selected may be gone, or hidden by the search

    def _fill(self, loaded: LoadedProfessions) -> str:
        """Fill the table, emptied before; returns the tab's ``summary``."""
        if self.data is None:
            none_offered = loaded.by_name and self.profession.count() == 0
            return _("None of the professions in config/config.yaml has items of this kind.") if none_offered else ""
        sort, levels = self.chosen_sort(), self.chosen_levels()
        if levels is None and not sort.uses_xp:
            return _("Invalid level range: the first level must be lower than or equal to the last.")
        ranking = self._ranking(self.data, loaded)
        thresholds = self._config.thresholds
        self.table.fill(
            ranking,
            turned=self.turned_around(),
            old_after=(thresholds.item_update_hours, thresholds.resource_update_hours),
        )
        self.table.search(self.item_search.text())
        summary = _("Ranked: {0} · Incomplete calculation: {1} · Unknown level: {2}").format(
            len(ranking.ranked), len(ranking.incomplete), len(ranking.unknown_level)
        )
        if ranking.bought:
            summary += " · " + _("Ingredients bought: {0}").format(len(ranking.bought))
        return summary

    def _ranking(self, data: Profession, loaded: LoadedProfessions) -> Ranking:
        """``data``'s items of the tab's kind, ranked with the choices made in it."""
        sort, every = self.chosen_sort(), self.every_item.isChecked()
        return data.ranking(
            sort,
            # The XP sorts take the player's level instead of the range
            levels=None if sort.uses_xp else self.chosen_levels(),
            user_level=self.user_level.value() if sort.uses_xp else None,
            every_recipe=every,
            kind=self.kind,
            bought=loaded.bought(data, every_item=every) if self.lists_bought() else (),
            turned=self.turned_around(),
        )

    def explain_empty(self, *, downloading: bool, load_error: str | None) -> None:
        """Say in the table why it lists nothing, while it does: a download is replacing the files
        (``downloading``), they could not be read (``load_error``), or the choices leave nothing."""
        if downloading:
            text = _("Updating the recipes from the API…")
        elif self.data is None:
            text = self.summary or load_error or ""
        elif self.table.topLevelItemCount():  # only the search can leave it empty
            text = _("Nothing matches the search.\nClear it to see every item again.")
        elif self.chosen_levels() is None and not self.chosen_sort().uses_xp:
            text = self.summary
        else:
            text = _("No item at these levels.\nChoose other levels, or another profession.")
            if not self.every_item.isChecked():
                text = _("No item here has a price yet.\nTick {every_item} to list them all.").format(
                    every_item=self.every_item.text()
                )
        self.table.explain_empty(text)


def _in_order(professions: Sequence[str]) -> list[str]:
    """``professions`` in alphabetical order of their names in the interface's language, All
    professions last."""
    return sorted(professions, key=lambda p: (p == ALL_PROFESSIONS, name_order(profession_label(p))))


def _level_box(value: int) -> QSpinBox:
    """A level field limited to the game's levels."""
    box = QSpinBox()
    box.setRange(LEVEL_MIN, LEVEL_MAX)
    box.setValue(value)
    return box
