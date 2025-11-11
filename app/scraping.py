from __future__ import annotations

from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .io_utils import save_csv_data, save_json_data

BASE = "https://api.dofusdu.de/dofus3/v1/pt/items"

HEADERS: dict[str, str] = {"accept": "application/json"}
PARAMS: dict[str, str | int] = {
    "sort[level]": "desc",
    "filter[min_level]": 1,
    "filter[max_level]": 200,
}

CATEGORIES: dict[str, str] = {
    "equipments": f"{BASE}/equipment/all",
    "resources": f"{BASE}/resources/all",
    "consumables": f"{BASE}/consumables/all",
}

PROFESSION_TO_ITEM_TYPE: dict[str, list[str]] = {
    "alfaiate": [
        "Capa",
        "Chapéu",
    ],
    "alquimista": [
        "Bebida",
        "Essência de guardião de calabouço",
        "Material de alquimia",
        "Poção",
        "Poção de forjamagia",
        "Poção de teletransporte",
        "Preparação",
        "Tintura",
    ],
    "caçador": [
        "Carne comestível",
    ],
    "escultor": [
        "Arco",
        "Bastão",
        "Varinha",
    ],
    "fabricante": [
        "Escudo",
        "Prismaradita",
        "Troféu",
    ],
    "fazendeiro": [
        "Guloseima",
        "Pão",
        "Óleo",
    ],
    "faz-tudo": [
        "Chave",
        "Fragmalma",
        "Item de criação",
        "Prisma",
        "Rede de captura",
    ],
    "ferreiro": [
        "Adaga",
        "Espada",
        "Gadanha",
        "Lança",
        "Machado",
        "Martelo",
        "Pá",
        "Picareta",
    ],
    "joalheiro": [
        "Amuleto",
        "Anel",
    ],
    "lenhador": [
        "Extrato",
        "Gravura de forjamagia",
        "Tábua",
    ],
    "mineiro": [
        "Liga",
        "Orbe de forjamagia",
        "Pedra de alma",
        "Pedra preciosa",
    ],
    "pescador": [
        "Peixe comestível",
        "Líquido",
    ],
    "sapateiro": [
        "Botas",
        "Cinto",
    ],
}
ITEM_TYPE_TO_PROFESSION: dict[str, str] = {
    item_type: prof for prof, types in PROFESSION_TO_ITEM_TYPE.items() for item_type in types
}


def make_session() -> requests.Session:
    """Create a requests session with retry/backoff."""
    session = requests.Session()
    session.headers.update(HEADERS)

    retry = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def fetch_json(session: requests.Session, url: str, params: dict[str, Any]) -> dict[str, Any]:
    r = session.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def build_id_name_map(*collections: dict[str, Any]) -> dict[int, str]:
    """Map ankama_id -> name across multiple item collections."""
    id_to_name: dict[int, str] = {}
    for coll in collections:
        for item in coll.get("items", []):
            # Some endpoints may have missing fields; guard accordingly.
            ankama_id = item.get("ankama_id")
            name = item.get("name")
            if ankama_id is not None and name:
                id_to_name[ankama_id] = name
    return id_to_name


def build_recipes(id_to_name: dict[int, str], *collections: dict[str, Any]) -> dict[str, Any]:
    """Build recipes per profession from multiple item collections."""
    recipes: dict[str, dict[str, Any]] = {p: {} for p in PROFESSION_TO_ITEM_TYPE.keys()}

    for coll in collections:
        for item in coll.get("items", []):
            recipe = item.get("recipe")
            if not recipe:
                continue

            # Determine profession by the equipment's type
            item_type = (item.get("type") or {}).get("name", "")
            profession = ITEM_TYPE_TO_PROFESSION.get(item_type)
            if not profession:
                continue

            # Translate recipe component IDs -> names
            recipe_dict: dict[str, int] = {}
            for component in recipe:
                rid = component.get("item_ankama_id")
                qty = component.get("quantity", 0)
                rname = id_to_name.get(rid)
                if rname:  # skip if we couldn't resolve the name
                    recipe_dict[rname] = qty

            eq_name = item.get("name")
            level = item.get("level")
            if eq_name and recipe_dict:
                recipes[profession][eq_name] = {"level": level, "recipe": recipe_dict}

    return recipes


def scrape() -> None:  # pragma: no mutate
    print("Iniciando scraping das receitas.")

    session = make_session()

    # Fetch all categories
    print("→ Baixando categorias...")
    data: dict[str, Any] = {key: fetch_json(session, url, PARAMS) for key, url in CATEGORIES.items()}

    # Build a global ID -> name map from all categories
    print("→ Construindo mapa de IDs e receitas...")
    id_to_name = build_id_name_map(*data.values())

    # Build recipes
    recipes = build_recipes(id_to_name, *data.values())

    # Save all JSON to recipes/
    print("→ Salvando arquivos...")
    recipes_dir = Path("app/recipes")

    for profession, payload in recipes.items():
        recipe_filename = recipes_dir / f"{profession}.json"
        save_json_data(payload, recipe_filename)

    # Save item names CSVs to game_data/
    game_data_dir = Path("app/game_data")

    for category in CATEGORIES.keys():
        csv_path = game_data_dir / f"{category}.csv"
        items = data.get(category, {}).get("items", [])
        save_csv_data(items, csv_path, fields=["name"])

    print("Scraping finalizado com sucesso.", end="\n\n")


if __name__ == "__main__":
    scrape()
