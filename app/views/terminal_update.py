"""The terminal's side of the price updates: what the shared steps (``app/controllers/updates.py``)
ask of it, answered with prints and prompts.

The window's side is ``app/controllers/window_update.py``. The tests replace the game, the desktop,
the clipboard and the notifications here: the readers, ``automation_backend``, ``copy`` and
``send_notification_in_background`` are looked up when called.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from ..controllers.refresh import RefreshIO
from ..controllers.updates import Notification, Stage, UpdateIO
from ..models.config import Config
from ..models.dofus_types import market_label
from ..models.i18n import N_, _
from ..services import automation
from ..services.auto import fetch_consumable_price, fetch_equipment_price, fetch_resource_price
from ..services.automation import AutomationUnavailable
from ..services.clipboard import copy
from ..services.market_reading import Reading
from ..services.notifier import send_notification_in_background
from . import refresh_cli
from .ui import get_bool_input, get_ready_input

# Market price readers by category (app/services/auto.py): each returns a Reading.
FetchPrice = Callable[[str], Reading]


def automation_backend() -> automation.Backend:
    """The desktop adapter. Imported lazily: it needs a graphical session (tests replace this function)."""
    from ..services.desktop import DesktopBackend

    return DesktopBackend()


def confirm_unverifiable_focus() -> bool:
    """Warn that the focused window cannot be checked here, and ask whether to go on."""
    print(
        _(
            "Atenção: neste sistema não é possível verificar qual janela está em foco (por exemplo, em Wayland).\n"
            "A automação enviará cliques e teclas para a janela que estiver em foco. Para interromper: tecla F8 ou "
            "mouse no canto superior esquerdo da tela."
        )
    )
    return get_bool_input(_("Deseja continuar mesmo assim? [S/N] "))


def automated_reading() -> AbstractContextManager[automation.Session]:
    """A checked automation session, so no input reaches another window. Raises AutomationUnavailable before any input if it cannot run."""
    return automation.session(automation_backend(), confirm_unverifiable_focus)


def report_unavailable(error: AutomationUnavailable) -> None:
    """Say why reading from the game is not possible; the prices can still be typed."""
    print(_("A leitura automática de preços não está disponível:"))
    for problem in error.problems:
        print(f"  - {problem}")
    print(_("Nenhum clique ou tecla foi enviado. Os preços podem ser informados manualmente.") + "\n")


def refresh_io(fetch: FetchPrice, *, game_language: str, automated: bool = True) -> RefreshIO:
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


def fetcher(category: str, language: str) -> FetchPrice:
    """OCR price reader for a market category, the game in ``language`` (resolved at call time, so tests
    can replace the readers)."""
    fetch = {
        "equipment": fetch_equipment_price,
        "resources": fetch_resource_price,
        "consumables": fetch_consumable_price,
    }[category]
    return lambda name: fetch(name, language)


def notify(config: Config, notification: Notification) -> None:
    """Notify the player's ntfy topic. Without config/local.yaml there is no topic and nothing is sent."""
    settings = config.notifications
    if settings is None:
        print(_("(Notificação não enviada: nenhum tópico do ntfy configurado em config/local.yaml.)"))
        return
    send_notification_in_background(
        settings=settings, title=notification.subject, message=notification.text, urgent=notification.waiting
    )


STAGE_TEXT = {
    Stage.ITEMS: N_("Iniciando a extração de preços de itens craftáveis."),
    Stage.INGREDIENTS: N_("Iniciando a extração de preços de recursos para o craft."),
}


def go_to_market(category: str) -> None:
    """Tell the user which market to open, and wait until they say it is ready."""
    print(_("Vá para o mercado de {market}.").format(market=market_label(category)))
    get_ready_input(
        _("Pronto para iniciar a extração de preços dos {market}? [Entre com s/S] ").format(
            market=market_label(category)
        )
    )


def offer_manual_entry(category: str) -> bool:
    """Ask whether to type the prices that could not be read."""
    return get_bool_input(
        _("Os preços de alguns {market} não foram encontrados. Deseja atualizá-los manualmente? [S/N] ").format(
            market=market_label(category)
        )
    )


def update_io(config: Config) -> UpdateIO:
    """The terminal's side of the shared update steps (app/controllers/updates.py)."""
    return UpdateIO(
        refresh=lambda category: refresh_io(
            fetcher(category, config.game_language), game_language=config.game_language, automated=config.automation
        ),
        go_to_market=go_to_market,
        offer_manual_entry=offer_manual_entry,
        notify=lambda notification: notify(config, notification),
        stage=lambda stage: print(_(STAGE_TEXT[stage]), end="\n\n"),
    )
