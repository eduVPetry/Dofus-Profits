"""One kind of item's tab: the professions it offers, the levels and the search."""

from __future__ import annotations

from fakes import SERVER, App, ts
from PySide6.QtWidgets import QApplication
from window_harness import (
    BOUGHT,
    INCOMPLETE,
    RANKED,
    UNKNOWN,
    choose_sort,
    open_window,
    resource_tab,
    select_item,
    table_rows,
)

from app.models import i18n
from app.models.professions import ALL_PROFESSIONS
from app.views.ranking_table import COST, NAME, PRICE
from app.views.window import RankingWindow


# ---------------------------------------------------------------- the professions
def test_changing_profession_or_server_loads_its_files(qt: QApplication, app: App) -> None:
    app.config.servers = [SERVER, "outro"]
    window = open_window(app)
    window.tab.every_item.setChecked(False)  # only the items with a price

    window.tab.profession.setCurrentIndex(1)
    assert window.tab.table.shown() == {RANKED: ["Chapéu"]}

    window.servers.server.setCurrentIndex(1)  # nothing stored for that server yet
    assert window.tab.table.shown() == {}


def test_all_professions_ranks_every_professions_items_together(qt: QApplication, app: App) -> None:
    window = open_window(app)
    window.tab.every_item.setChecked(False)  # only the items with a price

    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    assert window.tab.profession.currentText() == "All professions"
    shown = window.tab.table.shown()
    assert "Chapéu" in shown[RANKED] and "A" in shown[RANKED]  # the tailor's and the smith's
    assert shown[INCOMPLETE] == ["E"]


def test_one_profession_counts_an_ingredient_another_one_manufactures_at_the_cheaper(
    qt: QApplication, app: App
) -> None:
    # The README's manufacturing cost rule: it does not take "All professions"
    app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Placa": 1}}})
    app.write_recipes("tailor", {"Placa": {"level": 5, "recipe": {"Ferro": 100}}})
    prices = {"Ferro": 1, "Placa": 500}
    app.write_resources({name: {"price": price, "time_updated": ts(1)} for name, price in prices.items()})
    window = open_window(app)
    assert window.tab.profession.currentData() == "smith"

    def cost() -> str:
        ranked = window.tab.table.topLevelItem(0)
        assert ranked is not None
        row = ranked.child(0)
        assert row is not None and row.text(NAME) == "[A]"
        return row.text(COST)

    window.panel.recursive.setChecked(True)
    assert cost() == "100\u00a0₭ ⚒"  # manufactured by the tailor, rather than bought for 500
    window.panel.recursive.setChecked(False)
    assert cost() == "500\u00a0₭"


def test_all_professions_is_offered_only_with_more_than_one(qt: QApplication, app: App) -> None:
    app.config.professions = ["smith"]

    window = open_window(app)

    assert window.tab.profession.findData(ALL_PROFESSIONS) == -1
    # The smith manufactures no resource: its ingredients are listed with All professions
    resources = window.pages["resources"].profession
    assert [resources.itemData(i) for i in range(resources.count())] == [ALL_PROFESSIONS]


def test_each_tab_offers_only_the_professions_with_items_of_its_kind(qt: QApplication, app: App) -> None:
    app.write_recipes("alchemist", {"Poção": {"level": 10, "recipe": {"Flor": 2}}, "Tinta": {"recipe": {"Flor": 1}}})
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tinta", "Tábua", "Flor", "Madeira"], ["Poção"])
    app.config.professions = ["tailor", "alchemist", "smith", "lumberjack"]

    window = open_window(app)

    def offered(kind: str) -> list[str]:
        box = window.pages[kind].profession
        return [box.itemData(i) for i in range(box.count())]

    assert offered("equipment") == ["smith", "tailor", ALL_PROFESSIONS]
    assert offered("consumables") == ["alchemist"]  # one: All professions would list the same
    # The ingredients of the tailor's and the smith's recipes are resources too: All professions lists them
    assert offered("resources") == ["alchemist", "lumberjack", ALL_PROFESSIONS]
    window.tabs.setCurrentIndex(1)
    assert window.tab.table.shown() == {INCOMPLETE: ["Poção"]}
    assert window.statusBar().currentMessage().startswith("Ranked: 0 · Incomplete calculation: 1")
    resources = resource_tab(window)
    # The alchemist's: without the lumberjack's Tábua, with the ingredients of its recipes
    assert resources.table.shown() == {UNKNOWN: ["Tinta"], BOUGHT: ["Flor"]}
    resources.profession.setCurrentIndex(resources.profession.findData(ALL_PROFESSIONS))
    assert resources.table.shown() == {INCOMPLETE: ["Tábua"], UNKNOWN: ["Tinta"], BOUGHT: ["Ferro", "Flor", "Madeira"]}


def test_professions_are_in_alphabetical_order_in_the_interfaces_language(qt: QApplication, app: App) -> None:
    app.config.professions = ["tailor", "smith"]
    window = open_window(app)
    box = window.tab.profession
    box.setCurrentIndex(box.findData("tailor"))

    def names() -> list[str]:
        return [box.itemText(i) for i in range(box.count())]

    assert names() == ["Smith", "Tailor", "All professions"]
    i18n.set_language("pt")
    window.tab.retranslate()

    assert names() == ["Alfaiate", "Ferreiro", "Todas as profissões"]
    assert box.currentData() == "tailor"


def test_each_tab_keeps_its_own_profession(qt: QApplication, app: App) -> None:
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tábua", "Madeira"])
    app.config.professions = ["smith", "tailor", "lumberjack"]
    window = open_window(app)
    resources = resource_tab(window)
    resources.profession.setCurrentIndex(resources.profession.findData(ALL_PROFESSIONS))

    window.tab.profession.setCurrentIndex(window.tab.profession.findData("tailor"))

    assert window.tab.table.shown() == {RANKED: ["Chapéu"]}
    assert resources.profession.currentData() == ALL_PROFESSIONS  # the other tab keeps its own
    assert resources.table.shown()[INCOMPLETE] == ["Tábua"]
    window.load_data()  # read again: the choices stay
    assert window.tab.profession.currentData() == "tailor"
    assert resources.profession.currentData() == ALL_PROFESSIONS


def test_a_tab_no_profession_has_items_for_says_so(qt: QApplication, app: App) -> None:
    window = open_window(app)

    window.tabs.setCurrentIndex(1)  # neither the smith nor the tailor manufactures consumables

    assert window.tab.profession.count() == 0 and window.tab.table.shown() == {}
    assert window.statusBar().currentMessage() == (
        "None of the professions in config/config.yaml has items of this kind."
    )


def test_every_item_is_on_a_tab(qt: QApplication, app: App) -> None:
    rune = app.add_item("Runa", "runes", level=1)
    soul = app.add_item("Pedra de alma", "souls", level=1)
    app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Ferro": 1}}, rune: {"level": 1, "recipe": {"Ferro": 1}}})
    app.write_recipes("tailor", {soul: {"level": 1, "recipe": {"Ferro": 1}}})
    app.write_items("smith", {404404: {"price": 5, "time_updated": ts(1)}})  # gone from the catalogue
    window = open_window(app)  # the tailor's Chapéu keeps its price

    def listed(kind: str) -> set[str]:
        page = window.pages[kind]
        page.profession.setCurrentIndex(max(page.profession.findData(ALL_PROFESSIONS), 0))
        page.only_manufacturable.setChecked(True)
        return {name for names in page.table.shown().values() for name in names}

    assert listed("equipment") == {"A", "Chapéu", "Item 404404 (not in the catalogue)"}
    assert listed("consumables") == {"Pedra de alma"}  # a soul stone
    assert listed("resources") == {"Runa"}  # a rune


# ---------------------------------------------------------------- the levels
def test_the_level_range_filters(qt: QApplication, app: App) -> None:
    window = open_window(app)
    choose_sort(window, "level")

    window.tab.first_level.setValue(15)
    window.tab.last_level.setValue(25)

    assert window.tab.table.shown()[RANKED] == ["D", "B", "E"]  # highest level first; E has a level but no price


def test_a_backwards_range_is_refused(qt: QApplication, app: App) -> None:
    window = open_window(app)
    choose_sort(window, "level")

    window.tab.first_level.setValue(25)
    window.tab.last_level.setValue(15)

    assert window.tab.table.shown() == {}  # nothing ranked until the range is valid
    assert "Invalid level range" in window.statusBar().currentMessage()

    window.tab.last_level.setValue(30)

    assert window.tab.table.shown()[RANKED] == ["C", "D"]
    assert window.tab.first_level.property("tone") is None  # no longer in the loss colour


# ---------------------------------------------------------------- the search
def _shown_rows(window: RankingWindow) -> dict[str, list[str]]:
    """Each group's title with its count, as shown -> the item names shown in it."""
    groups: dict[str, list[str]] = {}
    for i in range(window.tab.table.topLevelItemCount()):
        header = window.tab.table.topLevelItem(i)
        assert header is not None
        if header.isHidden():
            continue
        children = [header.child(j) for j in range(header.childCount())]
        groups[header.text(NAME)] = [c.text(NAME) for c in children if c is not None and not c.isHidden()]
    return groups


def test_the_item_search_shows_only_the_names_with_the_text(qt: QApplication, app: App) -> None:
    window = open_window(app)

    window.tab.item_search.setText("  a  ")  # spaces do not count

    assert _shown_rows(window) == {"Ranking (1 of 4)": ["[A]"]}  # E (incomplete) and F hidden: no match

    window.tab.item_search.setText("")
    assert _shown_rows(window) == {
        "Ranking (4)": ["[D]", "[A]", "[B]", "[C]"],  # best first; brackets do not match "a"
        "Incomplete calculation (not ranked) (1)": ["[E]"],
        "Unknown level (not ranked, not filtered by level) (1)": ["[F]"],
    }


def test_the_item_search_shows_the_items_of_a_set_its_name_or_part_of_it(qt: QApplication, app: App) -> None:
    app.put_in_set("Conjunto do Papatudo", ["B", "C"])
    window = open_window(app)

    window.tab.item_search.setText("papatudo")  # part of the set's name: neither B nor C has it in theirs
    assert _shown_rows(window) == {"Ranking (2 of 4)": ["[B]", "[C]"]}

    window.tab.item_search.setText("CONJUNTO DO PAPATUDO")  # the whole name, case aside
    assert _shown_rows(window) == {"Ranking (2 of 4)": ["[B]", "[C]"]}

    window.tab.item_search.setText("a")  # items by their own name still: A, with no set
    assert _shown_rows(window) == {"Ranking (3 of 4)": ["[A]", "[B]", "[C]"]}  # "conjunto do papatudo" has an a

    window.tab.item_search.setText("d")  # D by its name, B and C by their set's
    assert _shown_rows(window) == {"Ranking (3 of 4)": ["[D]", "[B]", "[C]"]}

    window.tab.item_search.setText("conjunto x")
    assert _shown_rows(window) == {}


def test_the_search_ignores_case_accents_and_punctuation(qt: QApplication, app: App) -> None:
    app.write_resources(
        {n: {"price": 1, "time_updated": ts(1)} for n in ("Lã de Rama", "Lâmina", "Madeira", "Poção-Ácida")}
    )
    window = open_window(app)
    search = resource_tab(window).item_search

    search.setText("LA")
    assert [n for n, _ in _visible_resources(window)] == ["[Lã de Rama]", "[Lâmina]"]  # "la de rama" < "lamina"
    search.setText("pocao acida")
    assert [n for n, _ in _visible_resources(window)] == ["[Poção-Ácida]"]


def _visible_resources(window: RankingWindow) -> list[tuple[str, str]]:
    """The rows the Resources tab shows, as shown, with their prices."""
    rows = table_rows(resource_tab(window).table)
    return [(r.text(NAME), r.text(PRICE).removesuffix("\u00a0₭")) for r in rows if not r.isHidden()]


def test_the_search_stays_when_the_tables_are_shown_again(qt: QApplication, app: App) -> None:
    window = open_window(app)
    window.tab.item_search.setText("b")
    resource_tab(window).item_search.setText("nada")

    window.tab.sort.setCurrentIndex(window.tab.sort.findData("min_price_or_cost"))
    window.load_data()

    assert [names for names in _shown_rows(window).values()] == [["[B]"]]
    assert _visible_resources(window) == []


def test_hidden_rows_are_not_acted_on(qt: QApplication, app: App) -> None:
    window = open_window(app)
    select_item(window, "A")
    assert window.tab.table.selected_items() == [app.id("A")] and window.tab.table.selected_item() == app.id("A")

    window.tab.item_search.setText("b")  # A is hidden, still selected underneath

    assert window.tab.table.selected_items() == [] and window.tab.table.selected_item() is None
    assert not window.tab.update_selected.isEnabled() and not window.tab.edit_prices.isEnabled()
