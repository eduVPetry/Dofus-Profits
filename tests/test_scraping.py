from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import requests

from app import scraping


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

    result = scraping.build_id_name_map(coll1, coll2)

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

    recipes = scraping.build_recipes(id_to_name, equipments)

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

    recipes = scraping.build_recipes(id_to_name, equipments)

    # all professions should still exist (the function pre-fills them)
    for prof in scraping.PROFESSION_TO_ITEM_TYPE:
        assert prof in recipes

    # but no recipe was actually added, because profession lookup failed
    assert all(len(v) == 0 for v in recipes.values())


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

    result = scraping.fetch_json(session, "http://example.com", {"a": 1})

    assert called["url"] == "http://example.com"
    assert called["params"] == {"a": 1}
    assert called["timeout"] == 30
    assert result == {"hello": "world"}


def test_scrape_writes_one_file_per_profession(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # 1) force output dir to be inside tmp
    monkeypatch.setattr(
        scraping, "Path", lambda p="app/recipes": tmp_path / "app" / "recipes" if p == "app/recipes" else Path(p)
    )

    # 2) fake fetch data: we return minimal payloads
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

    monkeypatch.setattr(scraping, "fetch_json", fake_fetch_json)

    # 3) avoid real HTTP session config
    monkeypatch.setattr(scraping, "make_session", lambda: object())

    # act
    scraping.scrape()

    outdir = tmp_path / "app" / "recipes"
    assert outdir.exists()
    # we know only alfaiate will get data
    alf_file = outdir / "alfaiate.json"
    assert alf_file.exists()

    saved = json.loads(alf_file.read_text(encoding="utf-8"))
    # we should have exactly our crafted item in there
    assert "Chapéu Teste" in saved
    assert saved["Chapéu Teste"]["recipe"] == {"Lã de Papatudo": 3}


def test_make_session_sets_headers() -> None:
    s = scraping.make_session()
    assert s.headers["accept"] == "application/json"
