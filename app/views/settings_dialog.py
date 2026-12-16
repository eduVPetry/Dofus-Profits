"""The window's settings: the freshness thresholds, where notifications go, the sale tax, the XP sorts' level window and the reading from the game, in one dialog.

The rules are in ``app/controllers/settings.py``. Nothing is saved until Save; Restore defaults puts
config.yaml's thresholds, the game's sale tax and the program's own numbers and stop key in the
fields, also saved only with Save. A test
notification can be sent before saving, to the topic typed.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..controllers.settings import (
    THRESHOLD_LABELS,
    SettingRefused,
    new_topic,
    notification_settings,
)
from ..controllers.window_update import Bridge
from ..models.config import (
    ABORT_KEYS,
    API_COOLDOWN_HOURS,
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
    Config,
    NotificationOptions,
    NotificationSettings,
    ReadingOptions,
    Thresholds,
)
from ..models.i18n import _
from ..models.pricing import SALE_TAX_PERCENT
from ..models.ranking import XP_LEVEL_WINDOW
from ..services.notifier import send_notification
from . import theme
from .parts import dialog_layout, form_layout, make_primary, note
from .theme import set_tone

# The dialog's tabs, for the menu entry that opens it on one
THRESHOLDS_TAB, NOTIFICATIONS_TAB, SALE_TAX_TAB, XP_SORTS_TAB, READING_TAB = 0, 1, 2, 3, 4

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


def _form_of(tab: _Tab) -> QFormLayout:
    """A form that is all ``tab`` holds."""
    form = form_layout()
    form.setContentsMargins(0, theme.APART, 0, 0)
    tab.setLayout(form)
    return form


class SettingsDialog(QDialog):
    """The freshness thresholds, the notifications, the sale tax, the XP sorts' level window
    and the reading from the game. ``thresholds``, ``notifications``, ``sale_tax_percent``, ``xp_level_window``,
    ``notification_options`` and ``reading_options`` are what the player chose, read once the
    dialog is accepted; it is not accepted while the topic or the server is refused."""

    def __init__(
        self,
        config: Config,
        *,
        tab: int = THRESHOLDS_TAB,
        start: Starter = _in_background,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._start = start
        self._bridge = Bridge()
        self._config = config
        self.setWindowTitle(_("Settings"))
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(False)  # every tab's name in sight: the dialog is as wide as they need
        self.tabs.addTab(self._thresholds_tab(config.thresholds), _("Freshness thresholds"))
        self.tabs.addTab(self._notifications_tab(), _("Notifications"))
        self.tabs.addTab(self._sale_tax_tab(config.sale_tax_percent), _("Sale tax"))
        self.tabs.addTab(self._xp_sorts_tab(config.xp_level_window), _("XP sorts"))
        self.tabs.addTab(self._reading_tab(config.reading_options), _("Reading from the game"))
        self.tabs.setCurrentIndex(tab)
        self.tabs.currentChanged.connect(self._fit_tab)
        self.buttons = QDialogButtonBox()
        self.save = self.buttons.addButton(_("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        make_primary(self.save)
        self.buttons.addButton(_("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        restore = self.buttons.addButton(_("Restore defaults"), QDialogButtonBox.ButtonRole.ResetRole)
        restore.setToolTip(
            _(
                "The thresholds of config/config.yaml, the game's sale tax, "
                "the level window of {levels} levels and the program's notification numbers, stop key and waits"
            ).format(levels=XP_LEVEL_WINDOW)
        )
        restore.clicked.connect(self.restore_defaults)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = dialog_layout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.buttons)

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
        form = _form_of(tab)
        self.hours: dict[str, QSpinBox] = {}
        for key, low in THRESHOLD_MIN_HOURS.items():
            box = QSpinBox()
            box.setRange(low, THRESHOLD_MAX_HOURS)
            box.setSuffix(" h")
            box.setValue(getattr(thresholds, key))
            self.hours[key] = box
            form.addRow(_(THRESHOLD_LABELS[key]), box)
        explained = note(
            _(
                "A price older than its threshold is read again in the next update. The recipes come from a "
                "free API shared by every player: they are never downloaded more often than every {hours} hours."
            ).format(hours=API_COOLDOWN_HOURS)
        )
        form.addRow(explained)
        return tab

    @property
    def thresholds(self) -> Thresholds:
        """The thresholds in the fields."""
        return Thresholds(**{key: box.value() for key, box in self.hours.items()})

    # ---- the notifications
    def _notifications_tab(self) -> QWidget:
        """The ntfy topic and server, a topic made up, and a test notification. When local.yaml
        names a topic it wins: its values are shown, and changed there only."""
        tab = _Tab()
        local = self._config.local_notifications
        shown = self._config.notifications
        about = note(
            _(
                "A long update notifies your phone through the ntfy app: subscribe there to the topic below. "
                "Whoever knows the topic can read the notifications, so it should be hard to guess. "
                "With an empty topic, nothing is sent."
            )
        )
        self.topic = QLineEdit(shown.topic if shown else "")
        self.server = QLineEdit(shown.server if shown and shown.server != DEFAULT_NTFY_SERVER else "")
        self.server.setPlaceholderText(DEFAULT_NTFY_SERVER)
        self.generate_button = QPushButton(_("Generate topic"))
        self.generate_button.clicked.connect(lambda: self.topic.setText(new_topic()))
        self.test_button = QPushButton(_("Send test notification"))
        self.test_button.clicked.connect(self.send_test)
        self.outcome = QLabel()
        self.outcome.setWordWrap(True)
        self.outcome.hide()  # until there is something to say
        form = form_layout()
        form.addRow(_("Topic"), self.topic)
        form.addRow(_("Server (optional)"), self.server)
        buttons = QHBoxLayout()
        buttons.addWidget(self.generate_button)
        buttons.addWidget(self.test_button)
        buttons.addStretch()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, theme.APART, 0, 0)
        layout.setSpacing(theme.APART)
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
            explained = note(_("config/local.yaml names a topic: it is the one used, and it is changed there."))
            layout.insertWidget(1, explained)
        return tab

    def _notification_options_form(self, options: NotificationOptions) -> QFormLayout:
        """When a price update notifies, and how many items its last notification names. Changed here
        even when local.yaml names the topic."""
        form = form_layout()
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
            self._say(str(refused), "loss")
            return
        if settings is None:
            self._say(_("Enter or generate a topic first."), "loss")
            return
        self.test_button.setEnabled(False)
        self._say(_("Sending…"), None)
        message = _("This is a test: the program's notifications arrive like this one.")

        def send() -> None:
            sent = send_notification(settings=settings, title="Dofus Profits", message=message)
            self._bridge.post(self._test_sent, sent)

        self._start(send)

    def _test_sent(self, sent: bool) -> None:
        """Say whether the server took the test notification, unless the dialog was closed meanwhile."""
        if not shiboken6.isValid(self):  # the window destroys it when it closes
            return
        self.test_button.setEnabled(True)
        if sent:
            self._say(_("Sent. It should arrive on your phone."), "profit")
        else:
            self._say(_("It could not be sent; check the server and the internet connection."), "loss")

    def _say(self, text: str, tone: str | None) -> None:
        """Say how the test or the saving went, coloured as ``tone`` says (``theme.set_tone``)."""
        self.outcome.setText(text)
        set_tone(self.outcome, tone)
        self.outcome.show()
        self._fit_tab()

    # ---- the sale tax
    def _sale_tax_tab(self, percent: int) -> QWidget:
        """The market's tax on a sale, which the profits are computed with."""
        tab = _Tab()
        form = _form_of(tab)
        self.tax_box = QSpinBox()
        self.tax_box.setRange(SALE_TAX_MIN, SALE_TAX_MAX)
        # TRANSLATORS: what follows the number in the sale tax's box; French puts a space before it
        self.tax_box.setSuffix(_("%"))
        self.tax_box.setValue(percent)
        form.addRow(_("Sale tax"), self.tax_box)
        explained = note(
            _(
                "Taken off the price, rounded up to a whole kama, when profit and ROI are worked out. "
                "The game's tax is {percent}%."
            ).format(percent=SALE_TAX_PERCENT)
        )
        form.addRow(explained)
        return tab

    @property
    def sale_tax_percent(self) -> int:
        """The sale tax in the field."""
        return self.tax_box.value()

    # ---- the XP sorts
    def _xp_sorts_tab(self, window: int) -> QWidget:
        """How far below the player's level the XP sorts reach."""
        tab = _Tab()
        form = _form_of(tab)
        self.window_box = QSpinBox()
        self.window_box.setRange(XP_WINDOW_MIN, XP_WINDOW_MAX)
        self.window_box.setValue(window)
        form.addRow(_("Levels below yours"), self.window_box)
        explained = note(
            _(
                "The XP sorts list, and update the prices of, the items from your level in the profession "
                "down to this many levels below it. The default is {levels}."
            ).format(levels=XP_LEVEL_WINDOW)
        )
        form.addRow(explained)
        return tab

    @property
    def xp_level_window(self) -> int:
        """The level window in the field."""
        return self.window_box.value()

    # ---- the reading from the game
    def _reading_tab(self, options: ReadingOptions) -> QWidget:
        """The key that stops the reading, and how long it waits for the game."""
        tab = _Tab()
        form = _form_of(tab)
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
        explained = note(
            _(
                "Choose a key the game and the desktop do not use. Raise the waits on a slow computer or "
                "connection, when items that exist are reported as not found."
            )
        )
        form.addRow(explained)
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
            self._say(str(refused), "loss")
            return
        super().accept()

    def restore_defaults(self) -> None:
        """Put config.yaml's thresholds, the game's sale tax, the default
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
