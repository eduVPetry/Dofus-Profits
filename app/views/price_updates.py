"""The price updates the player asks for: of what a tab lists (Update prices), or of what is selected in
it (Update selected).

Each is asked first, in words that say what it covers (``update_questions.py``), then run in the
background with the steps of ``app/controllers/updates.py`` (``PriceUpdate``), its progress and its log
shown in the panel under the tables. The window is told when one begins and when it has ended: it stays
locked in between, since only the update writes the prices, then ranks again with the new ones.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from PySide6.QtWidgets import QWidget

from ..controllers.updates import Reader, UpdateIO, update_profits, update_resources
from ..controllers.window_update import Bridge, PriceUpdate, Prompts, Starter, View
from ..models.config import Config, ReadingOptions
from ..models.dofus_types import ItemId
from ..models.i18n import _
from ..models.io_utils import DataFileError, data_file_error_text
from ..models.profession import Profession
from ..models.professions import ALL_PROFESSIONS
from ..services import automation
from .market_tab import MarketTab
from .status_bar import StatusBar
from .update_log import UpdateLog
from .update_panel import UpdatePanel
from .update_questions import UpdateDialogs, levels_question, nothing_at_levels, selection_question


class PriceUpdates:
    """Runs one price update at a time (``running``). ``began`` and ``ended`` are called in the window's
    thread, the second with the text that says how it went."""

    def __init__(
        self,
        config: Config,
        *,
        window: QWidget,
        panel: UpdatePanel,
        status: StatusBar,
        bridge: Bridge,
        start: Starter,
        prompts: Prompts | None,
        backend: Callable[[], automation.Backend],
        readers: Callable[[str, ReadingOptions], Mapping[str, Reader]],
        began: Callable[[], None],
        ended: Callable[[str], None],
    ) -> None:
        """``prompts`` answers the questions, or None for dialogs over ``window``. ``readers`` gives what
        reads each market's prices, by game language."""
        self.running: PriceUpdate | None = None  # the update running, if any
        self._config = config
        self._panel, self._status = panel, status
        self._bridge = bridge
        self._start = start
        self.questions = UpdateDialogs(window, config, automated=self._reading_from_game)
        self._prompts = prompts or self.questions.prompts()
        self._backend, self._readers = backend, readers
        self._began, self._ended = began, ended

    # ---- what is updated
    def update_listed(self, page: MarketTab) -> None:
        """Update prices: the items of ``page`` at the levels chosen in it, with the ingredients bought it
        lists. The search does not count."""
        levels, data = page.update_levels(self._config.xp_level_window), page.data
        if data is None or levels is None or self.running is not None:
            return
        profession = None if data.name == ALL_PROFESSIONS else page.profession.currentText()
        items, unknown = data.recipes_in_levels(*levels, kind=page.kind)
        bought = page.table.listed_bought()
        if not items and not bought:
            self._status.showMessage(nothing_at_levels(profession, levels))
            return
        question = levels_question(
            self._config, profession, levels, items=len(items), bought=len(bought), unknown=unknown
        )
        self._ask_and_update(question, data, items, bought, levels=levels)

    def update_selected(self, page: MarketTab) -> None:
        """Update selected: the items selected in ``page``, with the ingredients bought selected."""
        data, table = page.data, page.table
        selected = table.selected_items()
        items = [item for item in selected if item not in table.bought]  # those manufactured
        bought = [item for item in selected if item in table.bought]
        if data is None or not selected or self.running is not None:
            return
        question = selection_question(self._config, items=len(items), bought=len(bought))
        self._ask_and_update(question, data, items, bought)

    def _ask_and_update(
        self,
        question: str,
        data: Profession,
        items: list[ItemId],
        bought: list[ItemId],
        *,
        levels: tuple[int, int] | None = None,
    ) -> None:
        """Once ``question`` is confirmed, update the prices of ``items``, of their ingredients and of
        the ingredients ``bought``. ``levels`` is the range the items were chosen by, if any."""
        if not self._prompts.confirm_update(question) or not self._keep_listed(data, items):
            return
        config = self._config
        if not items:
            self._run(lambda io: self._update_bought(data, bought, io))
            return
        self._run(
            lambda io: update_profits(
                data,
                items,
                thresholds=config.thresholds,
                io=io,
                levels=levels,
                also_bought=bought,
                options=config.notification_options,
            )
        )

    def _update_bought(self, data: Profession, items: list[ItemId], io: UpdateIO) -> None:
        """The prices of ingredients nobody manufactures, read in their markets; recent ones are kept."""
        hours = self._config.thresholds.resource_update_hours
        update_resources(data.resources, items, catalogue=data.catalogue, io=io, max_age_hours=hours)

    def _keep_listed(self, data: Profession, items: list[ItemId]) -> bool:
        """Every item updated stays listed, even while its price is unknown.
        False when a file could not be written: the update does not start."""
        try:
            data.items.ensure_records(items)
        except DataFileError as error:
            self._panel.log.appendPlainText(data_file_error_text(error, _("The update did not start")))
            self._status.show_error(_("Error in a data file: {0}").format(error))
            return False
        return True

    # ---- the update running
    def _run(self, work: Callable[[UpdateIO], None]) -> None:
        """Run one of the shared update steps in the background, the window told first."""
        log = self._panel.log
        log.clear()
        self.running = PriceUpdate(
            config=self._config,
            work=work,
            prompts=self._prompts,
            view=View(
                say=log.appendPlainText,
                event=UpdateLog(log.appendPlainText, self._show_progress).show,
                finished=self._finished,
            ),
            bridge=self._bridge,
            backend=self._backend,
            readers=self._readers(self._config.game_language, self._config.reading_options),
        )
        self._began()
        self._start(self.running.run)

    def _reading_from_game(self) -> bool:
        """True while an update reads the prices from the game."""
        return self.running is not None and self.running.automated

    def _show_progress(self, count: int, total: int, text: str) -> None:
        """Show how far the update is, and its current step."""
        self._panel.show_step(count, total, text)
        self._status.showMessage(text)

    def stop(self) -> None:
        """Ask the running update to stop at its next step (Stop)."""
        if self.running is not None:
            self.running.stop()
            self._panel.stop.setEnabled(False)
            self._status.showMessage(_("Stopping the update…"))

    def _finished(self, text: str) -> None:
        """The update is over, as ``text`` says."""
        self.running = None
        self._ended(text)
