"""The professions' data read together: what is shared, what a damaged file leaves out, the player's
settings, and the ingredients nobody manufactures."""

from __future__ import annotations

import pytest
from fakes import SERVER, App, ts

from app.controllers.loaded_professions import LoadedProfessions
from app.models.path_utils import get_game_items_path, get_item_prices_path, get_resource_prices_path
from app.models.professions import ALL_PROFESSIONS


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """A smith and a tailor. The tailor's thread goes into the smith's sword; nobody manufactures the
    iron, the wool or the stone, which no recipe uses."""
    app = App(monkeypatch)
    app.write_catalogue(["Espada"], ["Linha", "Ferro", "Lã", "Pedra"])
    app.write_recipes("smith", {"Espada": {"level": 10, "recipe": {"Ferro": 2, "Linha": 1}}})
    app.write_recipes("tailor", {"Linha": {"level": 5, "recipe": {"Lã": 3}}})
    app.write_items("smith", {"Espada": {"price": 1000, "time_updated": ts(1)}})
    app.write_items("tailor", {})
    prices = {"Linha": 50, "Ferro": 10, "Pedra": 5}  # the wool's is unknown
    app.write_resources({name: {"price": price, "time_updated": ts(1)} for name, price in prices.items()})
    return app


def _load(app: App) -> LoadedProfessions:
    """The test server's professions."""
    return LoadedProfessions.load(SERVER, app.config.professions, app.config.game_language)


def test_every_profession_shares_the_servers_resource_prices(app: App) -> None:
    loaded = _load(app)
    assert list(loaded.by_name) == ["smith", "tailor"] and loaded.errors == []
    assert loaded.every is not None
    assert loaded.by_name["smith"].resources is loaded.by_name["tailor"].resources is loaded.every.resources
    assert all(data.everyone is loaded.every for data in loaded.by_name.values())


def test_a_damaged_file_leaves_out_its_profession_alone(app: App) -> None:
    path = get_item_prices_path(SERVER, "tailor")
    path.write_text("{damaged", encoding="utf-8")
    loaded = _load(app)
    assert list(loaded.by_name) == ["smith"]
    assert len(loaded.errors) == 1 and path.name in str(loaded.errors[0])
    assert path.read_text(encoding="utf-8") == "{damaged"  # it may still be recovered


def test_a_file_every_profession_reads_is_said_damaged_once(app: App) -> None:
    get_resource_prices_path(SERVER).write_text("{damaged", encoding="utf-8")
    loaded = _load(app)
    assert loaded.by_name == {} and loaded.every is None
    assert len(loaded.errors) == 1


def test_nothing_is_read_without_the_catalogue(app: App) -> None:
    get_game_items_path("pt").write_text("{damaged", encoding="utf-8")
    loaded = LoadedProfessions.load(SERVER, ["smith"], "pt", lambda *_args: pytest.fail("no profession may be read"))
    assert loaded.by_name == {} and len(loaded.errors) == 1


def test_the_profession_chosen_is_found_by_name(app: App) -> None:
    loaded = _load(app)
    assert loaded.chosen("smith") is loaded.by_name["smith"]
    assert loaded.chosen(ALL_PROFESSIONS) is loaded.every
    assert loaded.chosen("jeweller") is None and loaded.chosen(None) is None


def test_the_players_settings_reach_every_profession_and_all_of_them_together(app: App) -> None:
    loaded = _load(app)
    app.config.sale_tax_percent, app.config.xp_level_window = 7, 40
    for recursive in (False, True):
        loaded.use_settings(app.config, recursive=recursive)
        for data in [*loaded.by_name.values(), loaded.every]:
            assert data is not None
            assert (data.tax_percent, data.xp_level_window, data.recursive) == (7, 40, recursive)


@pytest.mark.parametrize(
    "profession, every_item, names",
    [
        ("smith", False, {"Ferro"}),  # the thread is the tailor's to manufacture
        ("tailor", False, set()),  # the wool has no price
        ("tailor", True, {"Lã"}),
        (ALL_PROFESSIONS, False, {"Ferro", "Pedra"}),  # a resource no recipe uses too
        (ALL_PROFESSIONS, True, {"Ferro", "Pedra", "Lã"}),
    ],
)
def test_the_ingredients_bought_are_those_nobody_manufactures(
    app: App, profession: str, every_item: bool, names: set[str]
) -> None:
    loaded = _load(app)
    data = loaded.chosen(profession)
    assert data is not None
    assert {app.name(item) for item in loaded.bought(data, every_item=every_item)} == names
