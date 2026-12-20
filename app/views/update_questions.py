"""What a price update asks the player: the question that starts it, worded with what it covers and how
the prices come, and the dialogs it opens while it runs."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ..controllers.refresh import PriceRequest
from ..controllers.window_update import Prompts
from ..models.config import Config
from ..models.dofus_types import market_label
from ..models.i18n import _
from ..services.display_server import gnome_wayland_session
from .parts import destroyed_after, make_primary
from .price_dialogs import PriceListDialog
from .questions import confirm, question_box


def levels_question(
    config: Config, profession: str | None, levels: tuple[int, int], *, items: int, bought: int, unknown: int
) -> str:
    """Update prices? On ``items`` items of ``levels``, of ``profession`` as the player reads it (None:
    of every one), and ``bought`` ingredients listed; ``unknown`` recipes have no level, so are left out."""
    if not items:
        question = _("Update the prices of {0} listed resource(s)?").format(bought)
    elif profession is None:
        question = _("Update the prices of {0} items of every profession of level {1}-{2} and of their ingredients?")
        question = question.format(items, *levels)
    else:
        question = _("Update the prices of {0} {1} items of level {2}-{3} and of their ingredients?").format(
            items, profession, *levels
        )
    if items and bought:
        question += "\n\n" + _("The prices of {0} listed ingredient(s) nobody manufactures are updated too.").format(
            bought
        )
    question += "\n\n" + how_prices_come(config)
    if unknown and items:
        if profession is None:
            left_out = _("{0} recipe(s) without a known level are left out of the range.").format(unknown)
        else:
            left_out = _("{0} {1} recipe(s) without a known level are left out of the range.").format(
                unknown, profession
            )
        question += "\n\n" + left_out
    return question


def selection_question(config: Config, *, items: int, bought: int) -> str:
    """Update selected? On ``items`` items and ``bought`` ingredients nobody manufactures."""
    if items:
        question = _("Update the prices of {0} selected item(s) and of their ingredients?").format(items)
        if bought:
            question += "\n\n" + _("The prices of {0} selected ingredient(s) are updated too.").format(bought)
    else:
        question = _("Update the prices of {0} selected resource(s)?").format(bought)
    return question + "\n\n" + how_prices_come(config)


def nothing_at_levels(profession: str | None, levels: tuple[int, int]) -> str:
    """Why Update prices does nothing: ``profession`` (None: every one) has no item of ``levels``."""
    if profession is None:
        return _("There are no items of level {0}-{1} in any profession.").format(*levels)
    return _("There are no {0} items of level {1}-{2}.").format(profession, *levels)


def how_prices_come(config: Config) -> str:
    """How an update obtains the prices (read or typed), and what stops the reading.
    Recent prices are kept only when read: typed prices are always asked."""
    text = _("The program says which market to open in the game.")
    if not config.automation:
        return text + " " + _("Automatic reading is off: you type the prices.")
    text = _("Recent prices are kept.") + " " + text + " "
    if gnome_wayland_session():  # the cursor's position is unknown there
        reading = _(
            "The prices are read from the game when you click the Dofus window. To stop: the {key} key, "
            "a click on another window, or the Stop button."
        )
    else:
        reading = _(
            "The prices are read from the game when you click the Dofus window. To stop: the {key} key, "
            "the mouse in the top left corner of the screen, a click on another window, or the Stop "
            "button."
        )
    return text + reading.format(key=config.reading_options.abort_key)


class UpdateDialogs:
    """The questions of an update, as dialogs over ``parent``. The player may be in the game window:
    those asked while it runs call for attention."""

    def __init__(self, parent: QWidget, config: Config, *, automated: Callable[[], bool]) -> None:
        """``automated`` says whether the update running reads the prices from the game."""
        self._parent = parent
        self._config = config
        self._automated = automated

    def prompts(self) -> Prompts:
        """These dialogs, as an update asks its questions."""
        return Prompts(
            confirm_update=self.confirm_update,
            go_to_market=self.ask_market_open,
            offer_manual_entry=self.offer_typing,
            ask_prices=self.ask_price_list,
        )

    def confirm_update(self, text: str) -> bool:
        """Ask the user to confirm an update before it starts."""
        return confirm(self._parent, _("Update prices"), text, _("Update"))

    def ask_market_open(self, category: str) -> bool:
        """Ask the user to open a market in the game; False when they stop instead."""
        QApplication.alert(self._parent)
        text = _("Open the {0} market in the game and click Ready.").format(market_label(category))
        if self._automated():
            text += " " + _("Then click the Dofus window: the reading starts.")
        box = question_box(self._parent, _("Update prices"), text)
        ready = box.addButton(_("Ready"), QMessageBox.ButtonRole.AcceptRole)
        make_primary(ready)
        box.addButton(_("Stop"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton() is ready
        box.deleteLater()
        return clicked

    def offer_typing(self, category: str) -> bool:
        """Ask whether to type the prices that could not be read."""
        QApplication.alert(self._parent)
        text = _("The prices of some {0} were not read. Type them?").format(market_label(category))
        return confirm(self._parent, _("Update prices"), text, _("Type them"), no=_("Skip"))

    def ask_price_list(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Ask for a list of prices in one form; None for each one left empty."""
        QApplication.alert(self._parent)
        price_list = PriceListDialog(
            label, category, requests, game_language=self._config.game_language, parent=self._parent
        )
        with destroyed_after(price_list) as dialog:
            dialog.exec()
            return dialog.answers
