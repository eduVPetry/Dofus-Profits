"""The API download: recipes sorted by profession, and nothing written when it fails."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
import requests

from app.models import io_utils
from app.models.io_utils import load_game_items, load_game_recipes
from app.models.path_utils import get_game_items_path
from app.models.professions import PROFESSION_TO_ITEM_TYPE
from app.services import game_api


def test_fetch_json_uses_session_and_returns_json(monkeypatch: pytest.MonkeyPatch) -> None:
    session = requests.Session()

    called: dict[str, Any] = {}

    def fake_get(url: str, params: dict[str, Any], timeout: int) -> Any:
        called["url"] = url
        called["params"] = params
        called["timeout"] = timeout

        class FakeResponse:
            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict[str, Any]:
                return {"hello": "world"}

        # we could also store url/params in outer scope if we want to assert
        return FakeResponse()

    # patch the *instance* method
    monkeypatch.setattr(session, "get", fake_get)

    result = game_api.fetch_json(session, "http://example.com", {"a": 1})

    assert called["url"] == "http://example.com"
    assert called["params"] == {"a": 1}
    assert called["timeout"] == 30
    assert result == {"hello": "world"}


def test_the_download_writes_one_file_per_profession(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The autouse `_isolated_cwd` fixture makes tmp_path the CWD: data/ is written inside it, never in the real data
    def fake_fetch_json(session: object, url: str, params: object) -> dict[str, list[dict[str, Any]]]:
        if "equipment" in url:
            hat = {"ankama_id": 1, "name": "Chapéu Teste", "level": 100, "type": {"name": "Chapéu", "id": 27}}
            return {"items": [{**hat, "recipe": [{"item_ankama_id": 10, "quantity": 3}]}]}
        return {"items": [{"ankama_id": 10, "name": "Lã de Papatudo"}]}

    monkeypatch.setattr(game_api, "fetch_json", fake_fetch_json)
    monkeypatch.setattr(game_api, "make_session", lambda: object())

    game_api.download_from_api("pt")

    recipes = tmp_path / "data" / "game" / "recipes"
    assert sorted(path.stem for path in recipes.glob("*.json")) == sorted(PROFESSION_TO_ITEM_TYPE)
    assert load_game_recipes(recipes / "tailor.json") == {1: {"recipe": {10: 3}}}


def test_make_session_sets_headers() -> None:
    s = game_api.make_session()
    assert s.headers["accept"] == "application/json"


@contextmanager
def _busy_api(retry_after: str) -> Iterator[tuple[str, list[str]]]:
    """A server on this computer that always answers 429; its address, and the paths asked of it."""
    asked: list[str] = []

    class Busy(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            self.send_response(429)
            self.send_header("Retry-After", retry_after)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Busy) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}", asked
        server.shutdown()


@pytest.mark.parametrize(
    "retry_after, waits", [("3600", []), ("11", []), ("10", [10] * 5)], ids=["an-hour", "too-long", "short-enough"]
)
def test_a_busy_api_is_waited_for_only_briefly(
    monkeypatch: pytest.MonkeyPatch, retry_after: str, waits: list[int]
) -> None:
    # The window cannot close during the download: an hour's wait would keep it open for that long
    slept: list[float] = []
    monkeypatch.setattr("urllib3.util.retry.time.sleep", slept.append)
    session = game_api.make_session()
    session.trust_env = False  # no proxy
    session.mount("http://", session.get_adapter(game_api.API))  # the local server has no HTTPS

    with _busy_api(retry_after) as (address, asked):
        with pytest.raises(requests.RequestException):
            game_api.fetch_json(session, address, {})

    assert slept == waits
    assert len(asked) == len(waits) + 1  # asked to wait longer, it gives up at once


# ---------------------------------------------------------------- keyed by the game's item id
def test_build_game_items_keeps_each_item_by_its_id() -> None:
    data: dict[str, dict[str, Any]] = {
        "equipments": {
            "items": [
                {
                    "ankama_id": 44,
                    "name": "Espada de graveto",
                    "level": 7,
                    "type": {"name": "Espada", "id": 80},
                    # The picture's own id, not the item's: items may share a picture
                    "image_urls": {"icon": f"{game_api.API}/img/item/6009-64.png", "sd": "…/6009-128.png"},
                },
                {
                    "ankama_id": 45,
                    "name": "Astuto",
                    "level": 59,
                    "type": {"name": "Varinha", "id": 65},
                    "parent_set": {"id": 1, "name": "Conjunto do Papatudo"},
                },
                {
                    "ankama_id": 46,
                    "name": "Astuto",
                    "level": 100,
                    "type": {"name": "Troféu", "id": 23},
                    "parent_set": None,
                },
                {
                    "ankama_id": 47,
                    "name": "Sem nome de conjunto",
                    "parent_set": {"id": 2, "name": ""},
                    "image_urls": {"icon": "https://example.org/picture.png"},  # no picture id in it: none kept
                },
            ]
        },
        "resources": {
            "items": [
                {"ankama_id": 303, "name": "Ferro"},  # no level nor type: left out, never stored as null
                {"ankama_id": None, "name": "Sem id"},
                {"ankama_id": True, "name": "Id que é um booleano"},
                {"ankama_id": 304, "name": ""},
                {"ankama_id": 305, "name": "Nível inválido", "level": "1", "type": {"name": ""}},
            ]
        },
        "consumables": {"items": [{"ankama_id": 900, "name": "Pão", "level": 1, "type": {"name": "Pão", "id": 88}}]},
    }

    assert game_api.build_game_items(data) == {
        44: {"name": "Espada de graveto", "market": "equipment", "level": 7, "type": "Espada", "icon": 6009},
        # Two items sharing a name are both kept: by name, one would replace the other
        45: {"name": "Astuto", "market": "equipment", "level": 59, "type": "Varinha", "set": "Conjunto do Papatudo"},
        46: {"name": "Astuto", "market": "equipment", "level": 100, "type": "Troféu"},  # in no set
        47: {"name": "Sem nome de conjunto", "market": "equipment"},
        303: {"name": "Ferro", "market": "resources"},
        305: {"name": "Nível inválido", "market": "resources"},
        900: {"name": "Pão", "market": "consumables", "level": 1, "type": "Pão"},
    }


def test_runes_soul_stones_and_nets_are_sold_in_markets_of_their_own() -> None:
    data = {
        "resources": {
            "items": [
                {"ankama_id": 1519, "name": "Runa Fo", "type": {"name": "Runa de forjamagia", "id": 133}},
                {"ankama_id": 303, "name": "Ferro", "type": {"name": "Minério", "id": 39}},
                {"ankama_id": 7508, "name": "Poção de forjamagia", "type": {"name": "Poção de forjamagia", "id": 144}},
                {"ankama_id": 31564, "name": "Dracoruna Esmeralda", "type": {"name": "Dracoruna", "id": 274}},
                {"ankama_id": 34757, "name": "Fragmento", "type": {"name": "Fragmento de Dracoruna", "id": 275}},
            ]
        },
        "consumables": {
            "items": [
                {"ankama_id": 7010, "name": "Pedra de Alma", "type": {"name": "Pedra de alma", "id": 189}},
                {"ankama_id": 7011, "name": "Pedra de alma cheia", "type": {"name": "Pedra de alma cheia", "id": 82}},
                {"ankama_id": 32521, "name": "Rede universal", "type": {"name": "Rede de captura", "id": 205}},
            ]
        },
    }

    markets = {item_id: item["market"] for item_id, item in game_api.build_game_items(data).items()}

    # By the type's id, whatever its name in the game's language; a full soul stone is not sold with them
    assert markets == {
        1519: "runes",
        303: "resources",
        7508: "runes",
        31564: "runes",
        34757: "runes",
        7010: "souls",
        7011: "consumables",
        32521: "creatures",
    }


@pytest.mark.parametrize(
    ("category", "type_id", "single"),
    [
        ("equipments", 1, True),  # Pet
        ("equipments", 180, True),  # Petsmount
        ("equipments", 242, True),  # Seemyool
        ("equipments", 245, True),  # Rhineetle
        ("equipments", 247, True),  # Dragoturkey
        ("resources", 75, False),  # Pet Food
        ("resources", 249, False),  # Makina
        ("resources", 257, False),  # Paddock Fuel
        ("consumables", 173, False),  # Mount potion
        ("consumables", 205, False),  # Capturing net
        ("consumables", 221, True),  # Tamed Mount
    ],
)
def test_the_creature_market_sells_pets_and_mounts_one_by_one_and_the_rest_in_lots(
    category: str, type_id: int, single: bool
) -> None:
    item = {"ankama_id": 1, "name": "Item", "type": {"name": "Tipo", "id": type_id}}

    (entry,) = game_api.build_game_items({category: {"items": [item]}}).values()

    assert entry["market"] == "creatures"
    assert entry.get("single", False) is single


def test_build_recipes_by_id_keeps_each_manufactured_item_with_its_ingredients() -> None:
    equipments = {
        "items": [
            {
                "ankama_id": 1,
                "name": "Espada",
                "type": {"name": "Espada", "id": 80},
                "recipe": [
                    {"item_ankama_id": 303, "quantity": 3},
                    {"item_ankama_id": 900, "quantity": 1},
                ],
            },
            # The same name in one profession: both kept, where by name the last replaced the first
            {
                "ankama_id": 2,
                "name": "Espada",
                "type": {"name": "Espada", "id": 80},
                "recipe": [{"item_ankama_id": 303, "quantity": 5}],
            },
            {
                "ankama_id": 3,
                "name": "Sem profissão",
                "type": {"name": "Tipo desconhecido", "id": 9999},
                "recipe": [{"item_ankama_id": 303, "quantity": 1}],
            },
            {"ankama_id": 4, "name": "Sem receita", "type": {"name": "Espada", "id": 80}, "recipe": []},
            {
                "ankama_id": 5,
                "name": "Só desconhecidos",
                "type": {"name": "Espada", "id": 80},
                "recipe": [{"item_ankama_id": 999, "quantity": 1}],
            },
            {
                "name": "Sem id",
                "type": {"name": "Espada", "id": 80},
                "recipe": [{"item_ankama_id": 303, "quantity": 1}],
            },
            # A type given by name only: its profession is not known (the name depends on the language)
            {
                "ankama_id": 7,
                "name": "Tipo só por nome",
                "type": {"name": "Espada"},
                "recipe": [{"item_ankama_id": 303, "quantity": 1}],
            },
            # After every item left out, the next is still read
            {
                "ankama_id": 6,
                "name": "Machado",
                "type": {"name": "Machado", "id": 73},
                "recipe": [{"item_ankama_id": 303, "quantity": 2}],
            },
        ]
    }
    resources = {"items": [{"ankama_id": 303, "name": "Ferro"}]}
    consumables = {"items": [{"ankama_id": 900, "name": "Pão"}]}
    items = game_api.build_game_items({"equipments": equipments, "resources": resources, "consumables": consumables})

    recipes = game_api.build_recipes_by_id(items, equipments, resources, consumables)

    assert set(recipes) == set(PROFESSION_TO_ITEM_TYPE)
    assert recipes["smith"] == {1: {"recipe": {303: 3, 900: 1}}, 2: {"recipe": {303: 5}}, 6: {"recipe": {303: 2}}}
    assert not any(recipes[p] for p in recipes if p != "smith")


# ---------------------------------------------------------------- refresh safety: a failure writes nothing
GOOD_API: dict[str, Any] = {
    "equipments": {
        "items": [
            {
                "ankama_id": 1,
                "name": "Espada",
                "level": 10,
                "type": {"name": "Espada", "id": 80},
                "recipe": [{"item_ankama_id": 2, "quantity": 3}],
            }
        ]
    },
    "resources": {"items": [{"ankama_id": 2, "name": "Ferro"}]},
    "consumables": {"items": [{"ankama_id": 3, "name": "Pão"}]},
}


def _fake_api(monkeypatch: pytest.MonkeyPatch, api: dict[str, Any]) -> None:
    """Answer each category's download from ``api``; a value that is an exception is raised."""

    def fetch(session: object, url: str, params: object) -> Any:
        payload = next(v for k, v in api.items() if f"/{k[:-1]}" in url)
        if isinstance(payload, BaseException):
            raise payload
        return payload

    monkeypatch.setattr(game_api, "make_session", lambda: object())
    monkeypatch.setattr(game_api, "fetch_json", fetch)


HAT = {
    "pt": "Chapéu Pontudo",
    "en": "Pointed Hat",
    "fr": "Chapeau Pointu",
    "es": "Sombrero Puntiagudo",
    "de": "Spitzer Hut",
}
WOOL = {"pt": "Lã", "en": "Wool", "fr": "Laine", "es": "Lana", "de": "Wolle"}


def _fake_languages(monkeypatch: pytest.MonkeyPatch, broken: str = "") -> list[str]:
    """Answer the download in each language with its names; ``broken`` (a URL's part) fails. Returns the URLs asked."""
    urls: list[str] = []

    def fetch(session: object, url: str, params: object) -> dict[str, list[dict[str, Any]]]:
        urls.append(url)
        if broken and broken in url:
            raise requests.ConnectionError("offline")
        language = url.split("/v1/")[1].split("/")[0]
        if "equipment" in url:
            hat = {"ankama_id": 629, "name": HAT[language], "type": {"name": f"type-{language}", "id": 27}}
            return {"items": [{**hat, "recipe": [{"item_ankama_id": 10, "quantity": 2}]}]}
        return {"items": [{"ankama_id": 10, "name": WOOL[language]}]}

    monkeypatch.setattr(game_api, "fetch_json", fetch)
    monkeypatch.setattr(game_api, "make_session", lambda: object())
    return urls


@pytest.mark.parametrize("language", ["pt", "en", "fr", "es", "de"])
def test_a_download_asks_only_for_the_game_language(monkeypatch: pytest.MonkeyPatch, language: str) -> None:
    urls = _fake_languages(monkeypatch)

    game_api.download_from_api(language)

    assert urls == [
        f"https://api.dofusdu.de/dofus3/v1/{language}/items/{path}"
        for path in ("equipment/all", "resources/all", "consumables/all")
    ]
    catalogue = load_game_items(get_game_items_path(language))
    assert catalogue[629] == {"name": HAT[language], "market": "equipment", "type": f"type-{language}"}
    assert catalogue[10]["name"] == WOOL[language]
    assert load_game_recipes(Path("data/game/recipes/tailor.json")) == {629: {"recipe": {10: 2}}}


def _catalogues() -> list[str]:
    """The catalogues on disk, by file name."""
    return sorted(path.name for path in Path("data/game").glob("items.*.json"))


def test_new_recipes_remove_the_older_catalogues_of_other_languages(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_languages(monkeypatch)
    game_api.download_from_api("pt")
    game_api.download_catalogue("en")
    assert _catalogues() == ["items.en.json", "items.pt.json"]

    game_api.download_from_api("en")

    assert _catalogues() == ["items.en.json"]


def test_a_catalogue_alone_leaves_every_other_file_as_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_languages(monkeypatch)
    game_api.download_from_api("pt")
    before = _snapshot()
    urls = _fake_languages(monkeypatch)

    game_api.download_catalogue("fr")

    assert len(urls) == 3 and all("/fr/items/" in url for url in urls)
    added = str(get_game_items_path("fr").relative_to(Path.cwd()))
    after = _snapshot()
    assert load_game_items(get_game_items_path("fr"))[629]["name"] == HAT["fr"]
    assert {path: raw for path, raw in after.items() if path != added} == before


@pytest.mark.parametrize("broken", ["/fr/items/equipment", "/fr/items/resources", "/fr/items/consumables"])
@pytest.mark.parametrize("download", [game_api.download_from_api, game_api.download_catalogue])
def test_a_language_that_fails_writes_and_removes_nothing(
    monkeypatch: pytest.MonkeyPatch, download: Callable[[str], None], broken: str
) -> None:
    _fake_languages(monkeypatch)
    game_api.download_from_api("pt")
    before = _snapshot()
    _fake_languages(monkeypatch, broken)

    with pytest.raises(game_api.ApiError, match="failed to download"):
        download("fr")

    assert _snapshot() == before


@pytest.mark.parametrize("language", ["it", "PT", "", "pt/../en"])
def test_an_unknown_language_is_never_asked(language: str) -> None:
    with pytest.raises(ValueError, match="unknown game language"):
        game_api.category_urls(language)


def _snapshot() -> dict[str, bytes]:
    """Every file under data/, with its bytes."""
    return {str(p): p.read_bytes() for p in sorted(Path("data").rglob("*")) if p.is_file()}


def test_the_download_writes_recipes_and_catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_api(monkeypatch, GOOD_API)

    game_api.download_from_api("pt")

    assert load_game_items(Path("data/game/items.pt.json")) == {
        1: {"name": "Espada", "market": "equipment", "level": 10, "type": "Espada"},
        2: {"name": "Ferro", "market": "resources"},
        3: {"name": "Pão", "market": "consumables"},
    }
    assert load_game_recipes(Path("data/game/recipes/smith.json")) == {1: {"recipe": {2: 3}}}
    assert load_game_recipes(Path("data/game/recipes/tailor.json")) == {}


@pytest.mark.parametrize(
    "category, bad, message",
    [
        ("consumables", requests.ConnectionError("offline"), "failed to download consumables"),
        ("resources", requests.HTTPError("503"), "failed to download resources"),
        ("consumables", ValueError("not json"), "is not valid JSON"),
        ("equipments", [], "expected an object"),
        ("resources", {"items": []}, "item list missing or empty"),
        ("resources", {"data": []}, "item list missing or empty"),
        ("consumables", {"items": [{"name": "Pão"}, {"id": 4}]}, "1 item(s) without a name"),
    ],
    ids=["offline", "http-error", "not-json", "not-object", "empty", "no-items", "unnamed"],
)
def test_failed_or_invalid_refresh_keeps_local_data(
    monkeypatch: pytest.MonkeyPatch, category: str, bad: object, message: str
) -> None:
    _fake_api(monkeypatch, GOOD_API)
    game_api.download_from_api("pt")
    before = _snapshot()

    _fake_api(monkeypatch, {**GOOD_API, category: bad})
    with pytest.raises(game_api.ApiError, match=re.escape(message)):
        game_api.download_from_api("pt")

    assert _snapshot() == before  # nothing written, nothing deleted


# Each of the files is written once to the temporary folder, then moved to its place: both are renames
FILES = len(PROFESSION_TO_ITEM_TYPE) + 1  # a file per profession, and the catalogue


@pytest.mark.parametrize("failing", [1, 6, FILES, FILES + 1, FILES + 6, 2 * FILES])
@pytest.mark.parametrize("first_download", [True, False])
def test_a_save_that_fails_midway_keeps_the_old_set(
    monkeypatch: pytest.MonkeyPatch, failing: int, first_download: bool
) -> None:
    _fake_api(monkeypatch, GOOD_API)
    if not first_download:
        game_api.download_from_api("pt")
    before = _snapshot()
    renamed = {"items": [{**item, "name": f"{item['name']} novo"} for item in GOOD_API["equipments"]["items"]]}
    _fake_api(monkeypatch, {**GOOD_API, "equipments": renamed})
    real, calls = io_utils._replace, 0

    def replace(src: str, dst: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == failing:
            raise OSError(28, "No space left on device")
        real(src, dst)

    monkeypatch.setattr(io_utils, "_replace", replace)
    with pytest.raises(io_utils.DataFileWriteError, match="No space left") as error:
        game_api.download_from_api("pt")

    assert _snapshot() == before  # no new file beside the old ones, and nothing temporary left
    assert error.value.path.suffix == ".json"  # the file itself, not its temporary copy

    game_api.download_from_api("pt")  # the next one works
    assert load_game_items(Path("data/game/items.pt.json"))[1]["name"] == "Espada novo"


def test_refresh_without_any_recipe_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    no_recipes = {**GOOD_API, "equipments": {"items": [{"ankama_id": 1, "name": "Espada", "recipe": None}]}}
    _fake_api(monkeypatch, no_recipes)

    with pytest.raises(game_api.ApiError, match="no recipe"):
        game_api.download_from_api("pt")

    assert not Path("data/game").exists()


IRON = {"item_ankama_id": 2, "quantity": 3}


@pytest.mark.parametrize(
    "recipe",
    [
        [IRON, {"item_ankama_id": 3}],
        [IRON, {"item_ankama_id": 3, "quantity": None}],
        [IRON, {"item_ankama_id": 3, "quantity": "2"}],
        [IRON, {"item_ankama_id": 3, "quantity": 1.5}],
        [IRON, {"item_ankama_id": 3, "quantity": True}],
        [IRON, {"item_ankama_id": 3, "quantity": 0}],
        [IRON, {"item_ankama_id": 3, "quantity": -1}],
        [IRON, {"item_ankama_id": 999, "quantity": 1}],
        [IRON, {"item_ankama_id": -3, "quantity": 1}],
        [IRON, {"quantity": 1}],
        [IRON, "Pão"],
        [IRON, None],
        {"item_ankama_id": 2, "quantity": 3},
        "Ferro",
    ],
    ids=[
        "quantity-missing",
        "quantity-null",
        "quantity-text",
        "quantity-fraction",
        "quantity-boolean",
        "quantity-zero",
        "quantity-negative",
        "ingredient-unknown",
        "ingredient-negative",
        "ingredient-without-id",
        "ingredient-text",
        "ingredient-null",
        "recipe-object",
        "recipe-text",
    ],
)
def test_a_recipe_with_a_bad_ingredient_is_left_out_whole(monkeypatch: pytest.MonkeyPatch, recipe: object) -> None:
    # Without that ingredient, or with it counted 0, the item would look cheaper to manufacture than it is
    sword = GOOD_API["equipments"]["items"][0]
    axe = {**sword, "ankama_id": 4, "name": "Machado", "recipe": recipe}
    _fake_api(monkeypatch, {**GOOD_API, "equipments": {"items": [axe, sword]}})

    game_api.download_from_api("pt")

    assert load_game_recipes(Path("data/game/recipes/smith.json")) == {1: {"recipe": {2: 3}}}
    assert load_game_items(Path("data/game/items.pt.json"))[4]["name"] == "Machado"  # the item itself is known


def test_an_item_with_a_negative_id_does_not_make_the_catalogue_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = {**GOOD_API["equipments"]["items"][0], "ankama_id": -5}
    _fake_api(monkeypatch, {**GOOD_API, "equipments": {"items": [bad, *GOOD_API["equipments"]["items"]]}})

    game_api.download_from_api("pt")

    assert set(load_game_items(Path("data/game/items.pt.json"))) == {1, 2, 3}
    assert set(load_game_recipes(Path("data/game/recipes/smith.json"))) == {1}


@pytest.mark.parametrize(
    "wrong", ["Espada", 80, [80], {"id": [80], "name": 5}], ids=["text", "number", "list", "inside"]
)
def test_details_of_the_wrong_shape_count_as_not_given(monkeypatch: pytest.MonkeyPatch, wrong: object) -> None:
    sword = GOOD_API["equipments"]["items"][0]
    odd = {**sword, "ankama_id": 4, "name": "Estranha", "type": wrong, "parent_set": wrong, "image_urls": wrong}
    _fake_api(monkeypatch, {**GOOD_API, "equipments": {"items": [odd, sword]}})

    game_api.download_from_api("pt")

    # Without a type its profession is unknown, so its recipe is left out
    assert load_game_items(Path("data/game/items.pt.json"))[4] == {
        "name": "Estranha",
        "market": "equipment",
        "level": 10,
    }
    assert set(load_game_recipes(Path("data/game/recipes/smith.json"))) == {1}


def test_the_recipes_are_sorted_alike_whatever_the_language_of_the_download() -> None:
    # The API names a type in the game's language; its id is the same in every one
    def payload(sword: str, iron: str, kind: str) -> dict[str, Any]:
        recipe = [{"item_ankama_id": 2, "quantity": 3}]
        weapon = {"ankama_id": 1, "name": sword, "type": {"name": kind, "id": 80}, "recipe": recipe}
        return {"equipments": {"items": [weapon]}, "resources": {"items": [{"ankama_id": 2, "name": iron}]}}

    portuguese, english = payload("Espada", "Ferro", "Espada"), payload("Sword", "Iron", "Sword")

    by_language = [
        game_api.build_recipes_by_id(game_api.build_game_items(data), *data.values()) for data in (portuguese, english)
    ]
    assert by_language[0] == by_language[1] and by_language[0]["smith"] == {1: {"recipe": {2: 3}}}
    assert game_api.build_game_items(english)[1]["type"] == "Sword"  # the type's name, in the game's language
