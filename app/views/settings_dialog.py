"""The window's settings: the freshness thresholds, the game language's blacklist, where
notifications go and the sale tax, in one dialog.

The rules are in ``app/controllers/settings.py``. Nothing is saved until Save; Restore defaults puts
config.yaml's thresholds and blacklist, and the game's
sale tax, in the fields, also saved only with Save. A test
notification can be sent before saving, to the topic typed.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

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

from ..controllers.settings import (
    THRESHOLD_LABELS,
    SettingRefused,
    blacklisted_name,
    default_blacklist,
    new_topic,
    notification_settings,
)
from ..controllers.window_update import Bridge
from ..models.config import (
    API_COOLDOWN_HOURS,
    BLACKLIST_MARKETS,
    DEFAULT_NTFY_SERVER,
    SALE_TAX_MAX,
    SALE_TAX_MIN,
    THRESHOLD_MAX_HOURS,
    THRESHOLD_MIN_HOURS,
    Blacklists,
    Config,
    NotificationSettings,
    Thresholds,
)
from ..models.dofus_types import market_label
from ..models.game_items import GameItems
from ..models.i18n import _
from ..models.languages import LANGUAGES
from ..models.names import name_order
from ..models.pricing import SALE_TAX_PERCENT
from ..services.notifier import send_notification

# The dialog's tabs, for the menu entry that opens it on one
THRESHOLDS_TAB, BLACKLIST_TAB, NOTIFICATIONS_TAB, SALE_TAX_TAB = 0, 1, 2, 3

Starter = Callable[[Callable[[], None]], None]  # runs the test notification's sending


def _in_background(work: Callable[[], None]) -> None:
    """Send in a background thread, so a slow server does not freeze the dialog."""
    threading.Thread(target=work, name="test-notification", daemon=True).start()


class SettingsDialog(QDialog):
    """The freshness thresholds, the blacklist, the notifications and the sale tax. ``thresholds``,
    ``blacklist``, ``notifications`` and ``sale_tax_percent`` are what the player chose, read once the
    dialog is accepted; it is not accepted while the topic or the server is refused."""

    def __init__(
        self,
        config: Config,
        catalogue: GameItems,
        *,
        tab: int = THRESHOLDS_TAB,
        start: Starter = _in_background,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._start = start
        self._bridge = Bridge()
        self._config = config
        self._catalogue = catalogue
        self._names = {market: list(getattr(config.blacklist, market)) for market in BLACKLIST_MARKETS}
        self.setWindowTitle(_("Settings"))
        self.tabs = QTabWidget()
        self.tabs.addTab(self._thresholds_tab(config.thresholds), _("Freshness thresholds"))
        self.tabs.addTab(self._blacklist_tab(), _("Blacklist"))
        self.tabs.addTab(self._notifications_tab(), _("Notifications"))
        self.tabs.addTab(self._sale_tax_tab(config.sale_tax_percent), _("Sale tax"))
        self.tabs.setCurrentIndex(tab)
        self.buttons = QDialogButtonBox()
        self.save = self.buttons.addButton(_("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(_("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        restore = self.buttons.addButton(_("Restore defaults"), QDialogButtonBox.ButtonRole.ResetRole)
        restore.setToolTip(
            _("The thresholds and this game language's blacklist of config/config.yaml, and the game's sale tax")
        )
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
            ).format(language=LANGUAGES[self._config.game_language])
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

    # ---- the notifications
    def _notifications_tab(self) -> QWidget:
        """The ntfy topic and server, a topic made up, and a test notification. When local.yaml
        names a topic it wins: its values are shown, and changed there only."""
        tab = QWidget()
        local = self._config.local_notifications
        shown = self._config.notifications
        about = QLabel(
            _(
                "A long update notifies your phone through the ntfy app: subscribe there to the topic below. "
                "Whoever knows the topic can read the notifications, so it should be hard to guess. "
                "With an empty topic, nothing is sent."
            )
        )
        about.setWordWrap(True)
        self.topic = QLineEdit(shown.topic if shown else "")
        self.server = QLineEdit(shown.server if shown and shown.server != DEFAULT_NTFY_SERVER else "")
        self.server.setPlaceholderText(DEFAULT_NTFY_SERVER)
        self.generate_button = QPushButton(_("Generate topic"))
        self.generate_button.clicked.connect(lambda: self.topic.setText(new_topic()))
        self.test_button = QPushButton(_("Send test notification"))
        self.test_button.clicked.connect(self.send_test)
        self.outcome = QLabel()
        self.outcome.setWordWrap(True)
        form = QFormLayout()
        form.addRow(_("Topic"), self.topic)
        form.addRow(_("Server (optional)"), self.server)
        buttons = QHBoxLayout()
        buttons.addWidget(self.generate_button)
        buttons.addWidget(self.test_button)
        buttons.addStretch()
        layout = QVBoxLayout(tab)
        layout.addWidget(about)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.outcome)
        layout.addStretch()
        if local is not None:
            self.topic.setReadOnly(True)
            self.server.setReadOnly(True)
            self.generate_button.setEnabled(False)
            note = QLabel(_("config/local.yaml names a topic: it is the one used, and it is changed there."))
            note.setWordWrap(True)
            layout.insertWidget(1, note)
        return tab

    def _typed_notifications(self) -> NotificationSettings | None:
        """Where the fields say notifications go; raises ``SettingRefused`` for what ntfy cannot take."""
        return notification_settings(self.topic.text(), self.server.text())

    @property
    def notifications(self) -> NotificationSettings | None:
        """The window's own settings in the fields; with local.yaml's shown, the ones saved before."""
        if self._config.local_notifications is not None:
            return self._config.window_notifications
        return self._typed_notifications()

    def send_test(self) -> None:
        """Send one notification to the topic in the fields, saved or not, and say how it went."""
        try:
            settings = self._config.local_notifications or self._typed_notifications()
        except SettingRefused as refused:
            self.outcome.setText(str(refused))
            return
        if settings is None:
            self.outcome.setText(_("Enter or generate a topic first."))
            return
        self.test_button.setEnabled(False)
        self.outcome.setText(_("Sending…"))
        message = _("This is a test: the program's notifications arrive like this one.")

        def send() -> None:
            sent = send_notification(settings=settings, title="Dofus Profits", message=message)
            self._bridge.post(self._test_sent, sent)

        self._start(send)

    def _test_sent(self, sent: bool) -> None:
        """Say whether the server took the test notification."""
        self.test_button.setEnabled(True)
        if sent:
            self.outcome.setText(_("Sent. It should arrive on your phone."))
        else:
            self.outcome.setText(_("It could not be sent; check the server and the internet connection."))

    # ---- the sale tax
    def _sale_tax_tab(self, percent: int) -> QWidget:
        """The market's tax on a sale, which the profits are computed with."""
        tab = QWidget()
        form = QFormLayout(tab)
        self.tax_box = QSpinBox()
        self.tax_box.setRange(SALE_TAX_MIN, SALE_TAX_MAX)
        # TRANSLATORS: what follows the number in the sale tax's box; French puts a space before it
        self.tax_box.setSuffix(_("%"))
        self.tax_box.setValue(percent)
        form.addRow(_("Tax on the sell price"), self.tax_box)
        note = QLabel(
            _(
                "Taken off the sell price, rounded up to a whole kama, when profit and ROI are worked out. "
                "The game's tax is {percent}%."
            ).format(percent=SALE_TAX_PERCENT)
        )
        note.setWordWrap(True)
        form.addRow(note)
        return tab

    @property
    def sale_tax_percent(self) -> int:
        """The sale tax in the field."""
        return self.tax_box.value()

    # ---- every tab
    def accept(self) -> None:
        """Save: refused, with the reason shown in its tab, while the notifications' fields are wrong."""
        try:
            self.notifications  # noqa: B018 (read to check it)
        except SettingRefused as refused:
            self.tabs.setCurrentIndex(NOTIFICATIONS_TAB)
            self.outcome.setText(str(refused))
            return
        super().accept()

    def restore_defaults(self) -> None:
        """Put config.yaml's thresholds, this game language's blacklist and the game's sale tax in the
        fields; saved only with Save."""
        self.tax_box.setValue(SALE_TAX_PERCENT)
        for key, box in self.hours.items():
            box.setValue(getattr(self._config.default_thresholds, key))
        defaults = default_blacklist(self._config)
        self._names = {market: list(getattr(defaults, market)) for market in BLACKLIST_MARKETS}
        self._show_names()
