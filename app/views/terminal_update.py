"""The terminal's side of the price updates: what the shared steps (``app/controllers/updates.py``)
ask of it, answered with prints and prompts.

The window's side is ``app/controllers/window_update.py``. The tests replace the game, the desktop,
the clipboard and the notifications here: ``game_readers``, ``automation_backend``, ``copy`` and
``send_notification_in_background`` are looked up when called.
"""

from __future__ import annotations

from contextlib import AbstractContextManager

from ..controllers.refresh import RefreshIO
from ..controllers.updates import STAGE_TEXT, Notification, Reader, UpdateIO, game_readers
from ..models.config import Config
from ..models.dofus_types import market_label
from ..models.i18n import _
from ..services import automation
from ..services.automation import AutomationUnavailable
from ..services.clipboard import copy
from ..services.notifier import send_notification_in_background
from . import refresh_cli
from .ui import get_bool_input, get_ready_input


def automation_backend() -> automation.Backend:
    """The desktop adapter. Imported lazily: it needs a graphical session (tests replace this function)."""
    from ..services.desktop import DesktopBackend

    return DesktopBackend()


def confirm_unverifiable_focus() -> bool:
    """Warn that the focused window cannot be checked here, and ask whether to go on."""
    print(
        _(
            "Warning: on this system the window in focus cannot be checked (on Wayland, for example).\n"
            "The automation will send clicks and keys to whichever window is in focus. To stop it: the "
            "F8 key, or the mouse in the top left corner of the screen."
        )
    )
    return get_bool_input(_("Continue anyway? [Y/N] "))


def automated_reading() -> AbstractContextManager[automation.Session]:
    """A checked automation session, so no input reaches another window. Raises AutomationUnavailable before any input if it cannot run."""
    return automation.session(automation_backend(), confirm_unverifiable_focus)


def report_unavailable(error: AutomationUnavailable) -> None:
    """Say why reading from the game is not possible; the prices can still be typed."""
    print(_("Automatic price reading is not available:"))
    for problem in error.problems:
        print(f"  - {problem}")
    print(_("No click or key was sent. The prices can be typed by hand.") + "\n")


def refresh_io(fetch: Reader, *, game_language: str, automated: bool = True) -> RefreshIO:
    """The CLI's side effects for the refresh service, looked up at call time (tests replace them here).
    ``automated``: the player's choice to read prices from the game; False: every price is typed.
    A typed price may be written as the game, in ``game_language``, writes it."""
    return RefreshIO(
        copy=copy,
        ask_prices=lambda label, requests: refresh_cli.ask_prices(requests, copy, game_language),
        progress=refresh_cli.show,
        read_price=fetch,
        session=automated_reading,
        report_unavailable=report_unavailable,
        automated=automated,
    )


def notify(config: Config, notification: Notification) -> None:
    """Notify the player's ntfy topic. Without config/local.yaml there is no topic and nothing is sent."""
    settings = config.notifications
    if settings is None:
        print(_("(Notification not sent: no ntfy topic set in config/local.yaml.)"))
        return
    send_notification_in_background(
        settings=settings, title=notification.subject, message=notification.text, urgent=notification.waiting
    )


def go_to_market(category: str) -> None:
    """Tell the user which market to open, and wait until they say it is ready."""
    print(_("Go to the {market} market.").format(market=market_label(category)))
    get_ready_input(_("Ready to start reading the {market} prices? [Enter y/Y] ").format(market=market_label(category)))


def offer_manual_entry(category: str) -> bool:
    """Ask whether to type the prices that could not be read."""
    return get_bool_input(
        _("The prices of some {market} were not found. Type them by hand? [Y/N] ").format(market=market_label(category))
    )


def update_io(config: Config) -> UpdateIO:
    """The terminal's side of the shared update steps (app/controllers/updates.py)."""
    return UpdateIO(
        refresh=lambda category: refresh_io(
            game_readers(config.game_language)[category],
            game_language=config.game_language,
            automated=config.automation,
        ),
        go_to_market=go_to_market,
        offer_manual_entry=offer_manual_entry,
        notify=lambda notification: notify(config, notification),
        stage=lambda stage: print(_(STAGE_TEXT[stage]), end="\n\n"),
    )
