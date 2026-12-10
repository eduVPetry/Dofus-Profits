"""Tests of the terminal menu's flows in ``main.py``, driven by typed answers.

Each menu entry is a function: ``option1`` (Atualizar preços e calcular lucros), ``option2``
(Ver classificação de itens), ``option3`` (Ver preços de recursos), ``option4`` (Reler preços
de venda de itens) and ``option5`` (Reler preços de compra de recursos). The tests pin down
the business rules as the player sees them: what is asked, what is read, what is saved.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path

import pytest
from flow_harness import (
    NOW,
    TYPED_PRICES,
    App,
    numbers_in,
    parse_items,
    pseudo_language,
    split_ranking,
    ts,
    unknown_level_names,
    untranslated,
)

import main
from app.controllers import servers as server_controller
from app.models import i18n
from app.models.config import Blacklists, Config, Thresholds, load_config, save_state, saved_interface_language
from app.models.game_items import GameItems
from app.models.io_utils import DataFileWriteError, InvalidDataError, load_data
from app.models.numbers import format_kamas
from app.models.path_utils import get_game_items_path, get_resource_prices_path, get_state_path
from app.services.automation import AutomationAborted, StopCause
from app.services.game_api import ApiError
from app.services.market_reading import Reading
from app.views import terminal_options, terminal_settings

# ----------------------------------------------------------------------------- fixtures

SMITH_RECIPES = {
    "Espada": {"level": 10, "recipe": {"Ferro": 3, "Madeira": 2}},
    "Machado": {"level": 20, "recipe": {"Ferro": 1, "Couro": 1}},
}
TAILOR_RECIPES = {"Chapéu": {"level": 15, "recipe": {"Madeira": 5}}}


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with ferreiro's recipes and the catalogue, and no prices yet."""
    app = App(monkeypatch)
    app.write_catalogue(
        equipment=["Espada", "Machado", "Lança", "Chapéu"],
        resources=["Ferro", "Madeira", "Couro"],
    )
    app.write_recipes("smith", SMITH_RECIPES)
    app.write_recipes("tailor", TAILOR_RECIPES)
    return app


# option1's answers: profession ferreiro, manual entry, item, equipment market ready, resource market ready
OPTION1_ESPADA = ["1", "1", "[Espada]", "y", "y"]


# ============================================================================= option1: Atualizar preços e calcular lucros
def test_option1_fetches_item_and_ingredient_prices(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.market.names("equipment") == {"Espada"}
    assert app.market.names("resources") == {"Ferro", "Madeira"}
    assert set(app.clipboard.copied) == {"Espada", "Ferro", "Madeira"}
    shown = parse_items(app.displayed[-1])
    assert list(shown) == ["Espada"]
    assert (shown["Espada"].level, shown["Espada"].sell_price, shown["Espada"].craft_cost) == (10, 1000, 400)
    assert app.resources()["Ferro"] == {"price": 100, "time_updated": NOW.isoformat()}
    assert app.items("smith")["Espada"]["sell_price"] == 1000
    assert app.items("smith")["Espada"]["time_updated"] == NOW.isoformat()
    assert app.notifications == []


@pytest.mark.parametrize("interface, game, refused, typed", TYPED_PRICES)
def test_prices_are_typed_and_shown_as_each_language_writes_them(
    app: App,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    interface: str,
    game: str,
    refused: str,
    typed: str,
) -> None:
    # The window types the same texts alike (tests/test_window.py). The texts stay in English: only
    # the numbers are this test's
    numbers_in(monkeypatch, interface)
    app.config.automation = False
    app.config.game_language = game
    app.name_in(game, {"Espada": "Espada", "Ferro": "Ferro", "Madeira": "Madeira"})
    grouped = format_kamas(1500)

    app.run(terminal_options.option1, ["1", "1", "[Espada]", "y", refused, typed, "y", typed, "50"])

    assert app.items("smith")["Espada"]["sell_price"] == 1500  # the refused text asked again
    assert app.resources()["Ferro"]["price"] == 1500
    out = capsys.readouterr().out
    assert f"(e.g. 1500 or {grouped})" in out  # an example in the interface's language
    assert f"Sell price: {grouped}" in app.displayed[-1]  # shown in it


def test_option1_with_reading_off_asks_every_price_and_touches_no_game(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    # The player turned automatic reading off; each market is still named, for the user's own search
    app.config.automation = False
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}  # would be read if it were on

    app.run(terminal_options.option1, ["1", "1", "[Espada]", "y", "1.000", "y", "100", "50"])

    assert app.market.calls == [] and app.desktop.sessions == 0
    assert app.clipboard.copied == ["Espada", "Ferro", "Madeira"]
    assert app.items("smith")["Espada"]["sell_price"] == 1000
    assert {name: record["price"] for name, record in app.resources().items()} == {"Ferro": 100, "Madeira": 50}
    out = capsys.readouterr().out
    assert "Automatic price reading is off: type the equipment prices." in out
    assert "Automatic price reading is off: type the resources prices." in out
    assert "Clique na janela do Dofus" not in out
    assert app.notifications == []


def test_the_menu_switches_reading_off_and_on_for_the_next_runs(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.run(main.toggle_automation, [])

    assert main.automation_label(app.config) == "off"
    assert "automation: false\n" in get_state_path().read_text(encoding="utf-8")  # kept for the next runs
    assert "Automatic price reading is off" in capsys.readouterr().out
    app.input.push(["9"])
    main.menu(app.config)
    assert "7. Automatic price reading: off\n" in capsys.readouterr().out

    app.run(main.toggle_automation, [])

    assert main.automation_label(app.config) == "on"
    assert "automation: true\n" in get_state_path().read_text(encoding="utf-8")
    assert "Automatic price reading is on" in capsys.readouterr().out


def test_option1_reuses_fresh_prices_without_ocr(app: App) -> None:
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )
    app.write_items("smith", {"Espada": {"sell_price": 1000, "time_updated": ts(1)}})

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.market.calls == []
    shown = parse_items(app.displayed[-1])["Espada"]
    assert (shown.sell_price, shown.craft_cost) == (1000, 400)


def test_option1_refetches_only_stale_prices(app: App) -> None:
    # thresholds: items 12h, resources 2h
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(3)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )
    app.write_items("smith", {"Espada": {"sell_price": 1000, "time_updated": ts(13)}})
    app.market.prices = {"Espada": 1100, "Ferro": 120}

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.market.names() == {"Espada", "Ferro"}
    shown = parse_items(app.displayed[-1])["Espada"]
    assert (shown.sell_price, shown.craft_cost) == (1100, 3 * 120 + 2 * 50)


def test_option1_blacklisted_names_are_priced_manually(app: App) -> None:
    app.config.blacklists = {"pt": Blacklists(equipment=["Espada"], resources=["Ferro"])}
    app.market.prices = {"Madeira": 50}

    app.run(
        terminal_options.option1,
        [
            "1",
            "1",
            "[Espada]",
            "y",
            app.price_from_clipboard({"Espada": 1000}),
            "y",
            app.price_from_clipboard({"Ferro": 100}),
        ],
    )

    assert app.market.names() == {"Madeira"}  # blacklisted names never go through OCR: searching for them is unreliable
    shown = parse_items(app.displayed[-1])["Espada"]
    assert (shown.sell_price, shown.craft_cost) == (1000, 400)
    assert app.resources()["Ferro"]["price"] == 100


def test_option1_ocr_failure_can_be_entered_manually(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100}  # Madeira cannot be read

    app.run(terminal_options.option1, [*OPTION1_ESPADA, "y", app.price_from_clipboard({"Madeira": 50})])

    assert parse_items(app.displayed[-1])["Espada"].craft_cost == 400
    assert app.resources()["Madeira"]["price"] == 50


def test_option1_level_range_selects_items_from_recipes(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}

    # level range 1-15 matches Espada (10) but not Machado (20); "y" confirms
    app.run(terminal_options.option1, ["1", "2", "1-15", "y", "y", "y"])

    assert list(parse_items(app.displayed[-1])) == ["Espada"]


def test_option1_prompts_for_and_saves_a_missing_recipe(app: App) -> None:
    app.set_level("Lança", 35)
    app.market.prices = {"Lança": 900, "Ferro": 100, "Couro": 30}

    # The recipe is asked for and saved; the level is not asked: it is the item's, in the catalogue
    app.run(terminal_options.option1, ["1", "1", "[Lança]", "[Ferro] [Couro]", "2 1", "y", "y"])

    shown = parse_items(app.displayed[-1])["Lança"]
    assert (shown.level, shown.sell_price, shown.craft_cost) == (35, 900, 230)
    assert app.recipes("smith")["Lança"] == {"recipe": {"Ferro": 2, "Couro": 1}}

    # used as before on the next run: no recipe prompt
    app.run(terminal_options.option1, ["1", "1", "[Lança]", "y", "y"])


def test_option1_recipe_ingredients_must_be_items_of_the_catalogue(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.market.prices = {"Lança": 900, "Ferro": 100, "Couro": 30}

    # An unknown ingredient, then one typed twice: the ingredients are asked again each time
    app.run(
        terminal_options.option1,
        ["1", "1", "[Lança]", "[Ferro] [Cobre]", "[Ferro] [ferro]", "[ferro] [couro]", "2 1", "y", "y"],
    )

    assert app.recipes("smith")["Lança"] == {"recipe": {"Ferro": 2, "Couro": 1}}
    out = capsys.readouterr().out
    assert "[Cobre] is not in the game's catalogue" in out
    assert out.count("Each resource of the recipe must be an item of the catalogue, only once.") == 2


def test_option1_skips_names_not_in_the_catalogue(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.run(terminal_options.option1, ["1", "1", "[Espadaa]"])

    assert "[Espadaa] is not in the game's catalogue: check the name. Skipped." in capsys.readouterr().out
    assert app.market.calls == [] and app.displayed == [] and app.items("smith") == {}


def test_option1_recipe_entry_survives_bad_quantities(app: App) -> None:
    app.market.prices = {"Lança": 900, "Ferro": 100, "Couro": 30}

    # "2 x" must not crash the whole flow: it is explained and asked again
    app.run(terminal_options.option1, ["1", "1", "[Lança]", "[Ferro] [Couro]", "2 x", "2", "2  1", "y", "y"])

    assert app.recipes("smith")["Lança"] == {"recipe": {"Ferro": 2, "Couro": 1}}


def test_option1_level_range_skips_recipes_without_a_level(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_recipes("smith", {**SMITH_RECIPES, "Lança": {"recipe": {"Ferro": 1}}})
    app.market.prices = {"Espada": 1000, "Machado": 500, "Ferro": 100, "Madeira": 50, "Couro": 30}

    app.run(terminal_options.option1, ["1", "2", "1-200", "y", "y", "y"])

    # The highest level first, as the API lists the recipes
    assert list(parse_items(app.displayed[-1])) == ["Machado", "Espada"]
    assert "1 smith recipe(s) without a known level" in capsys.readouterr().out


def test_option1_notifies_when_more_than_20_names_were_read(app: App) -> None:
    ingredients = [f"Recurso {i:02d}" for i in range(21)]
    app.write_catalogue(equipment=["Martelo"], resources=ingredients)
    app.write_recipes("smith", {"Martelo": {"level": 50, "recipe": dict.fromkeys(ingredients, 1)}})
    app.market.prices = {"Martelo": 5000, **dict.fromkeys(ingredients, 10)}

    app.run(terminal_options.option1, ["1", "1", "[Martelo]", "y", "y"])

    assert len(app.notifications) == 1
    assert app.notifications[0]["message"].startswith("Resources (smith): 21 prices read.")
    assert app.notifications[0]["settings"].topic == "dofus-profits-teste"


def _martelo_with_ingredients(app: App, count: int) -> None:
    """Martelo (level 50), made of ``count`` resources that all read 10 kamas."""
    ingredients = [f"Recurso {i:02d}" for i in range(count)]
    app.write_catalogue(equipment=["Martelo"], resources=ingredients)
    app.write_recipes("smith", {"Martelo": {"level": 50, "recipe": dict.fromkeys(ingredients, 1)}})
    app.market.prices = {"Martelo": 5000, **dict.fromkeys(ingredients, 10)}


@pytest.mark.parametrize("read, mails", [(20, 0), (21, 1)])
def test_option1_notifies_only_after_more_than_20_readings(app: App, read: int, mails: int) -> None:
    _martelo_with_ingredients(app, read)

    app.run(terminal_options.option1, ["1", "1", "[Martelo]", "y", "y"])

    assert len(app.notifications) == mails


@pytest.mark.parametrize(
    "entry, text",
    [
        (["1", "[Martelo]"], "Resources (smith): 21 prices read."),
        (["2", "40-60", "y"], "Resources (smith, levels 40-60): 21 prices read."),
    ],
    ids=["names", "level-range"],
)
def test_option1_notification_says_what_was_read(app: App, entry: list[str], text: str) -> None:
    _martelo_with_ingredients(app, 21)

    app.run(terminal_options.option1, ["1", *entry, "y", "y"])

    (sent,) = app.notifications
    # Martelo: 5000 - 100 tax - 210 cost = 4690 (ROI 2.233 %, as Portuguese groups it)
    assert sent["title"] == "Smith: update finished"
    assert sent["message"] == f"{text}\nMost profitable:\n• Martelo: 4,690 profit (ROI 2,233%)"
    assert sent["urgent"] is False  # nothing left for the player to do


def test_option1_without_a_topic_sends_no_notification(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.config.notifications = None  # no config/local.yaml: there is no default topic
    names = [f"Recurso {i:02}" for i in range(21)]
    app.write_catalogue(["Espada"], names)
    app.write_recipes("smith", {"Espada": {"level": 10, "recipe": dict.fromkeys(names, 1)}})
    app.write_items("smith", {"Espada": {"sell_price": 1000, "time_updated": ts(1)}})
    app.market.prices = dict.fromkeys(names, 10)

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.notifications == []
    assert "no ntfy topic set" in capsys.readouterr().out


def test_prices_reused_from_the_cache_do_not_count_for_the_notification(app: App) -> None:
    ingredients = [f"Recurso {i:02d}" for i in range(25)]
    app.write_catalogue(equipment=["Martelo"], resources=ingredients)
    app.write_recipes("smith", {"Martelo": {"level": 50, "recipe": dict.fromkeys(ingredients, 1)}})
    app.write_items("smith", {"Martelo": {"sell_price": 5000, "time_updated": ts(0)}})
    app.write_resources({n: {"price": 10, "time_updated": ts(0)} for n in ingredients[1:]})
    app.market.prices = {ingredients[0]: 10}

    app.run(terminal_options.option1, ["1", "1", "[Martelo]", "y", "y"])

    assert len(app.market.calls) == 1 and app.notifications == []


def test_option1_recomputes_items_of_other_professions(app: App) -> None:
    app.write_items("tailor", {"Chapéu": {"sell_price": 400, "time_updated": ts(1)}})
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(3)}}
    )
    app.market.prices = {"Espada": 1000, "Madeira": 60}

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.view(profession_choice="2")["Chapéu"].craft_cost == 5 * 60


def test_option1_profit_includes_sale_tax(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}

    app.run(terminal_options.option1, OPTION1_ESPADA)

    # 1000 - ceil(2% of 1000) - 400
    assert parse_items(app.displayed[-1])["Espada"].profit == 1000 - 20 - 400


def test_option1_declined_ocr_failure_is_not_stored_as_a_price(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100}

    app.run(terminal_options.option1, [*OPTION1_ESPADA, "n"])

    assert app.resources().get("Madeira", {}).get("price") is None


def test_option1_retries_ocr_failure_on_next_run(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100}
    app.run(terminal_options.option1, [*OPTION1_ESPADA, "n"])

    app.clock.advance(minutes=30)  # well within the 2h resource threshold
    app.market.calls.clear()
    app.market.prices["Madeira"] = 50
    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.market.names() == {"Madeira"}


def test_option1_declined_item_ocr_failure_is_not_stored_as_a_price(app: App) -> None:
    app.market.prices = {"Ferro": 100, "Madeira": 50}  # Espada cannot be read

    app.run(terminal_options.option1, ["1", "1", "[Espada]", "y", "n", "y"])

    assert app.items("smith").get("Espada", {}).get("sell_price") is None


def test_option1_recomputes_other_items_of_the_same_profession(app: App) -> None:
    app.write_items("smith", {"Machado": {"sell_price": 500, "time_updated": ts(1)}})
    app.write_resources(
        {
            "Ferro": {"price": 100, "time_updated": ts(3)},  # stale -> refetched at 200
            "Madeira": {"price": 50, "time_updated": ts(1)},
            "Couro": {"price": 10, "time_updated": ts(1)},
        }
    )
    app.market.prices = {"Espada": 1000, "Ferro": 200}

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.view()["Machado"].craft_cost == 200 + 10


def test_option1_interrupt_keeps_prices_already_read(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    app.market.interrupt_on_call = 2  # Espada is read, then Ctrl+C during the first ingredient

    with contextlib.suppress(KeyboardInterrupt):
        app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.items("smith").get("Espada", {}).get("sell_price") == 1000


def test_option1_shows_incomplete_calculation_when_an_ingredient_price_is_unknown(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100}  # Madeira cannot be read; the user declines manual entry

    app.run(terminal_options.option1, [*OPTION1_ESPADA, "n"])

    shown = parse_items(app.displayed[-1])["Espada"]
    assert (shown.sell_price, shown.craft_cost, shown.profit) == (1000, None, None)
    assert shown.missing == ["[Madeira]"]


def test_option1_skipped_blacklisted_price_stays_unknown(app: App) -> None:
    app.config.blacklists = {"pt": Blacklists(equipment=["Espada"])}
    app.market.prices = {"Ferro": 100, "Madeira": 50}

    app.run(terminal_options.option1, ["1", "1", "[Espada]", "y", "", "y"])  # empty answer = skip

    assert app.items("smith")["Espada"] == {}  # still listed, no price stored: an unknown price is never written
    assert parse_items(app.displayed[-1])["Espada"].missing == ["sell price"]


# ============================================================================= option2: Ver classificação de itens
@pytest.fixture
def mixed(app: App) -> App:
    """Espada complete; Machado has a sell price but its ingredient Couro is unknown."""
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )
    app.write_items(
        "smith",
        {
            "Machado": {"sell_price": 5000, "time_updated": ts(1)},
            "Espada": {"sell_price": 1000, "time_updated": ts(1)},
        },
    )
    return app


@pytest.mark.parametrize("sort_option", ["1", "3", "5"])
def test_option2_incomplete_items_are_listed_after_profit_rankings(mixed: App, sort_option: str) -> None:
    mixed.run(terminal_options.option2, ["1", sort_option, "1-200"])

    assert split_ranking(mixed.displayed[-1]) == (["Espada"], ["Machado"])
    assert parse_items(mixed.displayed[-1])["Machado"].missing == ["[Couro]"]


def test_option2_level_sort_keeps_incomplete_items_in_place(mixed: App) -> None:
    mixed.run(terminal_options.option2, ["1", "2", "1-200"])

    assert split_ranking(mixed.displayed[-1]) == (["Espada", "Machado"], [])
    assert parse_items(mixed.displayed[-1])["Machado"].profit is None


def test_option2_profit_ranking_excludes_incomplete_xp_items(mixed: App) -> None:
    mixed.run(terminal_options.option2, ["1", "7", "25"])

    assert split_ranking(mixed.displayed[-1]) == (["Espada"], ["Machado"])


def test_option3_lists_unknown_prices_last(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_resources({"Ferro": {"price": 0, "time_updated": ts(1)}, "Madeira": {"price": 5, "time_updated": ts(1)}})

    app.run(terminal_options.option3, ["2"])

    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[")]
    assert lines == ["[Madeira]: 5", "[Ferro]: unknown"]


@pytest.mark.parametrize("sort_option, extra", [("1", "1-200"), ("2", "1-200"), ("7", "25")])
def test_option2_items_with_unknown_level_get_their_own_block(mixed: App, sort_option: str, extra: str) -> None:
    # No level prompt; the calculation is not blocked, only level placement is
    mixed.write_recipes("smith", {**SMITH_RECIPES, "Lança": {"recipe": {"Ferro": 1}}})
    mixed.write_items("smith", {**mixed.items("smith"), "Lança": {"sell_price": 300, "time_updated": ts(1)}})

    mixed.run(terminal_options.option2, ["1", sort_option, extra])

    assert "Lança" not in split_ranking(mixed.displayed[-1])[0]
    assert unknown_level_names(mixed.displayed[-1]) == ["Lança"]
    shown = parse_items(mixed.displayed[-1])["Lança"]
    assert (shown.level, shown.profit) == (None, 300 - 6 - 100)


def test_option2_does_not_ask_for_missing_levels(mixed: App) -> None:
    mixed.write_recipes("smith", {"Espada": {"recipe": {"Ferro": 3, "Madeira": 2}}})
    mixed.run(terminal_options.option2, ["1", "1", "1-200"])  # would fail on an unexpected "Level of [...]" prompt
    assert unknown_level_names(mixed.displayed[-1]) == ["Espada"]
    # The level is the item's, in the catalogue: an item without a recipe keeps it, and is incomplete
    assert split_ranking(mixed.displayed[-1]) == ([], ["Machado"])
    assert parse_items(mixed.displayed[-1])["Machado"].missing == ["recipe"]


# ============================================================================= option3: Ver preços de recursos
@pytest.mark.parametrize(
    "sort_option, expected",
    [("1", ["Couro", "Ferro", "Madeira"]), ("2", ["Madeira", "Couro", "Ferro"])],
    ids=["by-name", "by-price"],
)
def test_option3_lists_resources(
    app: App, capsys: pytest.CaptureFixture[str], sort_option: str, expected: list[str]
) -> None:
    app.write_resources(
        {
            "Ferro": {"price": 1500, "time_updated": ts(1)},
            "Madeira": {"price": 5, "time_updated": ts(1)},
            "Couro": {"price": 30, "time_updated": ts(1)},
        }
    )

    app.run(terminal_options.option3, [sort_option])

    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[")]
    assert [line.split("]")[0][1:] for line in lines] == expected
    assert "[Ferro]: 1,500" in lines


# ============================================================================= option4: Reler preços de venda de itens
OPTION4_ESPADA = ["1", "[Espada]", "y"]


@pytest.fixture
def priced(app: App) -> App:
    """``app`` with recent resource prices."""
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )
    app.write_items("smith", {"Espada": {"sell_price": 900, "time_updated": ts(1)}})
    return app


def test_option4_reads_price_even_when_fresh(priced: App) -> None:
    # Rereading is for prices the player believes are wrong: a recent price is read again too
    priced.market.prices = {"Espada": 1000}

    priced.run(terminal_options.option4, OPTION4_ESPADA)

    assert priced.market.names() == {"Espada"}
    assert priced.items("smith")["Espada"]["sell_price"] == 1000
    assert priced.items("smith")["Espada"]["time_updated"] == NOW.isoformat()
    shown = parse_items(priced.displayed[-1])["Espada"]
    assert (shown.sell_price, shown.craft_cost) == (1000, 400)


def test_option4_blacklisted_item_is_priced_manually(priced: App) -> None:
    priced.config.blacklists = {"pt": Blacklists(equipment=["Espada"])}

    priced.run(terminal_options.option4, [*OPTION4_ESPADA, priced.price_from_clipboard({"Espada": 1234})])

    assert priced.market.calls == []
    assert priced.items("smith")["Espada"]["sell_price"] == 1234


def test_option4_prices_an_item_without_a_record(app: App) -> None:
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )
    app.market.prices = {"Espada": 1000}

    app.run(terminal_options.option4, OPTION4_ESPADA)

    assert app.items("smith")["Espada"]["sell_price"] == 1000


def test_option4_saves_a_recipe_entered_by_the_user(priced: App) -> None:
    priced.write_items("smith", {"Lança": {"sell_price": 800, "time_updated": ts(1)}})
    priced.market.prices = {"Lança": 900}
    priced.run(
        terminal_options.option4, ["1", "[Lança]", "[Ferro] [Madeira]", "2 1", "y"]
    )  # recipe saved; no level prompt

    assert priced.recipes("smith")["Lança"] == {"recipe": {"Ferro": 2, "Madeira": 1}}
    shown = parse_items(priced.displayed[-1])["Lança"]
    assert (shown.level, shown.craft_cost) == (None, 2 * 100 + 50)  # the catalogue gives Lança no level

    # second run: no recipe prompt expected
    priced.run(terminal_options.option4, ["1", "[Lança]", "y"])


def test_option4_ocr_failure_keeps_existing_price_when_skipped(priced: App) -> None:
    # Report the failure, offer manual entry at the end; an empty answer keeps the previous valid price
    priced.run(terminal_options.option4, [*OPTION4_ESPADA, "y", ""])  # Espada cannot be read

    assert priced.items("smith")["Espada"]["sell_price"] == 900
    assert priced.items("smith")["Espada"]["time_updated"] == ts(1)  # not touched
    assert parse_items(priced.displayed[-1])["Espada"].sell_price == 900


def test_option4_ocr_failure_saves_the_manual_price(priced: App) -> None:
    priced.run(terminal_options.option4, [*OPTION4_ESPADA, "y", "1.250"])

    assert priced.items("smith")["Espada"] == {"sell_price": 1250, "time_updated": NOW.isoformat()}


def test_option4_ocr_failure_without_record_leaves_price_unknown(app: App) -> None:
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )

    # zero and a decimal are rejected (not stored); then the user skips
    app.run(terminal_options.option4, [*OPTION4_ESPADA, "y", "0", "1.5", ""])

    assert app.items("smith")["Espada"] == {}  # listed, price unknown
    shown = parse_items(app.displayed[-1])["Espada"]
    assert (shown.sell_price, shown.craft_cost, shown.profit) == (None, 400, None)
    assert shown.missing == ["sell price"]


def test_option4_ocr_failure_without_record_saves_the_manual_price(app: App) -> None:
    app.run(terminal_options.option4, [*OPTION4_ESPADA, "y", "800"])

    assert app.items("smith")["Espada"]["sell_price"] == 800


def test_option4_manual_entry_may_be_declined(priced: App) -> None:
    priced.run(terminal_options.option4, [*OPTION4_ESPADA, "n"])  # Espada cannot be read; no price asked

    assert priced.items("smith")["Espada"] == {"sell_price": 900, "time_updated": ts(1)}


def test_option4_asks_for_unread_prices_after_each_market_as_option1(app: App) -> None:
    # Rereading items asks for the unread prices the same way as the other updates
    app.write_catalogue(equipment=["Espada"], resources=["Tábua"])
    app.write_recipes("smith", {"Espada": {"recipe": {"Ferro": 1}}, "Tábua": {"recipe": {"Ferro": 1}}})
    # neither price can be read: each market is confirmed ("y"), read, then its question answered
    app.run(terminal_options.option4, ["1", "[Espada] [Tábua]", "y", "y", "950", "y", "y", "30"])

    assert app.market.calls == [("equipment", "Espada"), ("resources", "Tábua")]
    assert {name: record["sell_price"] for name, record in app.items("smith").items()} == {
        "Espada": 950,
        "Tábua": 30,
    }
    assert [prompt for prompt in app.input.prompts if "?" in prompt] == [
        "Ready to start reading the equipment prices? [Enter y/Y] ",
        "The prices of some equipment were not found. Type them by hand? [Y/N] ",
        "Ready to start reading the resources prices? [Enter y/Y] ",
        "The prices of some resources were not found. Type them by hand? [Y/N] ",
    ]


def test_option4_does_not_notify(priced: App) -> None:
    # Rereading is a correction, not a long run left alone: it sends no notification
    priced.market.prices = {"Espada": 1000}
    priced.run(terminal_options.option4, OPTION4_ESPADA)
    assert priced.notifications == []


def test_option4_reads_each_item_in_its_own_market(app: App) -> None:
    app.write_catalogue(equipment=["Espada"], resources=["Tábua"], consumables=["Pão"])
    names = ["Pão", "Espada", "Tábua"]
    app.write_recipes("smith", {n: {"recipe": {"Ferro": 1}} for n in names})
    app.config.blacklists = {"pt": Blacklists(consumables=["Pão"])}
    app.market.prices = {"Espada": 1000, "Tábua": 30}

    typed = "[pao] [Espada] [Tábua]"
    app.run(terminal_options.option4, ["1", typed, "y", "y", "y", app.price_from_clipboard({"Pão": 15})])

    # The markets in the order they are read: equipment, resources, consumables
    assert app.market.calls == [("equipment", "Espada"), ("resources", "Tábua")]
    stored = app.items("smith")
    assert {n: stored[n]["sell_price"] for n in names} == {"Pão": 15, "Espada": 1000, "Tábua": 30}
    assert list(parse_items(app.displayed[-1])) == names


def test_a_name_of_two_items_means_the_one_the_profession_crafts(app: App) -> None:
    # Gultar is an equipment and a consumable; ferreiro crafts the consumable one
    equipment = app.add_item("Gultar", "equipment", level=30)
    consumable = app.add_item("Gultar", "consumables", level=60)
    app.write_recipes("smith", {**SMITH_RECIPES, consumable: {"level": 60, "recipe": {"Ferro": 1}}})
    app.market.prices = {"Gultar": 2000}

    app.run(terminal_options.option4, ["1", "[Gultar]", "y"])  # nothing asked about which Gultar

    assert app.market.calls == [("consumables", "Gultar")]
    assert app.items_by_id("smith") == {consumable: {"sell_price": 2000, "time_updated": NOW.isoformat()}}
    assert equipment not in app.items_by_id("smith")


def test_a_name_of_two_items_the_profession_crafts_asks_which_one(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    low = app.add_item("Gultar", "equipment", level=30, kind="Espada")
    high = app.add_item("Gultar", "equipment", level=60, kind="Espada")
    app.write_recipes(
        "smith", {low: {"level": 30, "recipe": {"Ferro": 1}}, high: {"level": 60, "recipe": {"Ferro": 2}}}
    )
    app.write_resources({"Ferro": {"price": 10, "time_updated": ts(1)}})

    # The second one; shared by two equipments, its price is typed: the market's search would show either
    app.run(terminal_options.option4, ["1", "[gultar]", "2", "y", "900"])

    assert (
        "[gultar] is the name of 2 items. Which one?\n"
        "1. Gultar (level 30, Espada)\n"
        "2. Gultar (level 60, Espada)\n"
        "3. None (skip [gultar])\n"
    ) in capsys.readouterr().out
    assert app.market.calls == []
    assert app.items_by_id("smith") == {high: {"sell_price": 900, "time_updated": NOW.isoformat()}}
    assert "[Gultar (level 60)]" in app.displayed[-1]  # its level tells it from the other


def test_choosing_none_of_the_items_of_a_name_leaves_it_out(app: App) -> None:
    for level in (30, 60):
        app.add_item("Gultar", "equipment", level=level)

    app.run(terminal_options.option4, ["1", "[Gultar]", "3"])

    assert app.market.calls == [] and app.displayed == [] and app.items("smith") == {}


def test_items_of_the_same_name_level_and_type_are_told_apart_by_id(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    first = app.add_item("Crocálibur", "equipment", level=100, kind="Espada")
    second = app.add_item("Crocálibur", "equipment", level=100, kind="Espada")

    app.run(terminal_options.option4, ["1", "[Crocálibur]", "3"])

    out = capsys.readouterr().out
    assert f"1. Crocálibur (level 100, Espada, id {first})\n2. Crocálibur (level 100, Espada, id {second})\n" in out


# ============================================================================= option5: Reler preços de compra de recursos
def test_option5_updates_resources_and_dependent_items_in_all_professions(app: App) -> None:
    app.write_items("smith", {"Espada": {"sell_price": 1000, "time_updated": ts(1)}})
    app.write_items("tailor", {"Chapéu": {"sell_price": 400, "time_updated": ts(1)}})
    app.write_resources({"Ferro": {"price": 100, "time_updated": ts(1)}})  # fresh, still re-read (no freshness rule)
    app.market.prices = {"Ferro": 120, "Madeira": 60}

    app.run(terminal_options.option5, ["[Ferro] [Madeira]"])

    assert app.market.names("resources") == {"Ferro", "Madeira"}
    assert app.resources()["Ferro"] == {"price": 120, "time_updated": NOW.isoformat()}
    assert app.view("1")["Espada"].craft_cost == 3 * 120 + 2 * 60
    assert app.view("2")["Chapéu"].craft_cost == 5 * 60


def test_option5_notifies_when_the_game_loses_the_focus(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.market.prices = {"Ferro": 120, "Madeira": 60}
    read = app.market._fetch

    def read_then_lose_the_focus(category: str, name: str) -> Reading:
        reading = read(category, name)
        app.desktop.focused = None  # another window comes to the front while the player is away
        return reading

    monkeypatch.setattr(app.market, "_fetch", read_then_lose_the_focus)

    with pytest.raises(AutomationAborted, match="lost the focus"):
        app.run(terminal_options.option5, ["[Ferro] [Madeira]"])

    (stopped,) = app.notifications
    assert stopped["title"] == "Price reading stopped"
    assert "Prices read and saved before the stop: 1." in stopped["message"]
    assert stopped["urgent"] is True
    assert app.resources()["Ferro"]["price"] == 120  # read before the stop, and kept


def test_option5_stopped_with_the_abort_key_sends_nothing(app: App) -> None:
    app.market.prices = {"Ferro": 120, "Madeira": AutomationAborted("F8 key pressed", StopCause.ABORT_KEY)}

    with pytest.raises(AutomationAborted, match="F8"):
        app.run(terminal_options.option5, ["[Ferro] [Madeira]"])

    assert app.notifications == []


def test_option5_uses_the_catalogue_spelling(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_catalogue(equipment=["Espada"], resources=["Lã celeste"])
    app.write_resources({"Lã celeste": {"price": 100, "time_updated": ts(1)}})
    app.market.prices = {"Lã celeste": 150}

    app.run(terminal_options.option5, ["[la CELESTE ]"])

    assert {n: r["price"] for n, r in app.resources().items()} == {"Lã celeste": 150}
    assert "is in the catalogue as [Lã celeste]" in capsys.readouterr().out


def test_option5_blacklist_applies_however_the_name_is_typed(app: App) -> None:
    app.write_catalogue(equipment=["Espada"], resources=["Ferro"])
    app.config.blacklists = {"pt": Blacklists(resources=["Ferro"])}

    app.run(terminal_options.option5, ["[ferro]", app.price_from_clipboard({"Ferro": 120})])

    assert app.market.calls == [] and app.resources()["Ferro"]["price"] == 120


@pytest.mark.parametrize(
    ("answers", "message"),
    [(["[Fero]"], "[Fero] is not in the game's catalogue"), (["[pa]", "3"], "[pa] is the name of 2 items")],
    ids=["unknown", "none-of-two"],
)
def test_option5_skips_unknown_names_and_names_whose_item_is_not_chosen(
    app: App, capsys: pytest.CaptureFixture[str], answers: list[str], message: str
) -> None:
    app.write_catalogue(equipment=["Espada"], resources=["Ferro", "Pá", "Pa"])

    app.run(terminal_options.option5, answers)

    assert app.desktop.sessions == 0 and app.resources() == {}
    assert message in capsys.readouterr().out


def test_option5_a_name_like_two_reads_the_one_chosen(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_catalogue(equipment=["Espada"], resources=["Ferro", "Pá", "Pa"])
    app.market.prices = {"Pá": 25}

    app.run(terminal_options.option5, ["[pa]", "2"])  # case and accents aside, it is Pa or Pá

    assert "1. Pa (unknown level)\n2. Pá (unknown level)\n" in capsys.readouterr().out
    assert app.market.calls == [("resources", "Pá")]
    assert {name: record["price"] for name, record in app.resources().items()} == {"Pá": 25}


def test_option5_blacklisted_resource_is_priced_manually(app: App) -> None:
    app.config.blacklists = {"pt": Blacklists(resources=["Ferro"])}
    app.market.prices = {"Madeira": 60}

    app.run(terminal_options.option5, ["[Ferro] [Madeira]", app.price_from_clipboard({"Ferro": 120})])

    assert app.market.names() == {"Madeira"}
    assert app.resources()["Ferro"]["price"] == 120


def test_option5_ocr_failure_can_be_entered_manually(app: App) -> None:
    app.market.prices = {"Ferro": 120}

    app.run(terminal_options.option5, ["[Ferro] [Madeira]", "y", app.price_from_clipboard({"Madeira": 60})])

    assert app.resources()["Madeira"]["price"] == 60


def test_option5_declined_ocr_failure_is_not_stored_as_a_price(app: App) -> None:
    app.market.prices = {"Ferro": 120}

    app.run(terminal_options.option5, ["[Ferro] [Madeira]", "n"])

    assert app.resources().get("Madeira", {}).get("price") is None


def test_option5_interrupt_keeps_prices_already_read(app: App) -> None:
    app.market.prices = {"Ferro": 120, "Madeira": 60, "Couro": 30}
    app.market.interrupt_on_call = 3

    with contextlib.suppress(KeyboardInterrupt):
        app.run(terminal_options.option5, ["[Ferro] [Madeira] [Couro]"])

    read_before_interrupt = [name for _, name in app.market.calls[:2]]
    stored = app.resources()
    assert {n: stored.get(n, {}).get("price") for n in read_before_interrupt} == {
        n: app.market.prices[n] for n in read_before_interrupt
    }


# ============================================================================= All professions
ALL = "3"  # after the smith and the tailor


def test_all_professions_ranks_every_professions_items(app: App) -> None:
    app.write_items("smith", {"Espada": {}, "Machado": {}})
    app.write_items("tailor", {"Chapéu": {}})

    app.run(terminal_options.option2, [ALL, "2", "1-200"])  # by level

    assert split_ranking(app.displayed[-1])[0] == ["Espada", "Chapéu", "Machado"]


def test_all_professions_offers_no_xp_sort(app: App) -> None:
    app.run(terminal_options.option2, [ALL, "6"])  # the XP sorts would be 6 and 7: 6 is Back

    menu = app.input.prompts[1]
    assert "Craft cost/XP" not in menu and "Profit*XP" not in menu
    assert "6. Back" in menu and "choose a single profession" in menu
    assert app.displayed == []


def test_all_professions_updates_a_level_range_each_price_in_its_own_file(app: App) -> None:
    app.market.prices = {"Espada": 1000, "Chapéu": 700, "Machado": 900, "Ferro": 100, "Madeira": 50, "Couro": 10}

    app.run(terminal_options.option1, [ALL, "2", "1-30", "y", "y", "y"])

    assert app.market.names("equipment") == {"Espada", "Machado", "Chapéu"}
    assert set(app.items("smith")) == {"Espada", "Machado"}
    assert app.items("tailor")["Chapéu"]["sell_price"] == 700
    assert parse_items(app.displayed[-1])["Chapéu"].craft_cost == 5 * 50


def test_all_professions_count_the_recipes_left_out_in_every_profession(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.write_recipes("tailor", {**TAILOR_RECIPES, "Lança": {"recipe": {"Ferro": 1}}})  # no level

    app.run(terminal_options.option1, [ALL, "2", "100-200"])

    out = capsys.readouterr().out
    assert "1 recipe(s) without a known level are left out of the range." in out
    assert "There are no items of level 100-200 in any profession." in out
    assert app.market.calls == []


def test_all_professions_stop_when_every_item_is_skipped(app: App) -> None:
    app.run(terminal_options.option1, [ALL, "1", "[Lança]"])

    assert app.market.calls == [] and app.displayed == []


def test_all_professions_skip_an_item_no_profession_has(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.market.prices = {"Chapéu": 700}

    app.run(terminal_options.option4, [ALL, "[Lança] [Chapéu]", "y"])  # no recipe asked for Lança

    assert "No profession has the recipe of [Lança]" in capsys.readouterr().out
    assert app.market.names() == {"Chapéu"}
    assert app.items("tailor")["Chapéu"]["sell_price"] == 700
    assert "Lança" not in app.items("smith")


def test_all_professions_ask_the_recipe_of_an_item_priced_without_one(app: App) -> None:
    app.write_items("tailor", {"Lança": {"sell_price": 800, "time_updated": ts(1)}})
    app.market.prices = {"Lança": 900}

    app.run(terminal_options.option4, [ALL, "[Lança]", "[Madeira]", "4", "y"])

    assert app.recipes("tailor")["Lança"] == {"recipe": {"Madeira": 4}}  # with the profession that prices it
    assert "Lança" not in app.recipes("smith")
    assert app.items("tailor")["Lança"]["sell_price"] == 900


# ============================================================================= automation safety
def test_unavailable_automation_falls_back_to_manual_entry(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.desktop.problem_list = ["Tesseract OCR not found"]
    app.market.prices = {"Ferro": 120, "Madeira": 60}

    # nothing is read; the usual "not found" prompt offers manual entry for every name
    app.run(terminal_options.option5, ["[Ferro] [Madeira]", "y", "130", ""])

    assert app.market.calls == []  # no automated input at all
    assert app.resources()["Ferro"]["price"] == 130
    assert "Madeira" not in app.resources()  # skipped: stays unknown
    out = capsys.readouterr().out
    assert "Tesseract OCR not found" in out
    assert "No click or key was sent" in out


def test_option4_unavailable_automation_offers_each_price(priced: App) -> None:
    priced.desktop.problem_list = ["sem DISPLAY"]

    priced.run(terminal_options.option4, [*OPTION4_ESPADA, "y", "1.100"])

    assert priced.market.calls == []
    assert priced.items("smith")["Espada"]["sell_price"] == 1100


def test_option4_asks_only_after_reading_every_item(priced: App) -> None:
    priced.write_recipes("smith", {**SMITH_RECIPES})
    priced.market.prices = {"Machado": 700}  # Espada, read first, cannot be read

    def offered_after_both_were_read(prompt: str) -> str:
        assert "were not found" in prompt
        assert [name for _, name in priced.market.calls] == ["Espada", "Machado"]
        assert priced.desktop.closed == 1  # the automation session has ended
        return "y"

    priced.run(terminal_options.option4, ["1", "[Espada] [Machado]", "y", offered_after_both_were_read, "950"])

    assert priced.items("smith")["Espada"]["sell_price"] == 950
    assert priced.items("smith")["Machado"]["sell_price"] == 700


def test_abort_mid_batch_keeps_prices_already_read(app: App) -> None:
    app.market.prices = {"Couro": 30, "Ferro": 120, "Madeira": 60}
    original_fetch = app.market._fetch

    def fetch_then_move_to_corner(category: str, name: str) -> Reading:
        if len(app.market.calls) == 2:
            app.desktop.position = (0, 0)  # the user throws the mouse into the corner
        return original_fetch(category, name)

    app.market._fetch = fetch_then_move_to_corner  # type: ignore[method-assign]

    with pytest.raises(AutomationAborted):
        app.run(terminal_options.option5, ["[Couro] [Ferro] [Madeira]"])

    assert {n: r["price"] for n, r in app.resources().items()} == {"Couro": 30, "Ferro": 120}
    assert not app.desktop.listening  # session closed
    assert app.desktop.clipboard_writes == ["texto do usuário"]  # clipboard restored


def test_batch_restores_the_clipboard(priced: App) -> None:
    priced.market.prices = {"Espada": 1000}
    priced.run(terminal_options.option4, OPTION4_ESPADA)
    assert priced.desktop.clipboard_writes == ["texto do usuário"]


def test_fresh_prices_start_no_automation(app: App) -> None:
    app.write_resources(
        {"Ferro": {"price": 100, "time_updated": ts(1)}, "Madeira": {"price": 50, "time_updated": ts(1)}}
    )
    app.write_items("smith", {"Espada": {"sell_price": 1000, "time_updated": ts(1)}})

    app.run(terminal_options.option1, OPTION1_ESPADA)

    assert app.desktop.sessions == 0


def test_no_success_notification_when_nothing_could_be_read(app: App) -> None:
    app.desktop.problem_list = ["sem DISPLAY"]
    ingredients = [f"Recurso {i:02d}" for i in range(21)]
    app.write_catalogue(equipment=["Martelo"], resources=ingredients)
    app.write_recipes("smith", {"Martelo": {"level": 50, "recipe": dict.fromkeys(ingredients, 1)}})

    app.run(terminal_options.option1, ["1", "1", "[Martelo]", "y", "n", "y", "n"])  # decline manual entry twice

    assert app.notifications == []


def test_when_the_focus_cannot_be_checked_declining_sends_nothing(app: App) -> None:
    app.desktop.focus_script = [None]  # the focused window is unknown (Wayland outside KDE)

    app.run(terminal_options.option5, ["[Ferro]", "n", "y", "130"])  # decline, then type the price

    assert "Continue anyway? [Y/N] " in app.input.prompts
    assert app.market.calls == []  # no click or key went anywhere
    assert app.resources()["Ferro"]["price"] == 130


def test_when_the_focus_cannot_be_checked_accepting_reads_the_prices(app: App) -> None:
    app.desktop.focus_script = [None]
    app.market.prices = {"Ferro": 120}

    app.run(terminal_options.option5, ["[Ferro]", "y"])

    assert "Continue anyway? [Y/N] " in app.input.prompts
    assert app.resources()["Ferro"]["price"] == 120


# ============================================================================= servers, menus and names
@pytest.mark.parametrize("answer, chosen, other", [("1", "draco", "orukam"), ("2", "orukam", "draco")])
def test_prices_are_saved_for_the_chosen_server(app: App, answer: str, chosen: str, other: str) -> None:
    app.config.servers = ["draco", "orukam"]
    app.market.prices = {"Ferro": 120}

    app.run(main.choose_server, ["6", answer])  # 6 is past "Encerrar" (5): refused
    app.run(terminal_options.option5, ["[Ferro]"])

    assert app.config.current_server == chosen
    assert load_data(get_resource_prices_path(chosen))[str(app.id("Ferro"))]["price"] == 120
    assert not get_resource_prices_path(other).exists()  # the other server's prices are not touched


def test_the_last_option_of_the_servers_ends_the_program(app: App) -> None:
    app.config.servers = ["draco", "orukam"]

    with pytest.raises(SystemExit) as excinfo:
        app.run(main.choose_server, ["5"])  # after Adicionar servidor (3) and Remover servidor (4)

    assert excinfo.value.code == 0


# ----------------------------------------------------------------------------- adding and removing servers
def test_a_server_added_in_the_terminal_can_be_chosen_and_is_kept(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_config()

    app.run(main.choose_server, ["2", "  Hell Mina ", "2"])  # Adicionar servidor, then the new second entry

    assert app.config.servers == ["draco", "hell mina"] and app.config.current_server == "hell mina"
    assert "Server Hell Mina added." in capsys.readouterr().out
    assert load_config().servers == ["draco", "hell mina"]  # saved for the next runs


@pytest.mark.parametrize(
    "name, why",
    [
        ("a/b", "Invalid server name"),
        ("../draco", "Invalid server name"),
        ("Dr.aco", "Invalid server name"),
        ("x" * 31, "Invalid server name"),
        ("CON", "Windows reserves it"),
        ("DRACO", "Draco is already on the server list."),
    ],
)
def test_a_server_name_that_cannot_be_used_is_asked_again(
    app: App, capsys: pytest.CaptureFixture[str], name: str, why: str
) -> None:
    app.write_config()

    app.run(main.choose_server, ["2", name, "", "1"])  # refused, then nothing typed: back to the list

    assert why in capsys.readouterr().out
    assert app.config.servers == ["draco"] and app.config.current_server == "draco"
    assert "servers" not in get_state_path().read_text(encoding="utf-8")


def test_a_server_removed_keeps_its_prices_and_brings_them_back_when_added_again(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.config.servers = ["draco", "orukam"]
    app.write_config()
    app.market.prices = {"Ferro": 120}
    app.run(main.choose_server, ["2"])
    app.run(terminal_options.option5, ["[Ferro]"])
    saved = get_resource_prices_path("orukam").read_bytes()

    app.run(main.choose_server, ["4", "2", "y", "1"])  # Remover servidor, Orukam, yes; then Draco

    out = capsys.readouterr().out
    assert "Its prices are not deleted" in "".join(app.input.prompts) and "Server Orukam removed" in out
    assert app.config.servers == ["draco"] and app.config.current_server == "draco"
    assert load_config().servers == ["draco"]
    assert get_resource_prices_path("orukam").read_bytes() == saved  # not a byte changed

    app.run(main.choose_server, ["2", "orukam", "2"])

    assert load_data(get_resource_prices_path("orukam"))[str(app.id("Ferro"))]["price"] == 120


def test_removing_a_server_asks_first_and_never_leaves_the_list_empty(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.config.servers = ["draco", "orukam"]

    app.run(main.choose_server, ["4", "2", "n", "4", "3", "1"])  # a no, then Back, then Draco

    assert app.config.servers == ["draco", "orukam"]

    app.config.servers = ["draco"]
    app.run(main.choose_server, ["3", "1"])  # Remover servidor with one server left

    assert "The only server on the list cannot be removed." in capsys.readouterr().out
    assert app.config.servers == ["draco"]


def test_a_server_change_that_cannot_be_saved_is_undone(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def full_disk(config: Config) -> None:
        raise DataFileWriteError(get_state_path(), "disco cheio")

    app.config.servers = ["draco", "orukam"]
    monkeypatch.setattr(server_controller, "save_state", full_disk)

    with pytest.raises(DataFileWriteError):
        server_controller.add_server(app.config, "Hell Mina")
    with pytest.raises(DataFileWriteError):
        server_controller.remove_server(app.config, "draco")

    assert app.config.servers == ["draco", "orukam"]  # in the same order


def test_the_servers_follow_config_yaml_until_the_player_changes_them(app: App) -> None:
    app.write_config()
    app.run(main.toggle_automation, [])  # another setting saved: the list is not

    assert "servers" not in get_state_path().read_text(encoding="utf-8")
    app.config.servers = ["draco", "orukam"]
    app.write_config()  # config.yaml gains a server
    assert load_config().servers == ["draco", "orukam"]

    server_controller.remove_server(app.config, "draco")
    app.config.servers = ["draco", "orukam", "rafal"]
    app.write_config()  # once the player chose, config.yaml's list no longer changes theirs
    app.config.servers = ["orukam"]
    save_state(app.config)

    assert load_config().servers == ["orukam"]


@pytest.mark.parametrize("servers", ["[]", "[a/b]", "[draco, Draco]", "draco", "[1]"])
def test_a_wrong_list_of_servers_in_state_yaml_is_reported(app: App, servers: str) -> None:
    app.write_config()
    state = get_state_path()
    state.write_text(state.read_text(encoding="utf-8") + f"servers: {servers}\n", encoding="utf-8")

    with pytest.raises(InvalidDataError, match="'servers' must be a non-empty list of different server names"):
        load_config()


# ----------------------------------------------------------------------------- the game's language
def test_changing_the_game_language_keeps_every_price_and_the_names_follow(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(main, "download_from_api", lambda: pytest.fail("nothing may be downloaded"))
    app.write_recipes("smith", {"Espada": {"recipe": {"Ferro": 3}, "level": 10}})
    app.write_items("smith", {"Espada": {"sell_price": 1000, "time_updated": ts(1)}})
    app.write_resources({"Ferro": {"price": 100, "time_updated": ts(1)}})
    app.name_in("en", {"Espada": "Sword", "Ferro": "Iron"})  # as the last download brought them
    before = app.view()
    prices = (app.items_by_id("smith"), app.resources_by_id())

    app.run(main.choose_game_language, ["2"])  # English

    assert "game_language: en\n" in get_state_path().read_text(encoding="utf-8")  # kept for the next runs
    assert "Game language: English. The item names are in that language; the prices were kept." in (
        capsys.readouterr().out
    )
    assert app.view() == {"Sword": before["Espada"]}
    app.run(terminal_options.option3, ["1"])
    assert "[Iron]: 100" in capsys.readouterr().out
    app.input.push(["9"])
    main.menu(app.config)
    assert "8. Game language: English\n" in capsys.readouterr().out

    app.run(main.choose_game_language, ["1"])  # and back

    assert app.view() == before
    assert (app.items_by_id("smith"), app.resources_by_id()) == prices  # never written


def test_in_another_game_language_prices_are_searched_and_typed_by_its_names(app: App) -> None:
    app.name_in("en", {"Espada": "Sword", "Ferro": "Iron", "Madeira": "Wood"})
    app.config.game_language = "en"
    app.market.prices = {"Sword": 1000, "Iron": 100, "Wood": 50}
    espada, ferro = app.id("Espada"), app.id("Ferro")

    app.run(terminal_options.option1, [*OPTION1_ESPADA[:2], "[Sword]", *OPTION1_ESPADA[3:]])

    assert app.market.names("equipment") == {"Sword"}  # the market's search, in the game's language
    assert app.market.names("resources") == {"Iron", "Wood"}
    assert app.market.languages == {"en"}  # the titles and notices read in it
    assert list(parse_items(app.displayed[-1])) == ["Sword"]
    assert app.items_by_id("smith")[espada]["sell_price"] == 1000  # saved by id, as in every language
    assert app.resources_by_id()[ferro]["price"] == 100

    app.market.prices = {"Sword": 1200}
    app.run(terminal_options.option4, ["1", "[sword]", "y"])  # rereading, by the English name

    assert app.items_by_id("smith")[espada]["sell_price"] == 1200


def test_choosing_the_same_game_language_or_back_changes_nothing(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app.run(main.choose_game_language, ["1"])  # Portuguese, the current one
    app.run(main.choose_game_language, ["6"])  # Back

    out = capsys.readouterr().out
    assert "1. Português (current)\n2. English\n3. Français\n4. Español\n5. Deutsch\n6. Back\n" in out
    assert app.config.game_language == "pt" and not get_state_path().exists()


def test_a_game_language_never_downloaded_is_not_chosen(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    get_game_items_path("fr").unlink()  # never downloaded

    app.run(main.choose_game_language, ["3"])  # Français

    assert (
        "The names in Français have not been downloaded yet: they come with the next recipe update, "
        "when starting with internet. The language stays Português.\n"
    ) in capsys.readouterr().out
    assert app.config.game_language == "pt"


# ----------------------------------------------------------------------------- the interface's language
def test_the_program_speaks_the_language_chosen_at_once_and_next_time(
    app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app.write_config()

    app.run(main.choose_interface_language, ["1"])  # Português

    assert "Idioma do programa: Português." in capsys.readouterr().out
    assert (app.config.interface_language, i18n.language()) == ("pt", "pt")
    assert app.config.game_language == "pt"  # the game's language is another setting
    app.input.push(["11"])
    main.menu(app.config)
    out = capsys.readouterr().out
    assert "3. Ver preços de recursos\n" in out and "9. Idioma do programa: Português\n" in out
    assert "11. Encerrar\n" in out
    assert "1. Atualizar preços e calcular lucros\n" in out
    # Kept for the next runs, read before the rest
    assert "interface_language: pt\n" in get_state_path().read_text(encoding="utf-8")
    assert load_config().interface_language == "pt" and saved_interface_language() == "pt"

    app.run(main.choose_interface_language, ["2"])  # and back

    assert "Program language: English." in capsys.readouterr().out
    assert i18n.language() == "en" and saved_interface_language() == "en"


def test_choosing_the_same_interface_language_or_back_changes_nothing(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.run(main.choose_interface_language, ["2"])  # English, the current one
    app.run(main.choose_interface_language, ["6"])  # Back

    out = capsys.readouterr().out
    assert "========== Program language ==========\n1. Português\n2. English (current)\n" in out
    assert i18n.language() == "en" and not get_state_path().exists()


def test_every_text_of_the_terminal_is_translated(
    mixed: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    app = mixed
    app.config.automation = False  # every price typed: the questions of an update, without the game

    app.input.push(["11"])
    main.menu(app.config)
    app.run(main.choose_server, ["1"])
    app.run(main.choose_game_language, ["6"])
    app.run(main.choose_interface_language, ["6"])
    app.run(terminal_options.option3, ["2"])
    app.run(terminal_options.option2, ["1", "1", "1-200"])  # incomplete items too
    app.run(terminal_options.option2, ["1", "7", "200"])  # the XP sort asks for the level
    app.clock.advance(hours=24)  # every price old: each one asked
    app.run(terminal_options.option1, ["1", "2", "1-200", "y", "y", "1500", "", "y", "", "", "120"])  # English letters
    app.run(terminal_options.option4, ["1", "[espada]", "y", "1600"])
    app.run(terminal_options.option5, ["[Ouro] [Ferro]", "90"])
    # Settings: each threshold, a blacklist with a name added, refused and removed, a recipe update too soon
    app.config.last_api_update = app.clock.current
    app.run(
        terminal_settings.settings_menu,
        ["1", "", "", "1", "", "2", "1", "1", "Pedra", "Ferro", "1", "Ferro", "", "2", "1", "3", "3", "4", "n", "5"],
    )
    shown = "\n".join([capsys.readouterr().out, *app.displayed, *app.input.prompts])  # the questions too

    # The names allowed: the server's, the languages' (each in itself), an ingredient's that is missing,
    # and the names typed in the blacklist
    allowed = ("Draco", "Português", "English", "Français", "Español", "Deutsch", "Couro", "Pedra", "Ferro")
    assert untranslated(shown, *allowed) == []


def test_the_main_menu_offers_options_1_to_11(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.input.push(["0", "12", "11"])

    assert main.menu(app.config) == 11
    out = capsys.readouterr().out
    assert out.count("between 1 and 11") == 2
    # Names that tell the price update and rereading apart, the automation switch and the two languages
    assert (
        "1. Update prices and work out profits\n"
        "2. See the item ranking\n"
        "3. See resource prices\n"
        "4. Reread item sell prices\n"
        "5. Reread resource buy prices\n"
        "6. Choose, add or remove a server\n"
        "7. Automatic price reading: on\n"
        "8. Game language: Português\n"
        "9. Program language: English\n"
        "10. Settings: freshness thresholds, blacklist, recipe update\n"
        "11. Quit\n"
    ) in out


@pytest.mark.parametrize(
    "handler, answers, refused",
    [
        (terminal_options.option1, ["1", "4", "3"], "between 1 and 3"),  # 1 by name, 2 by level range, 3 back
        (terminal_options.option2, ["1", "9", "8"], "between 1 and 8"),  # seven sorts, 8 back
        (terminal_options.option3, ["4", "3"], "between 1 and 3"),  # 1 alphabetical, 2 by price, 3 back
    ],
    ids=["option1", "option2", "option3"],
)
def test_each_menu_ends_with_back(
    app: App, capsys: pytest.CaptureFixture[str], handler: Callable[[Config], None], answers: list[str], refused: str
) -> None:
    app.write_resources({"Ferro": {"price": 100, "time_updated": ts(1)}})  # something a listing would show

    app.run(handler, answers)  # a number past "back" is refused; "back" asks nothing more

    out = capsys.readouterr().out
    assert refused in out
    assert "Ferro" not in out
    assert (app.market.calls, app.displayed) == ([], [])


def test_option2_asks_for_a_level_from_1_to_200(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.run(terminal_options.option2, ["1", "6", "0", "201", "1"])  # sort 6 (cost per XP) asks for the user's level

    assert capsys.readouterr().out.count("between 1 and 200") == 2


def test_the_exact_catalogue_spelling_wins_over_a_lookalike(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.write_catalogue(equipment=["Espada"], resources=["Pá", "Pa"])
    app.input.push(["1"])  # "pa" is Pa or Pá: the first

    assert terminal_options.choose_items(["Pá", "pa", "Pá"], GameItems.load("pt")) == [app.id("Pá"), app.id("Pa")]
    out = capsys.readouterr().out
    assert "[Pá]" not in out  # spelled as in the catalogue: nothing to ask or say
    assert "[pa] is the name of 2 items" in out


def test_a_name_spelled_otherwise_is_the_catalogues(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert terminal_options.choose_items(["ESPADA"], GameItems.load("pt")) == [app.id("Espada")]
    assert "[ESPADA] is in the catalogue as [Espada]." in capsys.readouterr().out


def test_without_a_catalogue_no_name_can_be_chosen(capsys: pytest.CaptureFixture[str]) -> None:
    # No app fixture: the game catalogue was never downloaded
    assert terminal_options.choose_items(["Ferro"], GameItems.load("pt")) == []
    assert "The game's catalogue has not been downloaded yet" in capsys.readouterr().out


# ============================================================================= Settings
def test_settings_change_the_thresholds_an_empty_answer_keeping_one(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.write_config()

    # Items 6 h, resources kept, recipes: 3 h is below the cooldown and asked again
    app.run(terminal_settings.settings_menu, ["1", "6", "", "3", "48", "5"])

    assert load_config().thresholds == Thresholds(6, 2, 48)
    out = capsys.readouterr().out
    assert "1. Freshness thresholds: items 12 h, resources 2 h, recipes 24 h\n" in out
    assert "Enter a whole number of hours from 12 to 720." in out
    assert "Freshness thresholds: items 6 h, resources 2 h, recipes 48 h.\n" in out
    assert "Hours before the recipes are downloaded again at start (12 to 720, now 24; empty keeps it): " in (
        app.input.prompts
    )


def test_settings_add_and_remove_blacklisted_names_of_the_game_language(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    app.write_config()

    app.run(
        terminal_settings.settings_menu,
        # Blacklist, resources: add (a name no resource has, then one typed loosely), then remove it
        ["2", "1", "1", "Espada", "madeira", "1", "couro", "2", "1", "3", "5"],
    )

    assert load_config().blacklists["pt"].resources == ["Couro"]
    out = capsys.readouterr().out
    assert "2. Blacklist (Português)\n" in out
    assert "No item of the resources market is called Espada." in out
    assert "Madeira added: its price will be typed.\n" in out
    assert "  - Madeira\n  - Couro\n" in out
    assert "Madeira removed: its price will be read from the game again.\n" in out


def test_a_blacklisted_name_added_in_the_terminal_is_typed_in_the_next_update(app: App) -> None:
    app.write_config()
    app.run(terminal_settings.settings_menu, ["2", "1", "1", "Ferro", "3", "5"])
    app.market.prices = {"Espada": 1000, "Madeira": 50}

    app.run(terminal_options.option1, [*OPTION1_ESPADA, "100"])  # Ferro's price, typed

    assert "Ferro" not in app.market.names("resources")
    assert app.resources()["Ferro"]["price"] == 100


def test_settings_refuse_a_recipe_update_within_the_cooldown_then_allow_it(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app.config.last_api_update = NOW
    app.write_config()
    downloads: list[bool] = []
    monkeypatch.setattr(terminal_settings, "download_from_api", lambda: downloads.append(True))

    app.clock.advance(hours=2)
    app.run(terminal_settings.settings_menu, ["3", "5"])

    out = capsys.readouterr().out
    assert "3. Update the recipes from the API now (possible again in 10 h 00 min)\n" in out
    assert "The recipes can be updated from the API again in 10 h 00 min." in out and downloads == []

    app.clock.advance(hours=10)
    app.run(terminal_settings.settings_menu, ["3", "5"])

    assert "Recipes updated from the API." in capsys.readouterr().out and downloads == [True]
    assert load_config().last_api_update == app.clock.current


def test_a_failed_recipe_update_asked_for_in_the_terminal_keeps_the_local_data(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app.write_config()

    def offline() -> None:
        raise ApiError("sem rede")

    monkeypatch.setattr(terminal_settings, "download_from_api", offline)

    app.run(terminal_settings.settings_menu, ["3", "5"])

    out = " ".join(capsys.readouterr().out.split())  # an error is wrapped to the terminal's width
    assert "The recipes could not be updated from the API: sem rede. The local data was kept." in out


def test_settings_restore_config_yamls_after_a_confirmation(app: App) -> None:
    app.write_config()
    app.run(terminal_settings.settings_menu, ["1", "1", "1", "100", "2", "2", "1", "Espada", "3", "5"])
    assert load_config().thresholds == Thresholds(1, 1, 100)

    app.run(terminal_settings.settings_menu, ["4", "n", "4", "y", "5"])

    loaded = load_config()
    assert loaded.thresholds == Thresholds(12, 2, 24) and loaded.blacklists.get("pt", Blacklists()) == Blacklists()
