"""Which item types each profession crafts (domain knowledge). The recipes downloaded from the
API are sorted by it (``app/services/game_api.py``), and ``config.yaml``'s professions are checked
against it (CFG-04: one list of professions)."""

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
