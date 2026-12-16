"""The dialogs for typing prices in the window.

``PriceDialog`` types one item's price and its ingredients' prices, and ``ResourcePriceDialog``
the prices of the resources selected, each saved as soon as it is confirmed. ``PriceListDialog``
types a list of prices an update asks for, in one form, each saved as it is confirmed too; the
update saves the answers when it closes. All put the
name whose turn it is on the clipboard, for the market search, and say so. All show each item as
the player sees it, in brackets: with its level when another item has the same
name. In all, more prices than fit scroll, and Enter in the last price closes the dialog.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pyperclip import PyperclipException
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from ..controllers.refresh import PriceRequest
from ..controllers.updates import copy_typed_price
from ..models.dofus_types import ItemId, market_label
from ..models.i18n import _
from ..models.io_utils import DataFileError
from ..models.numbers import parse_price
from ..models.price_book import AnyPriceBook
from ..models.profession import Profession
from ..services import clipboard
from . import theme
from .parts import dialog_layout, form_layout, heading, make_primary, note
from .texts import bracketed, format_price, price_example
from .theme import set_tone


class _PriceScroll(QScrollArea):
    """The prices, in an area as big as they are: as wide as they need, so only the height scrolls,
    and as tall, until the dialog reaches the most Qt gives a window (two thirds of the screen); then
    they scroll up and down. Tab and Enter go from price to price, not to the area."""

    def __init__(self, prices: QWidget) -> None:
        super().__init__()
        self._prices = prices
        self.setWidget(prices)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _width(self) -> int:
        """The prices' width, and the scroll bar's, should they need it."""
        return self._prices.sizeHint().width() + self.verticalScrollBar().sizeHint().width()

    def sizeHint(self) -> QSize:
        """Every price in sight (QScrollArea's own stops at about 24 lines)."""
        return QSize(self._width(), self._prices.sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        """Never narrower than the prices; as short as QScrollArea allows."""
        return QSize(self._width(), super().minimumSizeHint().height())


def _grow_to_fit(dialog: QDialog) -> None:
    """Make the dialog taller when what it just showed (an error) does not fit, up to the most Qt
    gives a window; never shorter, nor narrower."""
    wanted = dialog.heightForWidth(dialog.width()) if dialog.hasHeightForWidth() else dialog.sizeHint().height()
    most = dialog.screen().availableGeometry().height() * 2 // 3
    if dialog.height() < min(wanted, most):
        dialog.resize(dialog.width(), min(wanted, most))


def _copied_label() -> QLabel:
    """Where a dialog says which name went to the clipboard; hidden until one does."""
    label = QLabel()
    set_tone(label, "profit")
    kept = label.sizePolicy()
    kept.setRetainSizeWhenHidden(True)  # its line is kept: the dialog does not grow when it appears
    label.setSizePolicy(kept)
    label.hide()
    return label


def _copy(name: str, said: QLabel) -> PyperclipException | None:
    """Put ``name`` on the clipboard and say so in ``said``; the error when it cannot be done."""
    try:
        clipboard.copy(name)
    except PyperclipException as error:
        said.hide()
        return error
    said.setText(_("{0} copied to the clipboard").format(bracketed(name)))
    said.show()
    return None


def _not_saved_text(shown: str, error: DataFileError) -> str:
    """What a dialog says when the price of the item ``shown`` could not be saved."""
    return _(
        "The price of {0} could not be saved. The file below was not changed.\n"
        "File: {1}\n"
        "Problem: {2}\n"
        "Fix the file, or put back a copy of it if you kept one."
    ).format(bracketed(shown), error.path, error.detail)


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
    unsaved: bool = False  # that text is a valid price whose save failed: confirming it again retries
    kept_open: str | None = None  # the unsaved text that already kept the dialog open once


class _PriceForm(QDialog):
    """Prices typed one at a time and saved as each is confirmed.

    Each price is saved as soon as it is confirmed, with Enter or by leaving its field, so nothing
    is lost if the window closes; Enter then goes to the next price, and closes the dialog after the last one. An empty field keeps the price (a price is never erased). An invalid price is refused with a message and the
    field keeps the focus; the other prices are not affected. Closing saves what was typed and not
    yet confirmed: nothing typed is thrown away. If that refuses a price, the dialog stays open
    once so the message is seen. A price that could not be saved is tried again when it is confirmed
    again and when the dialog closes; it too keeps the dialog open once. The name of the price whose
    turn it is goes to the clipboard, for the market search, and the dialog says so. More prices
    than fit scroll."""

    def __init__(self, data: Profession, game_language: str, parent: QWidget | None) -> None:
        super().__init__(parent)
        self._data = data
        self._game_language = game_language  # a price may be typed as the game writes it
        self.fields: list[PriceField] = []
        self.saved: list[str] = []  # the items whose price was saved, as shown, in order
        self._copied: PriceField | None = None
        self._error_of: PriceField | None = None
        self._form = form_layout()
        self._prices = QWidget()
        self._prices.setLayout(self._form)
        self._form.setContentsMargins(0, 0, theme.NEAR, 0)  # the room beside the scroll bar
        self._scroll = _PriceScroll(self._prices)
        self.copied = _copied_label()
        self.error = QLabel()
        set_tone(self.error, "loss")
        self.error.setWordWrap(True)
        self.error.hide()
        self._rows = dialog_layout(self)
        self._rows.addWidget(
            note(_("Enter (or moving to another field) saves the price. Empty keeps the current price."))
        )
        self._rows.addWidget(self._scroll)
        self._rows.addWidget(self.copied)
        self._rows.addWidget(self.error)

    def _end(self) -> None:
        """Close, once every price is in the form: made last, it comes last with Tab, and the dialog opens
        on the first price."""
        close = QPushButton(_("Close"))
        close.setAutoDefault(False)  # Enter confirms a price; it does not close the dialog
        close.clicked.connect(self.reject)
        self._rows.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)

    def _section(self, title: str) -> None:
        """A title over the prices that follow."""
        self._form.addRow(heading(title))

    def _add(self, book: AnyPriceBook, item: ItemId, label: str) -> None:
        """Add a price field for ``item`` to the form, with its current price and status."""
        status = QLabel()
        status.setMinimumWidth(status.fontMetrics().horizontalAdvance(_("invalid, not saved")))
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

    # ---- one price at a time
    def _turn_of(self, field: PriceField) -> None:
        """A field got the focus (a click, Tab or Enter): scrolled into view, and its name copied,
        once per turn (not again when the player comes back from the game to the same field)."""
        self._scroll.ensureWidgetVisible(field.edit)
        if field is self._copied:
            return
        self._copied = field
        error = _copy(field.name, self.copied)
        if error is not None:
            self._show_error(field, _("The name could not be copied to the clipboard: {0}").format(error))

    def _enter(self, field: PriceField) -> None:
        """Enter in a field: confirm it, then go to the next field, or close after the last one."""
        if not self.confirm(field):
            return
        if field is self.fields[-1]:
            self.accept()
        else:
            self.focusNextChild()

    def confirm(self, field: PriceField) -> bool:
        """Handle the text typed in ``field``, as when Enter is pressed: save it,
        keep the price if it is empty, or refuse it. Text already handled is left alone, unless its
        save failed: that is tried again. False when it was refused or not saved."""
        text = field.edit.text()
        if text != field.handled or field.unsaved:
            field.handled = text
            field.unsaved = False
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
            self._say(field, _("invalid, not saved"), "loss")
            self._show_error(
                field,
                _(
                    "Invalid price for {0}: enter a positive whole number (e.g. {1}) or leave it empty to keep "
                    "the current price."
                ).format(bracketed(field.shown), price_example()),
            )
            return False
        try:
            field.book.set_price(field.item, price)
            copy_typed_price(self._data, field.book, field.item)
        except DataFileError as error:
            field.unsaved = True
            self._say(field, _("not saved"), "loss")
            self._show_error(field, _not_saved_text(field.shown, error))
            return False
        self.saved.append(field.shown)
        self._say(field, _("saved"), "profit")
        self._show_current(field)
        self._clear_error(field)
        return True

    def done(self, result: int) -> None:
        """Closing (Fechar, Esc or the window's button) confirms what was not confirmed yet, and
        tries again what could not be saved. A price not saved keeps the dialog open, but only once
        for the same text, so a file that stays damaged does not trap the player."""
        stay = False
        for field in self.fields:
            text = field.edit.text()
            if text == field.handled and not field.unsaved:
                continue
            if self.confirm(field):
                continue
            if not field.unsaved:
                stay = True  # refused: just said
            elif field.kept_open != text:
                field.kept_open = text
                stay = True
        if not stay:
            super().done(result)

    # ---- what the dialog says
    def _show_current(self, field: PriceField) -> None:
        """Show the stored price as the empty field's placeholder."""
        field.edit.setPlaceholderText(_("current: {0}").format(format_price(field.book.price(field.item))))

    def _say(self, field: PriceField, text: str, tone: str | None) -> None:
        """Set the status next to a field (saved, refused…), coloured as ``tone`` says (``theme.set_tone``)."""
        field.status.setText(text)
        set_tone(field.status, tone)
        set_tone(field.edit, "loss" if tone == "loss" else None)

    def _show_error(self, field: PriceField, text: str) -> None:
        """Show an error under the form, belonging to ``field``."""
        self._error_of = field
        self.error.setText(text)
        self.error.show()
        _grow_to_fit(self)

    def _clear_error(self, field: PriceField) -> None:
        """Hide the error, if it belongs to ``field``."""
        if self._error_of is field:
            self._error_of = None
            self.error.hide()


class PriceDialog(_PriceForm):
    """Type an item's price and its ingredients' prices (a tab's Edit prices, on an item). The
    price of an item some recipe uses is its resource price too, and the price of an ingredient some
    profession manufactures is its item price too."""

    def __init__(self, data: Profession, item: ItemId, *, game_language: str, parent: QWidget | None = None) -> None:
        super().__init__(data, game_language, parent)
        shown = bracketed(data.label(item))
        self.setWindowTitle(_("Prices of {0}").format(shown))
        self._add(data.items, item, _("Price of {0}").format(shown))
        recipe = data.recipe(item)
        if recipe:
            self._section(_("Ingredients (price per unit)"))
        for resource, quantity in recipe.items():
            self._add(data.resources, resource, f"{bracketed(data.label(resource))} ×{quantity}")
        self._end()


class ResourcePriceDialog(_PriceForm):
    """Type the prices of the resources selected (the Resources tab's Edit prices), as the
    item's dialog types its ingredients' prices."""

    def __init__(
        self, data: Profession, resources: Sequence[ItemId], *, game_language: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(data, game_language, parent)
        if len(resources) == 1:
            self.setWindowTitle(_("Price of {0}").format(bracketed(data.label(resources[0]))))
        else:
            self.setWindowTitle(_("Prices of {0} resources").format(len(resources)))
        self._section(_("Price per unit"))
        for resource in resources:
            self._add(data.resources, resource, bracketed(data.label(resource)))
        self._end()


class PriceListDialog(QDialog):
    """The prices of one list in an update, typed together in one form: a market's
    shared names, the names that could not be read, or a whole market with reading off.

    A field per name, its current price shown; clicking a field (or reaching it with Enter or Tab)
    puts its name on the clipboard for the market search, and the dialog says so. Empty keeps the
    price. More prices than fit scroll. Enter goes to the next price; in the last one it saves, as
    Salvar does. Each valid price is saved as soon as it is confirmed, with Enter or by leaving its
    field, so a crash loses none of them; emptying the field afterwards keeps the price saved. Salvar,
    Esc and closing the dialog all keep what was typed: nothing typed is thrown away. An invalid price
    is refused then, with a message, and the dialog stays open. The update saves the answers."""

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
        self.setWindowTitle(_("{0} — {1}").format(label, market_label(category)))
        self.requests = list(requests)
        self.answers: list[int | None] = [None] * len(self.requests)
        self.edits: list[QLineEdit] = []
        self._saved: dict[QLineEdit, int] = {}  # the price last saved from each field
        self._copied: str | None = None
        form = form_layout()
        prices = QWidget()
        prices.setLayout(form)
        form.setContentsMargins(0, 0, theme.NEAR, 0)  # the room beside the scroll bar
        self._scroll = _PriceScroll(prices)
        for request in self.requests:
            edit = self._field(request)
            edit.setPlaceholderText(_("current: {0}").format(format_price(request.current)))
            edit.returnPressed.connect(self.focusNextChild)  # Enter: the next price
            form.addRow(bracketed(request.shown), edit)
            self.edits.append(edit)
        if self.edits:
            last = self.edits[-1]
            last.returnPressed.disconnect()
            last.returnPressed.connect(self.accept)  # Enter in the last price: as Salvar
        self.copied = _copied_label()
        self.error = QLabel()
        set_tone(self.error, "loss")
        self.error.setWordWrap(True)
        self.error.hide()
        self.save = QPushButton(_("Save"))
        make_primary(self.save)
        self.save.setAutoDefault(False)  # Enter goes to the next price; it does not close the dialog
        self.save.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.save)
        layout = dialog_layout(self)
        layout.addWidget(
            note(
                _("Type the prices. Empty keeps the current price. Each field copies the name for the market's search.")
            )
        )
        layout.addWidget(self._scroll)
        layout.addWidget(self.copied)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _field(self, request: PriceRequest) -> QLineEdit:
        """The field for the price of ``request``, which says when its turn comes and when it is confirmed."""
        edit = _PriceEdit(lambda: self._turn_of(edit, request.name))
        edit.textEdited.connect(lambda: set_tone(edit, None))  # refused before, maybe: it is being changed
        edit.editingFinished.connect(lambda: self._confirm(request, edit))
        return edit

    def _confirm(self, request: PriceRequest, edit: QLineEdit) -> None:
        """Save the price typed in ``edit``, unless it is empty, invalid (refused on closing) or saved
        already. One that could not be saved is said, and tried again by the update on closing."""
        try:
            price = parse_price(edit.text(), self._game_language)
        except ValueError:
            return
        if self._saved.get(edit) == price:
            return
        try:
            request.save(price)
        except DataFileError as error:
            self._show_error(_not_saved_text(request.shown, error))
            return
        self._saved[edit] = price
        edit.setPlaceholderText(_("current: {0}").format(format_price(price)))
        self.error.hide()

    def _turn_of(self, edit: QLineEdit, name: str) -> None:
        """A field's turn has come: scrolled into view, and its name put on the clipboard for the
        market search, once."""
        self._scroll.ensureWidgetVisible(edit)
        if name == self._copied:
            return  # not again when the player comes back from the game to the same field
        self._copied = name
        error = _copy(name, self.copied)
        if error is not None:
            self._show_error(_("The name could not be copied to the clipboard: {0}").format(error))

    def done(self, result: int) -> None:
        """Salvar, Esc or closing: keep the answers if every price is valid; otherwise stay open."""
        answers: list[int | None] = []
        for request, edit in zip(self.requests, self.edits, strict=True):
            text = edit.text()
            if not text.strip():
                answers.append(self._saved.get(edit))  # a price saved and then emptied is kept
                continue
            try:
                answers.append(parse_price(text, self._game_language))
            except ValueError:
                edit.setFocus()
                set_tone(edit, "loss")
                self._show_error(
                    _(
                        "Invalid price for {0}: enter a positive whole number (e.g. {1}) or leave it empty to keep "
                        "the current price."
                    ).format(bracketed(request.shown), price_example())
                )
                return
        self.answers = answers
        super().done(result)

    def _show_error(self, text: str) -> None:
        """Show an error under the form."""
        self.error.setText(text)
        self.error.show()
        _grow_to_fit(self)
