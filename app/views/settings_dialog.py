"""The window's settings: the freshness thresholds and the game language's blacklist, in one dialog.

The terminal's Settings menu changes the same values (``app/views/terminal_settings.py``), through
the same rules (``app/controllers/settings.py``). Nothing is saved until Save; Restore defaults puts
config.yaml's values in the fields, also saved only with Save.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..controllers.settings import THRESHOLD_LABELS, SettingRefused, blacklisted_name, default_blacklist
from ..models.config import (
    API_COOLDOWN_HOURS,
    BLACKLIST_MARKETS,
    THRESHOLD_MAX_HOURS,
    THRESHOLD_MIN_HOURS,
    Blacklists,
    Config,
    Thresholds,
)
from ..models.dofus_types import market_label
from ..models.game_items import GameItems
from ..models.i18n import _
from ..models.languages import GAME_LANGUAGES
from ..models.names import name_order

# The dialog's tabs, for the menu entry that opens it on one
THRESHOLDS_TAB, BLACKLIST_TAB = 0, 1


class SettingsDialog(QDialog):
    """The freshness thresholds and the blacklist. ``thresholds`` and ``blacklist`` are what the player
    chose, read once the dialog is accepted."""

    def __init__(
        self, config: Config, catalogue: GameItems, *, tab: int = THRESHOLDS_TAB, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self._config = config
        self._catalogue = catalogue
        self._names = {market: list(getattr(config.blacklist, market)) for market in BLACKLIST_MARKETS}
        self.setWindowTitle(_("Settings"))
        self.tabs = QTabWidget()
        self.tabs.addTab(self._thresholds_tab(config.thresholds), _("Freshness thresholds"))
        self.tabs.addTab(self._blacklist_tab(), _("Blacklist"))
        self.tabs.setCurrentIndex(tab)
        self.buttons = QDialogButtonBox()
        self.save = self.buttons.addButton(_("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(_("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        restore = self.buttons.addButton(_("Restore defaults"), QDialogButtonBox.ButtonRole.ResetRole)
        restore.setToolTip(_("The thresholds and this game language's blacklist of config/config.yaml"))
        restore.clicked.connect(self.restore_defaults)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        # Enter in the name field adds the name: no button may take it and close the dialog
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.buttons)
        self._show_names()
        self.resize(560, 460)

    # ---- the thresholds
    def _thresholds_tab(self, thresholds: Thresholds) -> QWidget:
        """A field per threshold, each limited to what may be saved."""
        tab = QWidget()
        form = QFormLayout(tab)
        self.hours: dict[str, QSpinBox] = {}
        for key, low in THRESHOLD_MIN_HOURS.items():
            box = QSpinBox()
            box.setRange(low, THRESHOLD_MAX_HOURS)
            box.setSuffix(" h")
            box.setValue(getattr(thresholds, key))
            self.hours[key] = box
            form.addRow(_(THRESHOLD_LABELS[key]), box)
        note = QLabel(
            _(
                "A price older than its threshold is read again in the next update. The recipes come from a "
                "free API shared by every player: they are never downloaded more often than every {hours} hours."
            ).format(hours=API_COOLDOWN_HOURS)
        )
        note.setWordWrap(True)
        form.addRow(note)
        return tab

    @property
    def thresholds(self) -> Thresholds:
        """The thresholds in the fields."""
        return Thresholds(**{key: box.value() for key, box in self.hours.items()})

    # ---- the blacklist
    def _blacklist_tab(self) -> QWidget:
        """The names of the market chosen, a field to add one (the market's names offered as it is
        typed), and a button to remove the names selected."""
        tab = QWidget()
        about = QLabel(
            _(
                "The prices of these names are always typed, never read from the game: the market's search "
                "may open another item, or the name may be misread. The list is the game language's: {language}."
            ).format(language=GAME_LANGUAGES[self._config.game_language])
        )
        about.setWordWrap(True)
        self.market = QComboBox()
        for market in BLACKLIST_MARKETS:
            self.market.addItem(market_label(market).capitalize(), market)
        self.market.currentIndexChanged.connect(self._show_names)
        self.names = QListWidget()
        self.names.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText(_("Item name, as the game writes it"))
        self.new_name.returnPressed.connect(self.add_name)
        self.add_button = QPushButton(_("Add"))
        self.add_button.clicked.connect(self.add_name)
        self.remove_button = QPushButton(_("Remove selected"))
        self.remove_button.clicked.connect(self.remove_selected)
        self.names.itemSelectionChanged.connect(self._enable_remove)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        adding = QHBoxLayout()
        adding.addWidget(self.new_name, 1)
        adding.addWidget(self.add_button)
        adding.addWidget(self.remove_button)
        layout = QVBoxLayout(tab)
        layout.addWidget(about)
        layout.addWidget(self.market)
        layout.addWidget(self.names, 1)
        layout.addLayout(adding)
        layout.addWidget(self.problem)
        return tab

    def _chosen_market(self) -> str:
        """The market whose names are shown."""
        return str(self.market.currentData())

    def _show_names(self) -> None:
        """List the chosen market's names, and offer that market's names of the game as one is typed."""
        market = self._chosen_market()
        self.names.clear()
        self.names.addItems(sorted(self._names[market], key=name_order))
        offered = sorted(
            {self._catalogue.name(item) for item in self._catalogue if self._catalogue.market(item) == market},
            key=name_order,
        )
        completer = QCompleter(offered, self.new_name)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.new_name.setCompleter(completer)
        self.problem.clear()
        self._enable_remove()

    def _enable_remove(self) -> None:
        """Remove selected only with a name selected."""
        self.remove_button.setEnabled(bool(self.names.selectedItems()))

    def add_name(self) -> None:
        """Add the name typed to the chosen market's list, as the game writes it; say why when it is refused."""
        market = self._chosen_market()
        try:
            name = blacklisted_name(self._catalogue, market, self.new_name.text(), self._names[market])
        except SettingRefused as refused:
            self.problem.setText(str(refused))
            return
        self._names[market].append(name)
        self.new_name.clear()
        self._show_names()

    def remove_selected(self) -> None:
        """Take the selected names off the chosen market's list."""
        selected = {item.text() for item in self.names.selectedItems()}
        market = self._chosen_market()
        self._names[market] = [name for name in self._names[market] if name not in selected]
        self._show_names()

    @property
    def blacklist(self) -> Blacklists:
        """The names in the lists, every market's."""
        return Blacklists(*(list(self._names[market]) for market in BLACKLIST_MARKETS))

    # ---- both
    def restore_defaults(self) -> None:
        """Put config.yaml's thresholds and this game language's blacklist in the fields; saved only with Save."""
        for key, box in self.hours.items():
            box.setValue(getattr(self._config.default_thresholds, key))
        defaults = default_blacklist(self._config)
        self._names = {market: list(getattr(defaults, market)) for market in BLACKLIST_MARKETS}
        self._show_names()
