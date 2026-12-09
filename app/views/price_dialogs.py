"""The dialogs for typing prices in the window.

``PriceDialog`` types one item's sell price and its ingredients' prices, and ``ResourcePriceDialog``
the buy prices of the resources selected, each saved as soon as it is confirmed. ``PriceListDialog``
types a list of prices an update asks for, in one form; the update saves the answers. All put the
name whose turn it is on the clipboard, for the market search. All show each item as the player sees
it, in brackets as the terminal does: with its level when another item has the same name.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from pyperclip import PyperclipException
from PySide6.QtCore import Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..controllers.refresh import PriceRequest
from ..models.dofus_types import ItemId
from ..models.i18n import _
from ..models.io_utils import DataFileError
from ..models.numbers import parse_price
from ..models.price_book import AnyPriceBook
from ..models.profession import Profession
from ..services import clipboard
from .colors import LOSS_COLOR, PROFIT_COLOR
from .render import bracketed, format_price
from .ui import price_example


class _PriceEdit(QLineEdit):
    """A price field that says when it gets the focus."""

    def __init__(self, on_focus: Callable[[], None]) -> None:
        super().__init__()
        self._on_focus = on_focus

    def focusInEvent(self, event: QFocusEvent) -> None:
        """Tell the dialog this field now has the focus."""
        super().focusInEvent(event)
        self._on_focus()


@dataclass
class PriceField:
    """One price in the dialog: where it is saved, its item, its field and what became of it."""

    book: AnyPriceBook
    item: ItemId
    name: str  # the item's name in the game: copied for the market's search
    shown: str  # the item as the player sees it
    edit: QLineEdit
    status: QLabel
    handled: str = ""  # the text last saved, refused or left empty: confirming it again does nothing
    ok: bool = True  # False: that text was refused or could not be saved


class _PriceForm(QDialog):
    """Prices typed one at a time and saved as each is confirmed, as in the terminal.

    Each price is saved as soon as it is confirmed, with Enter or by leaving its field, so nothing
    is lost if the window closes; Enter then goes to the next price, as the terminal asks for the
    next one. An empty field keeps the price (a price is never erased). An invalid price is refused with a message and the
    field keeps the focus; the other prices are not affected. Closing saves what was typed and not
    yet confirmed: nothing typed is thrown away. If that refuses a price, the dialog stays open
    once so the message is seen. As in the terminal's manual entry, the name of the price whose
    turn it is goes to the clipboard, for the market search. More prices than fit scroll."""

    def __init__(self, data: Profession, game_language: str, parent: QWidget | None) -> None:
        super().__init__(parent)
        self._data = data
        self._game_language = game_language  # a price may be typed as the game writes it
        self.fields: list[PriceField] = []
        self.saved: list[str] = []  # the items whose price was saved, as shown, in order
        self._copied: PriceField | None = None
        self._error_of: PriceField | None = None
        self._form = QFormLayout()
        self._prices = QWidget()
        self._prices.setLayout(self._form)
        self._scroll = QScrollArea()
        self._scroll.setWidget(self._prices)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Tab and Enter go from price to price
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # as wide as they need
        self.error = QLabel()
        self.error.setStyleSheet(f"color: {LOSS_COLOR}")
        self.error.setWordWrap(True)
        self.error.hide()
        close = QPushButton(_("Fechar"))
        close.setAutoDefault(False)  # Enter confirms a price; it does not close the dialog
        close.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(_("Enter (ou passar a outro campo) salva o preço. Vazio mantém o preço atual.")))
        layout.addWidget(self._scroll)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _fit(self) -> None:
        """Once the prices are in: as wide as they need, so only the height scrolls (Qt shows about
        24 lines before it does)."""
        bar = self._scroll.verticalScrollBar().sizeHint().width()
        self._scroll.setMinimumWidth(self._prices.sizeHint().width() + bar)

    def _section(self, title: str) -> None:
        """A title over the prices that follow."""
        self._form.addRow(QLabel(title))

    def _add(self, book: AnyPriceBook, item: ItemId, label: str) -> None:
        """Add a price field for ``item`` to the form, with its current price and status."""
        status = QLabel()
        status.setMinimumWidth(status.fontMetrics().horizontalAdvance(_("inválido, não salvo")))
        catalogue = self._data.catalogue
        edit = _PriceEdit(lambda: self._turn_of(field))
        field = PriceField(book, item, catalogue.name(item), catalogue.label(item), edit, status)
        self._show_current(field)
        field.edit.textEdited.connect(lambda _text: self._say(field, "", None))
        field.edit.returnPressed.connect(lambda: self._enter(field))
        field.edit.editingFinished.connect(lambda: self.confirm(field))
        row = QHBoxLayout()
        row.addWidget(field.edit)
        row.addWidget(status)
        self._form.addRow(label, row)
        self.fields.append(field)

    # ---- one price at a time, as in the terminal
    def _turn_of(self, field: PriceField) -> None:
        """A field got the focus (a click, Tab or Enter): scrolled into view, and its name copied,
        once per turn (not again when the player comes back from the game to the same field)."""
        self._scroll.ensureWidgetVisible(field.edit)
        if field is self._copied:
            return
        self._copied = field
        try:
            clipboard.copy(field.name)
        except PyperclipException as error:
            self._show_error(field, _("Não foi possível copiar o nome para a área de transferência: {0}").format(error))

    def _enter(self, field: PriceField) -> None:
        """Enter in a field: confirm it, then go to the next field."""
        if self.confirm(field):
            self.focusNextChild()

    def confirm(self, field: PriceField) -> bool:
        """Handle the text typed in ``field``, as when Enter is pressed in the terminal: save it,
        keep the price if it is empty, or refuse it. False when it was refused or not saved."""
        text = field.edit.text()
        if text != field.handled:
            field.handled = text
            field.ok = self._store(field, text)
        return field.ok

    def _store(self, field: PriceField, text: str) -> bool:
        """Save the typed price, keep the stored one for an empty field, or refuse an invalid one.
        True unless refused.
        """
        if not text.strip():
            self._say(field, "", None)  # the stored price is kept
            self._clear_error(field)
            return True
        try:
            price = parse_price(text, self._game_language)
        except ValueError:
            self._say(field, _("inválido, não salvo"), LOSS_COLOR)
            self._show_error(
                field,
                _(
                    "Preço inválido para {0}: informe um inteiro positivo (ex.: {1}) "
                    "ou deixe vazio para manter o preço atual."
                ).format(bracketed(field.shown), price_example()),
            )
            return False
        try:
            field.book.set_price(field.item, price)
        except DataFileError as error:
            self._say(field, _("não salvo"), LOSS_COLOR)
            self._show_error(
                field,
                _(
                    "Não foi possível salvar o preço de {0}. O arquivo abaixo não foi alterado.\n"
                    "Arquivo: {1}\nProblema: {2}\n"
                    "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)."
                ).format(bracketed(field.shown), error.path, error.detail),
            )
            return False
        self.saved.append(field.shown)
        self._say(field, _("salvo"), PROFIT_COLOR)
        self._show_current(field)
        self._clear_error(field)
        return True

    def done(self, result: int) -> None:
        """Closing (Fechar, Esc or the window's button) confirms what was not confirmed yet."""
        pending = [field for field in self.fields if field.edit.text() != field.handled]
        if all([self.confirm(field) for field in pending]):  # a list: every field is confirmed
            super().done(result)

    # ---- what the dialog says
    def _show_current(self, field: PriceField) -> None:
        """Show the stored price as the empty field's placeholder."""
        field.edit.setPlaceholderText(_("atual: {0}").format(format_price(field.book.price(field.item))))

    def _say(self, field: PriceField, text: str, color: str | None) -> None:
        """Set the status next to a field (saved, refused…)."""
        field.status.setText(text)
        field.status.setStyleSheet(f"color: {color}" if color else "")

    def _show_error(self, field: PriceField, text: str) -> None:
        """Show an error under the form, belonging to ``field``."""
        self._error_of = field
        self.error.setText(text)
        self.error.show()

    def _clear_error(self, field: PriceField) -> None:
        """Hide the error, if it belongs to ``field``."""
        if self._error_of is field:
            self._error_of = None
            self.error.hide()


class PriceDialog(_PriceForm):
    """Type an item's sell price and its ingredients' prices (the Itens tab's Editar preços)."""

    def __init__(self, data: Profession, item: ItemId, *, game_language: str, parent: QWidget | None = None) -> None:
        super().__init__(data, game_language, parent)
        shown = bracketed(data.label(item))
        self.setWindowTitle(_("Preços de {0}").format(shown))
        self._add(data.items, item, _("Preço de venda de {0}").format(shown))
        recipe = data.recipe(item)
        if recipe:
            self._section(_("Ingredientes (preço de compra por unidade)"))
        for resource, quantity in recipe.items():
            self._add(data.resources, resource, f"{bracketed(data.label(resource))} ×{quantity}")
        self._fit()


class ResourcePriceDialog(_PriceForm):
    """Type the buy prices of the resources selected (the Recursos tab's Editar preços), as the
    item's dialog types its ingredients' prices."""

    def __init__(
        self, data: Profession, resources: Sequence[ItemId], *, game_language: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(data, game_language, parent)
        if len(resources) == 1:
            self.setWindowTitle(_("Preço de compra de {0}").format(bracketed(data.label(resources[0]))))
        else:
            self.setWindowTitle(_("Preços de compra de {0} recursos").format(len(resources)))
        self._section(_("Preço de compra por unidade"))
        for resource in resources:
            self._add(data.resources, resource, bracketed(data.label(resource)))
        self._fit()


class PriceListDialog(QDialog):
    """The prices of one list in an update, typed together in one form: a market's
    blacklisted names, the names that could not be read, or a whole market with reading off.

    A field per name, its current price shown; clicking a field (or reaching it with Enter or Tab)
    puts its name on the clipboard for the market search. Empty keeps the price. Salvar,
    Esc and closing the dialog all keep what was typed: nothing typed is thrown away. An invalid
    price is refused with a message and the dialog stays open. The update saves the answers."""

    def __init__(
        self,
        label: str,
        category: str,
        requests: Sequence[PriceRequest],
        *,
        game_language: str,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._game_language = game_language  # a price may be typed as the game writes it
        self.setWindowTitle(_("{0} — {1}").format(label, _(category)))
        self.requests = list(requests)
        self.answers: list[int | None] = [None] * len(self.requests)
        self.edits: list[QLineEdit] = []
        self._copied: str | None = None
        form = QFormLayout()
        form.addRow(
            QLabel(_("Digite os preços. Vazio mantém o preço atual. Cada campo copia o nome para a busca no mercado."))
        )
        for request in self.requests:
            edit = _PriceEdit(partial(self._turn_of, request.name))
            edit.setPlaceholderText(_("atual: {0}").format(format_price(request.current)))
            edit.returnPressed.connect(self.focusNextChild)  # Enter: the next price, then Salvar
            form.addRow(bracketed(request.shown), edit)
            self.edits.append(edit)
        self.error = QLabel()
        self.error.setStyleSheet(f"color: {LOSS_COLOR}")
        self.error.setWordWrap(True)
        self.error.hide()
        self.save = QPushButton(_("Salvar"))
        self.save.setAutoDefault(False)  # Enter goes to the next price; it does not close the dialog
        self.save.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.save)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _turn_of(self, name: str) -> None:
        """A field's turn has come: put its name on the clipboard for the market search, once."""
        if name == self._copied:
            return  # not again when the player comes back from the game to the same field
        self._copied = name
        try:
            clipboard.copy(name)
        except PyperclipException as error:
            self._show_error(_("Não foi possível copiar o nome para a área de transferência: {0}").format(error))

    def done(self, result: int) -> None:
        """Salvar, Esc or closing: keep the answers if every price is valid; otherwise stay open."""
        answers: list[int | None] = []
        for request, edit in zip(self.requests, self.edits, strict=True):
            text = edit.text()
            if not text.strip():
                answers.append(None)
                continue
            try:
                answers.append(parse_price(text, self._game_language))
            except ValueError:
                edit.setFocus()
                self._show_error(
                    _(
                        "Preço inválido para {0}: informe um inteiro positivo (ex.: {1}) "
                        "ou deixe vazio para manter o preço atual."
                    ).format(bracketed(request.shown), price_example())
                )
                return
        self.answers = answers
        super().done(result)

    def _show_error(self, text: str) -> None:
        """Show an error under the form."""
        self.error.setText(text)
        self.error.show()
