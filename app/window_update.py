"""The price update run from the window (Phase 12): option 1 on the profession and level range
the window shows (owner, 2026-12-08), with the terminal's steps (``app/updates.py``).

The update runs in a background thread, so the window keeps answering while prices are read.
Each question (open a market, type a list of prices, type the ones that could not be read) is
asked in the window's thread while the update waits for the answer (``Bridge``). While it runs,
the rest of the window is locked: only the update writes the price files (``PriceBook`` is not
thread-safe).

Stopping: the window's Parar stops the update at its next step (before the next reading, market
or question; prices already typed in a form are saved first). During the automatic reading, clicking the window already takes the focus from the
game, which stops the reading at once, as F8 and the screen corner do. Every price obtained
until then is kept (REL-02).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, TypeVar, cast

from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal, Slot

from . import automation, clipboard
from .automation import AutomationAborted, AutomationUnavailable, Backend, Session
from .config import Config
from .io_utils import DataFileError
from .mailer import SMTPConfig, send_email_in_background
from .market_reading import Reading
from .profession import Profession
from .refresh import (
    BlacklistNotice,
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    PriceRequest,
    ReadingSuspicious,
    RefreshIO,
    StepEnded,
    TypingNotice,
)
from .refresh_cli import SUSPICIOUS_TEXT
from .render import format_kamas, format_price
from .updates import Notification, Stage, UpdateIO, blacklists, update_profits

logger = logging.getLogger(__name__)

T = TypeVar("T")

Reader = Callable[[str], Reading]  # reads one name's price in the open market (app/auto.py)


def tr(text: str) -> str:
    """Translate a text (D-20)."""
    return QCoreApplication.translate("PriceUpdate", text)


class UpdateStopped(Exception):
    """The player stopped the update (Parar, or a market not opened)."""


# ---------------------------------------------------------------- calls between threads
@dataclass
class _Call:
    function: Callable[..., Any]
    args: tuple[Any, ...]
    result: Any = None
    error: BaseException | None = None

    def run(self) -> None:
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
        call.run()

    @Slot(object)
    def _show(self, call: _Call) -> None:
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
    progress: Callable[[int, int, str], None]  # name count of total, being handled
    finished: Callable[[str], None]  # the update is over; the text says how


PRICES_SAVED = "Os preços obtidos até aqui foram salvos."

STAGE_TEXT = {
    Stage.ITEMS: "Iniciando a extração de preços de itens craftáveis.",
    Stage.INGREDIENTS: "Iniciando a extração de preços de recursos para o craft.",
}


def game_readers() -> dict[str, Reader]:
    """Reading prices from the game, by market. Imported when an update starts: it needs OpenCV."""
    from .auto import fetch_consumable_price, fetch_equipment_price, fetch_resource_price

    return {
        "equipamentos": fetch_equipment_price,
        "recursos": fetch_resource_price,
        "consumíveis": fetch_consumable_price,
    }


def desktop_backend() -> Backend:  # pragma: no cover - needs a graphical session; tests pass a fake
    from .desktop import DesktopBackend

    return DesktopBackend()


# ---------------------------------------------------------------- one update
@dataclass
class PriceUpdate:
    """Option 1 for ``names`` (chosen by ``levels``), run by ``run`` in a background thread."""

    config: Config
    data: Profession
    names: list[str]
    levels: tuple[int, int]
    prompts: Prompts
    view: View
    bridge: Bridge
    backend: Callable[[], Backend]
    readers: Mapping[str, Reader]
    automated: bool = field(init=False)
    _stop: threading.Event = field(init=False, default_factory=threading.Event)
    _line: str = field(init=False, default="")  # the start of the log line of the name being handled

    def __post_init__(self) -> None:
        self.automated = self.config.automation  # fixed for the run: the switch is locked meanwhile

    def stop(self) -> None:
        """Stop at the next step. Called from the window's thread."""
        self._stop.set()

    def run(self) -> None:
        """The whole update. Always ends with ``view.finished``, so the window is unlocked."""
        message = tr("Atualização interrompida por um erro. {0}").format(tr(PRICES_SAVED))
        try:
            update_profits(
                self.data,
                self.names,
                thresholds=self.config.thresholds,
                blacklists=blacklists(self.config),
                io=self._io(),
                levels=self.levels,
            )
            message = tr("Atualização concluída.")
        except UpdateStopped:
            message = tr("Atualização interrompida. {0}").format(tr(PRICES_SAVED))
        except AutomationAborted as abort:
            message = tr("Automação interrompida: {0}. {1}").format(abort.reason, tr(PRICES_SAVED))
        except DataFileError as error:
            # The file is never written over (R-6)
            message = tr(
                "Erro em um arquivo de dados. A atualização foi interrompida e o arquivo abaixo não foi alterado.\n"
                "Arquivo: {0}\nProblema: {1}\n"
                "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)."
            ).format(error.path, error.detail)
        except Exception:
            logger.exception("the price update failed")
        finally:
            self.bridge.post(self.view.finished, message)

    # ---- the steps' side effects
    def _io(self) -> UpdateIO:
        return UpdateIO(
            refresh=self._refresh,
            go_to_market=self._go_to_market,
            offer_manual_entry=self._offer_manual_entry,
            notify=self._notify,
            stage=self._stage,
        )

    def _refresh(self, category: str) -> RefreshIO:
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
        if self._stop.is_set():
            raise UpdateStopped

    def _say(self, text: str) -> None:
        self.bridge.post(self.view.say, text)

    def _go_to_market(self, category: str) -> None:
        self._check()
        self._say(tr("Mercado de {0}.").format(category))
        if not self.bridge.call(self.prompts.go_to_market, category):
            raise UpdateStopped

    def _offer_manual_entry(self, category: str) -> bool:
        self._check()
        return self.bridge.call(self.prompts.offer_manual_entry, category)

    def _ask_prices(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        self._check()
        if not requests:
            return []
        answers = self.bridge.call(self.prompts.ask_prices, label, category, list(requests))
        typed = sum(answer is not None for answer in answers)
        self._say(tr("{0}: {1} de {2} preços digitados.").format(label, typed, len(answers)))
        return answers

    def _notify(self, notification: Notification) -> None:
        settings = self.config.notifications
        if settings is None:
            self._say(tr("(Notificação por e-mail não enviada: nenhum destinatário configurado em config/local.yaml.)"))
            return
        send_email_in_background(
            config=SMTPConfig(), to=list(settings.recipients), subject=notification.subject, text=notification.text
        )

    def _stage(self, stage: Stage) -> None:
        self._check()
        self._say(tr(STAGE_TEXT[stage]))

    def _session(self) -> AbstractContextManager[Session]:
        return automation.session(self.backend(), self._confirm_unverifiable, say=self._say)

    def _confirm_unverifiable(self) -> bool:
        return self.bridge.call(self.prompts.confirm_unverifiable)

    def _report_unavailable(self, error: AutomationUnavailable) -> None:
        self._say(tr("A leitura automática de preços não está disponível:"))
        for problem in error.problems:
            self._say(f"  - {problem}")
        self._say(tr("Nenhum clique ou tecla foi enviado. Os preços podem ser digitados."))

    def _progress(self, event: Event) -> None:
        """Each name on one line of the log, as in the terminal: ``[3/12] Preço de venda de [Espada]: 1.500``."""
        match event:
            case BlacklistNotice(category):
                self._say(tr("Alguns {0} estão na blacklist: seus preços são digitados.").format(category))
            case TypingNotice(category):
                self._say(tr("Leitura automática de preços desligada: digite os preços dos {0}.").format(category))
            case ItemStarted(count, total, label, name):
                self._line = f"[{count}/{total}] {label} de [{name}]: "
                self.bridge.post(self.view.progress, count, total, f"{label} de {name}")
            case PriceKept(_, price):
                self._say(self._line + format_price(price))
            case PriceRead(_, price):
                self._say(self._line + format_kamas(price))
            case ReadingSuspicious():
                self._say(self._line + tr(SUSPICIOUS_TEXT))
            case PriceNotFound(_, note):
                found = tr("não encontrado")
                self._say(self._line + (f"{found} ({note})" if note else found))
            case StepEnded():
                self._line = ""
