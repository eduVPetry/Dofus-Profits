"""The server chosen, on the band at the top of the window, and the buttons that add one to the list or
remove it."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QToolButton, QWidget

from ..controllers.servers import add_server, remove_server, server_prices_dir
from ..models.config import Config
from ..models.i18n import _
from ..models.io_utils import DataFileError
from ..models.servers import ServerRefused, server_label
from . import icons, theme
from .parts import destroyed_after, name_button
from .questions import ServerNameDialog, confirm


class ServerChoice(QObject):
    """The player's servers, one of them chosen (``chosen``), and the ``widgets`` that show them, for the
    band to place. A change of the list is saved for the next runs (state.yaml). The texts are set by
    ``retranslate``."""

    changed = Signal()  # another server chosen: the window reads its prices
    said = Signal(str)  # what was done, for the status bar
    failed = Signal(str)  # what went wrong, for the status bar

    def __init__(self, config: Config) -> None:
        super().__init__()
        self._config = config
        self._typed = ""  # the name refused, to be corrected rather than typed again
        self.server = QComboBox()
        for server in config.servers:
            self.server.addItem(server_label(server), server)
        self.server.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)  # a longer name added
        self.add = QToolButton()
        self.remove = QToolButton()
        self.label = QLabel()
        self.label.setObjectName("server")
        self.label.setBuddy(self.server)
        self.widgets: tuple[QWidget, ...] = (self.label, self.server, self.add, self.remove)
        self.set_icons()
        self.server.currentIndexChanged.connect(lambda _index: self.changed.emit())
        self.add.clicked.connect(self.choose_new_server)
        self.remove.clicked.connect(self.remove_chosen_server)

    @property
    def chosen(self) -> str | None:
        """The server chosen; None when the list is empty."""
        server: str | None = self.server.currentData()
        return server

    def locked_widgets(self) -> tuple[QWidget, ...]:
        """What is locked while an update runs: it writes the prices of the server chosen."""
        return self.server, self.add, self.remove

    def retranslate(self) -> None:
        """The texts in the interface's language."""
        self.label.setText(_("Server"))
        name_button(self.add, _("Add server"))
        name_button(self.remove, _("Remove the chosen server from the list; its prices are not deleted"))

    def set_icons(self) -> None:
        """The buttons' icons, in the theme's colours and at the text's size."""
        for button, name in ((self.add, "plus"), (self.remove, "minus")):
            icons.put(button, name, theme.current().band_ink)

    def choose_new_server(self) -> None:
        """Add a server: a name asked until one can be added, or none is given; the server added is
        chosen."""
        problem: str | None = None
        while True:
            text = self.ask_server_name(problem)
            if text is None or not text.strip():
                return
            try:
                name = add_server(self._config, text)
            except ServerRefused as refused:
                problem = str(refused)
                continue
            except DataFileError as error:
                self.failed.emit(_("The server list was not saved: {0}").format(error))
                return
            break
        self.server.addItem(server_label(name), name)
        self.server.setCurrentIndex(self.server.count() - 1)  # its prices, if it had some, are shown
        self.said.emit(_("Server {0} added.").format(server_label(name)))

    def remove_chosen_server(self) -> None:
        """Remove the server chosen: confirmed, taken off the list and saved; its prices are kept.
        Another server is then shown."""
        server = self.chosen
        if server is None:
            return
        if len(self._config.servers) <= 1:
            self.said.emit(_("The only server on the list cannot be removed."))
            return
        question = _(
            "Remove {0} from the list?\n\nIts prices are not deleted: they stay in {1}, and come back if "
            "it is added again."
        ).format(server_label(server), server_prices_dir(server))
        if not self.confirm_server_removal(question):
            return
        try:
            remove_server(self._config, server)
        except (ServerRefused, DataFileError) as error:
            self.failed.emit(_("The server list was not saved: {0}").format(error))
            return
        self.server.removeItem(self.server.currentIndex())  # the next one is chosen and shown
        self.said.emit(_("Server {0} removed from the list.").format(server_label(server)))

    # ---- the questions, as dialogs (tests answer them)
    def ask_server_name(self, problem: str | None) -> str | None:
        """Ask a new server's name, with the last one and why it was refused; None when cancelled."""
        typed = self._typed if problem else ""
        with destroyed_after(ServerNameDialog(typed, problem, parent=self.server.window())) as dialog:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            self._typed = dialog.name
            return dialog.name

    def confirm_server_removal(self, text: str) -> bool:
        """Ask the player to confirm taking a server off the list."""
        return confirm(self.server.window(), _("Remove server"), text, _("Remove"), safe=False)
