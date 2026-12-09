"""The API download: recipes sorted by profession, and nothing written when it fails."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import requests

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

    game_api.download_from_api()

    recipes = tmp_path / "data" / "game" / "recipes"
    assert sorted(path.stem for path in recipes.glob("*.json")) == sorted(PROFESSION_TO_ITEM_TYPE)
    assert load_game_recipes(recipes / "alfaiate.json") == {1: {"recipe": {10: 3}}}
    # The old form by name is no longer written
    assert not (tmp_path / "data" / "recipes").exists() and not (tmp_path / "data" / "game_data").exists()


def test_make_session_sets_headers() -> None:
    s = game_api.make_session()
    assert s.headers["accept"] == "application/json"


# ---------------------------------------------------------------- keyed by the game's item id
def test_build_game_items_keeps_each_item_by_its_id() -> None:
    data: dict[str, dict[str, Any]] = {
        "equipments": {
            "items": [
                {"ankama_id": 44, "name": "Espada de graveto", "level": 7, "type": {"name": "Espada", "id": 80}},
                {"ankama_id": 45, "name": "Astuto", "level": 59, "type": {"name": "Varinha", "id": 65}},
                {"ankama_id": 46, "name": "Astuto", "level": 100, "type": {"name": "Troféu", "id": 23}},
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
        44: {"name": "Espada de graveto", "market": "equipamentos", "level": 7, "type": "Espada"},
        # Two items sharing a name are both kept: by name, one would replace the other
        45: {"name": "Astuto", "market": "equipamentos", "level": 59, "type": "Varinha"},
        46: {"name": "Astuto", "market": "equipamentos", "level": 100, "type": "Troféu"},
        303: {"name": "Ferro", "market": "recursos"},
        305: {"name": "Nível inválido", "market": "recursos"},
        900: {"name": "Pão", "market": "consumíveis", "level": 1, "type": "Pão"},
    }


def test_build_recipes_by_id_keeps_each_crafted_item_with_its_known_ingredients() -> None:
    equipments = {
        "items": [
            {
                "ankama_id": 1,
                "name": "Espada",
                "type": {"name": "Espada", "id": 80},
                "recipe": [
                    {"item_ankama_id": 303, "quantity": 3},
                    {"item_ankama_id": 999, "quantity": 1},  # not in the catalogue: left out, as an unnamed one is
                    {"item_ankama_id": 900},  # no quantity: counts 0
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
                "recipe": [{"item_ankama_id": 303}],
            },
            # After every item left out, the next is still read
            {
                "ankama_id": 6,
                "name": "Machado",
                "type": {"name": "Machado", "id": 73},
                "recipe": [{"item_ankama_id": 303}],
            },
        ]
    }
    resources = {"items": [{"ankama_id": 303, "name": "Ferro"}]}
    consumables = {"items": [{"ankama_id": 900, "name": "Pão"}]}
    items = game_api.build_game_items({"equipments": equipments, "resources": resources, "consumables": consumables})

    recipes = game_api.build_recipes_by_id(items, equipments, resources, consumables)

    assert set(recipes) == set(PROFESSION_TO_ITEM_TYPE)
    assert recipes["ferreiro"] == {1: {"recipe": {303: 3, 900: 0}}, 2: {"recipe": {303: 5}}, 6: {"recipe": {303: 0}}}
    assert not any(recipes[p] for p in recipes if p != "ferreiro")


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


def test_one_download_brings_every_language(monkeypatch: pytest.MonkeyPatch) -> None:
    urls = _fake_languages(monkeypatch)

    game_api.download_from_api()

    assert urls == [
        f"https://api.dofusdu.de/dofus3/v1/{language}/items/{path}"
        for language in ("pt", "en", "fr", "es", "de")
        for path in ("equipment/all", "resources/all", "consumables/all")
    ]
    for language in ("pt", "en", "fr", "es", "de"):
        catalogue = load_game_items(get_game_items_path(language))
        assert catalogue[629] == {"name": HAT[language], "market": "equipamentos", "type": f"type-{language}"}
        assert catalogue[10]["name"] == WOOL[language]
    assert get_game_items_path("pt").name == "items.json"  # Portuguese keeps the name it always had
    # The recipes are the same in every language: written once
    assert load_game_recipes(Path("data/game/recipes/alfaiate.json")) == {629: {"recipe": {10: 2}}}


@pytest.mark.parametrize(
    "broken", ["/en/items/equipment", "/fr/items/resources", "/es/items/consumables", "/de/items/equipment"]
)
def test_a_language_that_fails_writes_no_language(monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    _fake_languages(monkeypatch)
    game_api.download_from_api()
    before = _snapshot()
    _fake_languages(monkeypatch, broken)

    with pytest.raises(game_api.ApiError, match="falha ao baixar"):
        game_api.download_from_api()

    assert _snapshot() == before  # nothing written, nothing deleted, in any language


@pytest.mark.parametrize("language", ["it", "PT", "", "pt/../en"])
def test_an_unknown_language_is_never_asked(language: str) -> None:
    with pytest.raises(ValueError, match="unknown game language"):
        game_api.category_urls(language)


def _snapshot() -> dict[str, bytes]:
    """Every file under data/, with its bytes."""
    return {str(p): p.read_bytes() for p in sorted(Path("data").rglob("*")) if p.is_file()}


def test_the_download_writes_recipes_and_catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_api(monkeypatch, GOOD_API)

    old = {
        Path("data/recipes/ferreiro.json"): b'{"Espada": {}}',
        Path("data/game_data/resources.csv"): b"name\nFerro\n",
    }
    for path, content in old.items():  # the old form, from a version that still wrote it
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    game_api.download_from_api()

    assert {path: path.read_bytes() for path in old} == old  # left as they are
    assert load_game_items(Path("data/game/items.json")) == {
        1: {"name": "Espada", "market": "equipamentos", "level": 10, "type": "Espada"},
        2: {"name": "Ferro", "market": "recursos"},
        3: {"name": "Pão", "market": "consumíveis"},
    }
    assert load_game_recipes(Path("data/game/recipes/ferreiro.json")) == {1: {"recipe": {2: 3}}}
    assert load_game_recipes(Path("data/game/recipes/alfaiate.json")) == {}


@pytest.mark.parametrize(
    "category, bad, message",
    [
        ("consumables", requests.ConnectionError("offline"), "falha ao baixar consumables"),
        ("resources", requests.HTTPError("503"), "falha ao baixar resources"),
        ("consumables", ValueError("not json"), "não é JSON válido"),
        ("equipments", [], "esperado um objeto"),
        ("resources", {"items": []}, "lista de itens ausente ou vazia"),
        ("resources", {"data": []}, "lista de itens ausente ou vazia"),
        ("consumables", {"items": [{"name": "Pão"}, {"id": 4}]}, "1 item(ns) sem nome"),
    ],
    ids=["offline", "http-error", "not-json", "not-object", "empty", "no-items", "unnamed"],
)
def test_failed_or_invalid_refresh_keeps_local_data(
    monkeypatch: pytest.MonkeyPatch, category: str, bad: object, message: str
) -> None:
    _fake_api(monkeypatch, GOOD_API)
    game_api.download_from_api()
    before = _snapshot()

    _fake_api(monkeypatch, {**GOOD_API, category: bad})
    with pytest.raises(game_api.ApiError, match=re.escape(message)):
        game_api.download_from_api()

    assert _snapshot() == before  # nothing written, nothing deleted


def test_refresh_without_any_recipe_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    no_recipes = {**GOOD_API, "equipments": {"items": [{"ankama_id": 1, "name": "Espada", "recipe": None}]}}
    _fake_api(monkeypatch, no_recipes)

    with pytest.raises(game_api.ApiError, match="nenhuma receita"):
        game_api.download_from_api()

    assert not Path("data/game").exists()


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
    assert by_language[0] == by_language[1] and by_language[0]["ferreiro"] == {1: {"recipe": {2: 3}}}
    assert game_api.build_game_items(english)[1]["type"] == "Sword"  # the type's name, in the game's language
