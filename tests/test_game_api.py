"""The API download: recipes sorted by profession, and nothing written when it fails."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import requests

from app.models.io_utils import load_csv_data, load_data, load_game_items, load_game_recipes
from app.models.professions import PROFESSION_TO_ITEM_TYPE
from app.services import game_api


def test_build_id_name_map_merges_and_skips_missing() -> None:
    coll1 = {
        "items": [
            {"ankama_id": 1, "name": "Madeira"},
            {"ankama_id": 2, "name": "Ferro"},
            {"ankama_id": None, "name": "??"},  # ignored
            {"ankama_id": 3, "name": ""},  # ignored
        ]
    }
    coll2 = {
        "items": [
            {"ankama_id": 4, "name": "Couro"},
        ]
    }

    result = game_api.build_id_name_map(coll1, coll2)

    assert result == {
        1: "Madeira",
        2: "Ferro",
        4: "Couro",
    }


def test_build_recipes_creates_per_profession_dicts() -> None:
    # suppose equipments endpoint returned this:
    equipments = {
        "items": [
            {
                "name": "Chapéu Teste",
                "level": 50,
                "type": {"name": "Chapéu"},  # -> alfaiate
                "recipe": [
                    {"item_ankama_id": 10, "quantity": 5},
                    {"item_ankama_id": 11, "quantity": 2},
                ],
            },
            {
                "name": "Sem Receita",
                "level": 10,
                "type": {"name": "Chapéu"},
                "recipe": [],
            },
        ]
    }

    # and we can resolve ankama_id -> name like this
    id_to_name = {
        10: "Lã de Papatudo",
        11: "Pó de Eniripsa",
    }

    recipes = game_api.build_recipes(id_to_name, equipments)

    # build_recipes always returns every profession as a key
    assert "alfaiate" in recipes
    # this one should have the crafted item
    assert "Chapéu Teste" in recipes["alfaiate"]

    hat_recipe = recipes["alfaiate"]["Chapéu Teste"]
    assert hat_recipe["level"] == 50
    assert hat_recipe["recipe"] == {
        "Lã de Papatudo": 5,
        "Pó de Eniripsa": 2,
    }

    # item without recipe should be ignored
    assert "Sem Receita" not in recipes["alfaiate"]


def test_build_recipes_skips_items_with_unknown_type() -> None:
    equipments = {
        "items": [
            {
                "name": "Coisa Estranha",
                "level": 42,
                "type": {"name": "Tipo Que Nao Existe"},  # not in ITEM_TYPE_TO_PROFESSION
                "recipe": [
                    {"item_ankama_id": 10, "quantity": 1},
                ],
            }
        ]
    }
    id_to_name = {
        10: "Madeira",
    }

    recipes = game_api.build_recipes(id_to_name, equipments)

    # all professions should still exist (the function pre-fills them)
    for prof in PROFESSION_TO_ITEM_TYPE:
        assert prof in recipes

    # but no recipe was actually added, because profession lookup failed
    assert all(len(v) == 0 for v in recipes.values())


def test_build_recipes_goes_on_after_an_item_it_leaves_out() -> None:
    hat = {"name": "Chapéu", "level": 5, "type": {"name": "Chapéu"}, "recipe": [{"item_ankama_id": 10, "quantity": 2}]}
    equipments = {
        "items": [
            {"name": "Sem receita", "level": 1, "type": {"name": "Chapéu"}, "recipe": []},
            {"name": "Coisa Estranha", "level": 1, "type": {"name": "Tipo Que Nao Existe"}, "recipe": hat["recipe"]},
            {
                "name": "Ingrediente desconhecido",
                "level": 1,
                "type": {"name": "Chapéu"},
                "recipe": [{"item_ankama_id": 99}],
            },
            hat,
        ]
    }

    recipes = game_api.build_recipes({10: "Madeira"}, equipments)

    # each of the first three is left out, and the item after them is still read
    assert recipes["alfaiate"] == {"Chapéu": {"recipe": {"Madeira": 2}, "level": 5}}


def test_an_ingredient_listed_without_a_quantity_counts_0() -> None:
    # Never seen in the game data; kept as 0, so it adds nothing to the craft cost
    equipments = {
        "items": [{"name": "Chapéu", "level": 5, "type": {"name": "Chapéu"}, "recipe": [{"item_ankama_id": 10}]}]
    }

    recipes = game_api.build_recipes({10: "Madeira"}, equipments)

    assert recipes["alfaiate"]["Chapéu"]["recipe"] == {"Madeira": 0}


def test_build_recipes_leaves_out_an_unknown_level() -> None:
    equipments = {
        "items": [
            {
                "name": "Chapéu",
                "level": None,
                "type": {"name": "Chapéu"},
                "recipe": [{"item_ankama_id": 10, "quantity": 1}],
            },
        ]
    }

    recipes = game_api.build_recipes({10: "Madeira"}, equipments)

    assert recipes["alfaiate"]["Chapéu"] == {"recipe": {"Madeira": 1}}  # no "level": null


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
    # The autouse `_isolated_cwd` fixture makes tmp_path the CWD, so both
    # data/recipes and data/game_data are written inside it, never in the real data.

    # 1) fake fetch data: we return minimal payloads
    def fake_fetch_json(
        session: requests.Session, url: str, params: dict[str, Any]
    ) -> dict[str, list[dict[str, Any]]] | None:
        if "equipment" in url:
            # return 1 equipment with a recipe
            return {
                "items": [
                    {
                        "name": "Chapéu Teste",
                        "level": 100,
                        "type": {"name": "Chapéu"},
                        "recipe": [
                            {"item_ankama_id": 10, "quantity": 3},
                        ],
                    }
                ]
            }
        else:
            # for resources / consumables, just return an id-name
            return {
                "items": [
                    {"ankama_id": 10, "name": "Lã de Papatudo"},
                ]
            }

    monkeypatch.setattr(game_api, "fetch_json", fake_fetch_json)

    # 2) avoid real HTTP session config
    monkeypatch.setattr(game_api, "make_session", lambda: object())

    # act
    game_api.download_from_api()

    outdir = tmp_path / "data" / "recipes"
    assert outdir.exists()
    # we know only alfaiate will get data
    alf_file = outdir / "alfaiate.json"
    assert alf_file.exists()

    saved = json.loads(alf_file.read_text(encoding="utf-8"))
    # we should have exactly our crafted item in there
    assert "Chapéu Teste" in saved
    assert saved["Chapéu Teste"]["recipe"] == {"Lã de Papatudo": 3}

    # catalogue CSVs must also land inside tmp_path, never in the real repo
    game_data = tmp_path / "data" / "game_data"
    assert (game_data / "equipments.csv").read_text(encoding="utf-8").splitlines() == ["name", "Chapéu Teste"]
    assert (game_data / "resources.csv").exists()
    assert (game_data / "consumables.csv").exists()


def test_make_session_sets_headers() -> None:
    s = game_api.make_session()
    assert s.headers["accept"] == "application/json"


# ---------------------------------------------------------------- keyed by the game's item id
def test_build_game_items_keeps_each_item_by_its_id() -> None:
    data: dict[str, dict[str, Any]] = {
        "equipments": {
            "items": [
                {"ankama_id": 44, "name": "Espada de graveto", "level": 7, "type": {"name": "Espada", "id": 80}},
                {"ankama_id": 45, "name": "Astuto", "level": 59, "type": {"name": "Varinha"}},
                {"ankama_id": 46, "name": "Astuto", "level": 100, "type": {"name": "Troféu"}},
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
        "consumables": {"items": [{"ankama_id": 900, "name": "Pão", "level": 1, "type": {"name": "Pão"}}]},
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


def test_build_recipes_by_id_follows_the_rules_of_the_recipes_by_name() -> None:
    equipments = {
        "items": [
            {
                "ankama_id": 1,
                "name": "Espada",
                "type": {"name": "Espada"},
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
                "type": {"name": "Espada"},
                "recipe": [{"item_ankama_id": 303, "quantity": 5}],
            },
            {
                "ankama_id": 3,
                "name": "Sem profissão",
                "type": {"name": "Tipo desconhecido"},
                "recipe": [{"item_ankama_id": 303, "quantity": 1}],
            },
            {"ankama_id": 4, "name": "Sem receita", "type": {"name": "Espada"}, "recipe": []},
            {
                "ankama_id": 5,
                "name": "Só desconhecidos",
                "type": {"name": "Espada"},
                "recipe": [{"item_ankama_id": 999, "quantity": 1}],
            },
            {"name": "Sem id", "type": {"name": "Espada"}, "recipe": [{"item_ankama_id": 303, "quantity": 1}]},
        ]
    }
    resources = {"items": [{"ankama_id": 303, "name": "Ferro"}]}
    consumables = {"items": [{"ankama_id": 900, "name": "Pão"}]}
    items = game_api.build_game_items({"equipments": equipments, "resources": resources, "consumables": consumables})

    recipes = game_api.build_recipes_by_id(items, equipments, resources, consumables)

    assert set(recipes) == set(PROFESSION_TO_ITEM_TYPE)
    assert recipes["ferreiro"] == {1: {"recipe": {303: 3, 900: 0}}, 2: {"recipe": {303: 5}}}
    assert not any(recipes[p] for p in recipes if p != "ferreiro")


# ---------------------------------------------------------------- refresh safety: a failure writes nothing
GOOD_API: dict[str, Any] = {
    "equipments": {
        "items": [
            {
                "ankama_id": 1,
                "name": "Espada",
                "level": 10,
                "type": {"name": "Espada"},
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


def _snapshot() -> dict[str, bytes]:
    """Every file under data/, with its bytes."""
    return {str(p): p.read_bytes() for p in sorted(Path("data").rglob("*")) if p.is_file()}


def test_the_download_writes_recipes_and_catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_api(monkeypatch, GOOD_API)

    game_api.download_from_api()

    assert load_data(Path("data/recipes/ferreiro.json")) == {"Espada": {"level": 10, "recipe": {"Ferro": 3}}}
    assert load_csv_data(Path("data/game_data/resources.csv")) == ["Ferro"]
    # The same, keyed by the game's item id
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

    assert not Path("data/recipes").exists()
