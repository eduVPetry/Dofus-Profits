"""The window's settings: the freshness thresholds, the game language's blacklist, where
notifications go, the sale tax, the XP sorts' level window and the reading from the game, in one dialog.

The rules are in ``app/controllers/settings.py``. Nothing is saved until Save; Restore defaults puts
config.yaml's thresholds and blacklist, the game's sale tax and the program's own numbers and stop key in the
fields, also saved only with Save. A test
notification can be sent before saving, to the topic typed.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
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
    ABORT_KEYS,
    API_COOLDOWN_HOURS,
    BLACKLIST_MARKETS,
    DEFAULT_NTFY_SERVER,
    NOTIFY_AFTER_READS_MAX,
    NOTIFY_AFTER_READS_MIN,
    NOTIFY_BEST_ITEMS_MAX,
    NOTIFY_BEST_ITEMS_MIN,
    READING_WAIT_MAX,
    READING_WAIT_MIN,
    SALE_TAX_MAX,
    SALE_TAX_MIN,
    THRESHOLD_MAX_HOURS,
    THRESHOLD_MIN_HOURS,
    XP_WINDOW_MAX,
    XP_WINDOW_MIN,
    Blacklists,
    Config,
    NotificationOptions,
    NotificationSettings,
    ReadingOptions,
    Thresholds,
)
from ..models.dofus_types import market_label
from ..models.game_items import GameItems
from ..models.i18n import _
from ..models.languages import LANGUAGES
from ..models.names import name_order
from ..models.pricing import SALE_TAX_PERCENT
from ..models.ranking import XP_LEVEL_WINDOW
from ..services.notifier import send_notification

# The dialog's tabs, for the menu entry that opens it on one
THRESHOLDS_TAB, BLACKLIST_TAB, NOTIFICATIONS_TAB, SALE_TAX_TAB, XP_SORTS_TAB, READING_TAB = 0, 1, 2, 3, 4, 5

Starter = Callable[[Callable[[], None]], None]  # runs the test notification's sending


def _in_background(work: Callable[[], None]) -> None:
    """Send in a background thread, so a slow server does not freeze the dialog."""
    threading.Thread(target=work, name="test-notification", daemon=True).start()


class _Tab(QWidget):
    """A tab's page that asks for height only while it is the one shown, so the dialog is as tall as
    the tab shown, not as the tallest tab; it asks for its width always, so the dialog keeps the width
    every tab fits in. (The tabs ask the pages directly, whatever their size policy says.)"""

    def sizeHint(self) -> QSize:
        """Its size when shown; only its width when another tab is."""
        hint = super().sizeHint()
        return hint if not self.isHidden() else QSize(hint.width(), 0)

    def minimumSizeHint(self) -> QSize:
        """As ``sizeHint``, for the smallest size."""
        hint = super().minimumSizeHint()
        return hint if not self.isHidden() else QSize(hint.width(), 0)

    def heightForWidth(self, width: int) -> int:
        """The height its wrapped texts need at ``width`` when shown; none when another tab is."""
        return super().heightForWidth(width) if not self.isHidden() else 0


class SettingsDialog(QDialog):
    """The freshness thresholds, the blacklist, the notifications, the sale tax, the XP sorts' level window
    and the reading from the game. ``thresholds``, ``blacklist``, ``notifications``, ``sale_tax_percent``, ``xp_level_window``,
    ``notification_options`` and ``reading_options`` are what the player chose, read once the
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
        self.tabs.setUsesScrollButtons(False)  # every tab's name in sight: the dialog is as wide as they need
        self.tabs.addTab(self._thresholds_tab(config.thresholds), _("Freshness thresholds"))
        self.tabs.addTab(self._blacklist_tab(), _("Blacklist"))
        self.tabs.addTab(self._notifications_tab(), _("Notifications"))
        self.tabs.addTab(self._sale_tax_tab(config.sale_tax_percent), _("Sale tax"))
        self.tabs.addTab(self._xp_sorts_tab(config.xp_level_window), _("XP sorts"))
        self.tabs.addTab(self._reading_tab(config.reading_options), _("Reading from the game"))
        self.tabs.setCurrentIndex(tab)
        self.tabs.currentChanged.connect(self._fit_tab)
        self.buttons = QDialogButtonBox()
        self.save = self.buttons.addButton(_("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(_("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        restore = self.buttons.addButton(_("Restore defaults"), QDialogButtonBox.ButtonRole.ResetRole)
        restore.setToolTip(
            _(
                "The thresholds and this game language's blacklist of config/config.yaml, the game's sale tax, "
                "the level window of {levels} levels and the program's notification numbers, stop key and waits"
            ).format(levels=XP_LEVEL_WINDOW)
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

    def _fit_tab(self) -> None:
        """Another tab shown: the dialog takes its height, and keeps the width of the widest tab."""
        for page in self.findChildren(_Tab):
            page.updateGeometry()  # shown or hidden now: each asks for another height
        # The dialog's layout keeps the tabs' last height until Qt gets round to asking them again:
        # ask now, or the dialog takes the height of the tab shown before
        self.tabs.updateGeometry()
        if self.isVisible():
            self.adjustSize()

    # ---- the thresholds
    def _thresholds_tab(self, thresholds: Thresholds) -> QWidget:
        """A field per threshold, each limited to what may be saved."""
        tab = _Tab()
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
        tab = _Tab()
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
        tab = _Tab()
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
        layout.addLayout(self._notification_options_form(self._config.notification_options))
        layout.addStretch()
        if local is not None:
            self.topic.setReadOnly(True)
            self.server.setReadOnly(True)
            self.generate_button.setEnabled(False)
            note = QLabel(_("config/local.yaml names a topic: it is the one used, and it is changed there."))
            note.setWordWrap(True)
            layout.insertWidget(1, note)
        return tab

    def _notification_options_form(self, options: NotificationOptions) -> QFormLayout:
        """When a price update notifies, and how many items its last notification names. Changed here
        even when local.yaml names the topic."""
        form = QFormLayout()
        self.after_reads_box = QSpinBox()
        self.after_reads_box.setRange(NOTIFY_AFTER_READS_MIN, NOTIFY_AFTER_READS_MAX)
        self.after_reads_box.setValue(options.after_reads)
        form.addRow(_("Notify after reading more prices in a market than"), self.after_reads_box)
        self.best_items_box = QSpinBox()
        self.best_items_box.setRange(NOTIFY_BEST_ITEMS_MIN, NOTIFY_BEST_ITEMS_MAX)
        self.best_items_box.setValue(options.best_items)
        form.addRow(_("Most profitable items named when an update finishes"), self.best_items_box)
        return form

    @property
    def notification_options(self) -> NotificationOptions:
        """The notifications' numbers in the fields."""
        return NotificationOptions(self.after_reads_box.value(), self.best_items_box.value())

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
        tab = _Tab()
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

    # ---- the XP sorts
    def _xp_sorts_tab(self, window: int) -> QWidget:
        """How far below the player's level the XP sorts reach."""
        tab = _Tab()
        form = QFormLayout(tab)
        self.window_box = QSpinBox()
        self.window_box.setRange(XP_WINDOW_MIN, XP_WINDOW_MAX)
        self.window_box.setValue(window)
        form.addRow(_("Levels below yours"), self.window_box)
        note = QLabel(
            _(
                "The XP sorts list, and update the prices of, the items from your level in the profession "
                "down to this many levels below it. The default is {levels}."
            ).format(levels=XP_LEVEL_WINDOW)
        )
        note.setWordWrap(True)
        form.addRow(note)
        return tab

    @property
    def xp_level_window(self) -> int:
        """The level window in the field."""
        return self.window_box.value()

    # ---- the reading from the game
    def _reading_tab(self, options: ReadingOptions) -> QWidget:
        """The key that stops the reading, and how long it waits for the game."""
        tab = _Tab()
        form = QFormLayout(tab)
        self.abort_key_box = QComboBox()
        self.abort_key_box.addItems(ABORT_KEYS)
        self.abort_key_box.setCurrentText(options.abort_key)
        form.addRow(_("Key that stops the reading"), self.abort_key_box)
        self.search_wait_box, self.panel_wait_box = QSpinBox(), QSpinBox()
        for box, seconds, label in (
            (self.search_wait_box, options.search_wait_seconds, _("Longest wait for the search results")),
            (self.panel_wait_box, options.panel_wait_seconds, _("Longest wait for an item's price window")),
        ):
            box.setRange(READING_WAIT_MIN, READING_WAIT_MAX)
            box.setSuffix(" s")
            box.setValue(seconds)
            form.addRow(label, box)
        note = QLabel(
            _(
                "Choose a key the game and the desktop do not use. Raise the waits on a slow computer or "
                "connection, when items that exist are reported as not found."
            )
        )
        note.setWordWrap(True)
        form.addRow(note)
        return tab

    @property
    def reading_options(self) -> ReadingOptions:
        """The stop key and the waits in the fields."""
        return ReadingOptions(
            self.abort_key_box.currentText(), self.search_wait_box.value(), self.panel_wait_box.value()
        )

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
        """Put config.yaml's thresholds, this game language's blacklist, the game's sale tax, the default
        level window, notification numbers, stop key and waits in the fields; saved only with Save."""
        reading = ReadingOptions()
        self.abort_key_box.setCurrentText(reading.abort_key)
        self.search_wait_box.setValue(reading.search_wait_seconds)
        self.panel_wait_box.setValue(reading.panel_wait_seconds)
        self.tax_box.setValue(SALE_TAX_PERCENT)
        self.window_box.setValue(XP_LEVEL_WINDOW)
        options = NotificationOptions()
        self.after_reads_box.setValue(options.after_reads)
        self.best_items_box.setValue(options.best_items)
        for key, box in self.hours.items():
            box.setValue(getattr(self._config.default_thresholds, key))
        defaults = default_blacklist(self._config)
        self._names = {market: list(getattr(defaults, market)) for market in BLACKLIST_MARKETS}
        self._show_names()
