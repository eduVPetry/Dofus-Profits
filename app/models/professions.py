"""Which item types each profession crafts (domain knowledge). The recipes downloaded from the
API are sorted by it (``app/services/game_api.py``), and ``config.yaml``'s professions are checked
against it, so the list of professions is kept in one place.

A type is known by its id in the API, the same in every language of the game; its Portuguese
name is kept beside it, only to be read here. "Item de criação" (faz-tudo) was listed by name
before, but no item of the API has that type, so it has no id to keep."""

PROFESSION_TO_ITEM_TYPE: dict[str, dict[int, str]] = {
    "alfaiate": {
        43: "Capa",
        27: "Chapéu",
    },
    "alquimista": {
        151: "Bebida",
        60: "Essência de guardião de calabouço",
        165: "Material de alquimia",
        96: "Poção",
        144: "Poção de forjamagia",
        25: "Poção de teletransporte",
        168: "Preparação",
        201: "Tintura",
    },
    "caçador": {
        150: "Carne comestível",
    },
    "escultor": {
        39: "Arco",
        125: "Bastão",
        65: "Varinha",
    },
    "fabricante": {
        87: "Escudo",
        124: "Prismaradita",
        23: "Troféu",
    },
    "fazendeiro": {
        30: "Guloseima",
        88: "Pão",
        129: "Óleo",
    },
    "faz-tudo": {
        50: "Chave",
        228: "Fragmalma",
        104: "Prisma",
        205: "Rede de captura",
    },
    "ferreiro": {
        93: "Adaga",
        80: "Espada",
        163: "Gadanha",
        111: "Lança",
        73: "Machado",
        42: "Martelo",
        52: "Pá",
        199: "Picareta",
    },
    "joalheiro": {
        33: "Amuleto",
        17: "Anel",
    },
    "lenhador": {
        62: "Extrato",
        149: "Gravura de forjamagia",
        170: "Tábua",
    },
    "mineiro": {
        153: "Liga",
        184: "Orbe de forjamagia",
        189: "Pedra de alma",
        66: "Pedra preciosa",
    },
    "pescador": {
        64: "Peixe comestível",
        72: "Líquido",
    },
    "sapateiro": {
        45: "Botas",
        58: "Cinto",
    },
}
ITEM_TYPE_TO_PROFESSION: dict[int, str] = {
    type_id: profession for profession, types in PROFESSION_TO_ITEM_TYPE.items() for type_id in types
}
