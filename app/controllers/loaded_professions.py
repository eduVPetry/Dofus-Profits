"""Every profession's data on one server, as the window ranks it: read together, sharing the server's
resource prices, and ranked with the player's settings."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..models.config import Config
from ..models.dofus_types import ItemId
from ..models.game_items import GameItems
from ..models.io_utils import DataFileError
from ..models.profession import AllProfessions, Profession
from ..models.professions import ALL_PROFESSIONS

Loader = Callable[[str, str, GameItems], Profession]  # (server, profession, catalogue) -> its data


class LoadedProfessions:
    """The professions read without error (``by_name``), and all of them together (``every``; None when
    there is none). ``errors`` says why the others are left out, a damaged file once."""

    def __init__(self, by_name: Mapping[str, Profession], errors: Sequence[DataFileError] = ()) -> None:
        self.by_name = dict(by_name)
        self.errors = list(errors)
        self.every: AllProfessions | None = None
        # What some profession manufactures: never listed as bought
        self._manufactured = {item for data in self.by_name.values() for item in data.recipes}
        if not self.by_name:
            return
        # The server's resource prices, one book for every profession: a price saved through
        # one is seen by the others
        shared = next(iter(self.by_name.values())).resources
        for data in self.by_name.values():
            data.resources = shared
        self.every = AllProfessions(list(self.by_name.values()))
        for data in self.by_name.values():
            data.everyone = self.every

    @classmethod
    def load(
        cls, server: str, professions: Sequence[str], game_language: str, load: Loader = Profession.load
    ) -> LoadedProfessions:
        """Read ``professions``' files on ``server``, each with ``load``. Those whose file is damaged are
        left out, and none is read without the catalogue. A damaged file is never written: it may still
        be recovered."""
        loaded: dict[str, Profession] = {}
        errors: list[DataFileError] = []
        try:
            catalogue = GameItems.load(game_language)
        except DataFileError as error:
            return cls({}, [error])
        for name in professions:
            try:
                loaded[name] = load(server, name, catalogue)
            except DataFileError as error:
                if str(error) not in map(str, errors):  # the resource file: said once
                    errors.append(error)
        return cls(loaded, errors)

    def use_settings(self, config: Config, *, recursive: bool) -> None:
        """Rank with the player's sale tax and level window, and with the ingredients of ingredients
        or not (``recursive``)."""
        for data in [*self.by_name.values(), self.every]:
            if data is not None:
                data.tax_percent = config.sale_tax_percent
                data.xp_level_window = config.xp_level_window
                data.recursive = recursive

    def chosen(self, name: str | None) -> Profession | None:
        """The data of the profession named ``name``, All professions among them; None when there is none."""
        if name is None:
            return None
        return self.every if name == ALL_PROFESSIONS else self.by_name.get(name)

    def bought(self, data: Profession, *, every_item: bool) -> set[ItemId]:
        """The ingredients nobody manufactures to list for ``data``, one of these professions: those of
        its recipes with a price (with ``every_item``, without one too); for All professions, every
        resource with a price, and with ``every_item`` every ingredient of the recipes too."""
        priced = set(data.resources.ids())
        used = data.used_as_ingredients()
        if data is self.every:
            listed = priced | used if every_item else priced
        else:
            listed = used if every_item else used & priced
        return listed - self._manufactured
