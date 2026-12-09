"""The price updates run from the window, with the terminal's steps (``app/controllers/updates.py``):
the price update on the profession and level range the window shows, and rereading the prices of
the items or resources selected.

The update runs in a background thread, so the window keeps answering while prices are read.
Each question (open a market, type a list of prices, type the ones that could not be read) is
asked in the window's thread while the update waits for the answer (``Bridge``). While it runs,
the rest of the window is locked: only the update writes the price files (``PriceBook`` is not
thread-safe).

Stopping: the window's Parar stops the update at its next step (before the next reading, market
or question; prices already typed in a form are saved first). During the automatic reading,
clicking the window already takes the focus from the game, which stops the reading at once, as
F8 and the screen corner do. Every price obtained until then is kept.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from typing import Any, TypeVar, cast

from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal, Slot

from ..models.config import Config
from ..models.io_utils import DataFileError
from ..services import automation, clipboard
from ..services.automation import AutomationAborted, AutomationUnavailable, Backend, Session
from ..services.market_reading import Reading
from ..services.notifier import send_notification_in_background
from .refresh import Event, PriceRequest, RefreshIO
from .updates import Notification, Stage, StoppedByPlayer, UpdateIO

logger = logging.getLogger(__name__)

T = TypeVar("T")

Reader = Callable[[str], Reading]  # reads one name's price in the open market (app/services/auto.py)


def tr(text: str) -> str:
    """Translate a text: the interface is to be offered in other languages too."""
    return QCoreApplication.translate("PriceUpdate", text)


class UpdateStopped(StoppedByPlayer):
    """The player stopped the update (Parar, or a market not opened)."""


# ---------------------------------------------------------------- calls between threads
@dataclass
class _Call:
    """A function to run in the window's thread, with its result or what it raised."""

    function: Callable[..., Any]
    args: tuple[Any, ...]
    result: Any = None
    error: BaseException | None = None

    def run(self) -> None:
        """Run the function, keeping its result or its exception for the waiting thread."""
        try:
            self.result = self.function(*self.args)
        except BaseException as error:  # handed to the waiting thread, which raises it
            self.error = error


class Bridge(QObject):
    """Runs functions in the thread that made the bridge (the window's), from any thread."""

    _wait = Signal(object)
    _post = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._owner = threading.get_ident()
        self._wait.connect(self._run, Qt.ConnectionType.BlockingQueuedConnection)
        self._post.connect(self._show, Qt.ConnectionType.QueuedConnection)

    def call(self, function: Callable[..., T], *args: Any) -> T:
        """Run ``function`` in the window's thread and return its result, waiting for it.
        What it raises is raised here."""
        call = _Call(function, args)
        if threading.get_ident() == self._owner:
            call.run()
        else:
            self._wait.emit(call)
        if call.error is not None:
            raise call.error
        return cast(T, call.result)

    def post(self, function: Callable[..., object], *args: Any) -> None:
        """Run ``function`` in the window's thread without waiting: something to show."""
        call = _Call(function, args)
        if threading.get_ident() == self._owner:
            self._show(call)
        else:
            self._post.emit(call)

    @Slot(object)
    def _run(self, call: _Call) -> None:
        """Run a call the update thread is waiting for."""
        call.run()

    @Slot(object)
    def _show(self, call: _Call) -> None:
        """Run a call nobody waits for; a failure is logged, not raised, so the update goes on."""
        call.run()
        if call.error is not None:  # showing failed: the update goes on
            logger.error("could not show the update's progress", exc_info=call.error)


# ---------------------------------------------------------------- what the window supplies
@dataclass(frozen=True)
class Prompts:
    """The questions of an update, each answered in the window's thread (tests answer them instead)."""

    confirm_update: Callable[[str], bool]  # start the update this text describes?
    go_to_market: Callable[[str], bool]  # the user opened this market; False: stop
    offer_manual_entry: Callable[[str], bool]  # type the prices of this market that could not be read?
    ask_prices: Callable[[str, str, Sequence[PriceRequest]], list[int | None]]  # label, market, the list
    confirm_unverifiable: Callable[[], bool]  # go on although the focus cannot be checked?


@dataclass(frozen=True)
class View:
    """What an update shows, in the window's thread."""

    say: Callable[[str], None]  # a line of the update's log
    event: Callable[[Event], None]  # a step of the update (``refresh.Event``): the view words it
    finished: Callable[[str], None]  # the update is over; the text says how


PRICES_SAVED = "Os preços obtidos até aqui foram salvos."


def data_file_error_text(error: DataFileError, stopped: str) -> str:
    """A data-file error as the terminal explains it: the file, the problem and how to restore a
    backup. ``stopped`` says what did not happen; the file itself was not written."""
    return tr(
        "Erro em um arquivo de dados. {0} e o arquivo abaixo não foi alterado.\n"
        "Arquivo: {1}\nProblema: {2}\n"
        "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)."
    ).format(stopped, error.path, error.detail)


STAGE_TEXT = {
    Stage.ITEMS: "Iniciando a extração de preços de itens craftáveis.",
    Stage.INGREDIENTS: "Iniciando a extração de preços de recursos para o craft.",
}


def game_readers(language: str) -> dict[str, Reader]:
    """Reading prices from the game, by market, the game in ``language``. Imported when an update
    starts: it needs OpenCV."""
    from ..services.auto import fetch_consumable_price, fetch_equipment_price, fetch_resource_price

    return {
        "equipamentos": partial(fetch_equipment_price, language=language),
        "recursos": partial(fetch_resource_price, language=language),
        "consumíveis": partial(fetch_consumable_price, language=language),
    }


def desktop_backend() -> Backend:  # pragma: no cover - needs a graphical session; tests pass a fake
    """The real desktop, imported only when an update needs it."""
    from ..services.desktop import DesktopBackend

    return DesktopBackend()


# ---------------------------------------------------------------- one update
@dataclass
class PriceUpdate:
    """One of the shared update steps (``work``, given this update's side effects), run by ``run``
    in a background thread."""

    config: Config
    work: Callable[[UpdateIO], None]
    prompts: Prompts
    view: View
    bridge: Bridge
    backend: Callable[[], Backend]
    readers: Mapping[str, Reader]
    automated: bool = field(init=False)
    _stop: threading.Event = field(init=False, default_factory=threading.Event)

    def __post_init__(self) -> None:
        self.automated = self.config.automation  # fixed for the run: the switch is locked meanwhile

    def stop(self) -> None:
        """Stop at the next step. Called from the window's thread."""
        self._stop.set()

    def run(self) -> None:
        """The whole update. Always ends with ``view.finished``, so the window is unlocked."""
        message = tr("Atualização interrompida por um erro. {0}").format(tr(PRICES_SAVED))
        try:
            self.work(self._io())
            message = tr("Atualização concluída.")
        except UpdateStopped:
            message = tr("Atualização interrompida. {0}").format(tr(PRICES_SAVED))
        except AutomationAborted as abort:
            message = tr("Automação interrompida: {0}. {1}").format(abort.reason, tr(PRICES_SAVED))
        except DataFileError as error:
            # The damaged file is never written over: it may still be recovered
            message = data_file_error_text(error, tr("A atualização foi interrompida"))
        except Exception:
            logger.exception("the price update failed")
        finally:
            self.bridge.post(self.view.finished, message)

    # ---- the steps' side effects
    def _io(self) -> UpdateIO:
        """The update steps' side of the window: every question and message goes through the bridge."""
        return UpdateIO(
            refresh=self._refresh,
            go_to_market=self._go_to_market,
            offer_manual_entry=self._offer_manual_entry,
            notify=self._notify,
            stage=self._stage,
        )

    def _refresh(self, category: str) -> RefreshIO:
        """The reading loop's side of the window for one market; each reading first checks for Parar."""
        read = self.readers[category]

        def read_price(name: str) -> Reading:
            self._check()
            return read(name)

        return RefreshIO(
            copy=lambda name: clipboard.copy(name),
            ask_prices=lambda label, requests: self._ask_prices(label, category, requests),
            progress=self._progress,
            read_price=read_price,
            session=self._session,
            report_unavailable=self._report_unavailable,
            automated=self.automated,
        )

    def _check(self) -> None:
        """Stop here when Parar was clicked."""
        if self._stop.is_set():
            raise UpdateStopped

    def _say(self, text: str) -> None:
        """Add a line to the update's log, without waiting."""
        self.bridge.post(self.view.say, text)

    def _go_to_market(self, category: str) -> None:
        """Ask the user to open the market; declining stops the update."""
        self._check()
        self._say(tr("Mercado de {0}.").format(category))
        if not self.bridge.call(self.prompts.go_to_market, category):
            raise UpdateStopped

    def _offer_manual_entry(self, category: str) -> bool:
        """Ask whether to type the prices that could not be read."""
        self._check()
        return self.bridge.call(self.prompts.offer_manual_entry, category)

    def _ask_prices(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Ask for a list of prices in one form and log how many were typed."""
        self._check()
        if not requests:
            return []
        answers = self.bridge.call(self.prompts.ask_prices, label, category, list(requests))
        typed = sum(answer is not None for answer in answers)
        self._say(tr("{0}: {1} de {2} preços digitados.").format(label, typed, len(answers)))
        return answers

    def _notify(self, notification: Notification) -> None:
        """Send the notification in the background, or log why none is sent."""
        settings = self.config.notifications
        if settings is None:
            self._say(tr("(Notificação não enviada: nenhum tópico do ntfy configurado em config/local.yaml.)"))
            return
        send_notification_in_background(
            settings=settings, title=notification.subject, message=notification.text, urgent=notification.waiting
        )

    def _stage(self, stage: Stage) -> None:
        """Log the stage that begins (the items, or their ingredients)."""
        self._check()
        self._say(tr(STAGE_TEXT[stage]))

    def _session(self) -> AbstractContextManager[Session]:
        """A checked automation session on the real desktop (or the test's fake)."""
        return automation.session(self.backend(), self._confirm_unverifiable, say=self._say)

    def _confirm_unverifiable(self) -> bool:
        """Ask the user to confirm the game has the focus, when it cannot be checked."""
        return self.bridge.call(self.prompts.confirm_unverifiable)

    def _report_unavailable(self, error: AutomationUnavailable) -> None:
        """Log why reading from the game is not possible; the prices can still be typed."""
        self._say(tr("A leitura automática de preços não está disponível:"))
        for problem in error.problems:
            self._say(f"  - {problem}")
        self._say(tr("Nenhum clique ou tecla foi enviado. Os preços podem ser digitados."))

    def _progress(self, event: Event) -> None:
        """Each step, for the view to show (``app/views/update_log.py`` writes it as the terminal does)."""
        self.bridge.post(self.view.event, event)
