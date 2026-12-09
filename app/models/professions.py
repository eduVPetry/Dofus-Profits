"""Which item types each profession crafts (domain knowledge). The recipes downloaded from the
API are sorted by it (``app/services/game_api.py``), and ``config.yaml``'s professions are checked
against it, so the list of professions is kept in one place.

A type is known by its id in the API, the same in every language of the game; its Portuguese
name is kept beside it, only to be read here. "Item de criação" (faz-tudo) was listed by name
before, but no item of the API has that type, so it has no id to keep."""

from .i18n import N_

# Each profession as config.yaml names it, in Portuguese; shown as ``_(profession)``, in the interface's language
PROFESSION_TO_ITEM_TYPE: dict[str, dict[int, str]] = {
    N_("alfaiate"): {
        43: "Capa",
        27: "Chapéu",
    },
    N_("alquimista"): {
        151: "Bebida",
        60: "Essência de guardião de calabouço",
        165: "Material de alquimia",
        96: "Poção",
        144: "Poção de forjamagia",
        25: "Poção de teletransporte",
        168: "Preparação",
        201: "Tintura",
    },
    N_("caçador"): {
        150: "Carne comestível",
    },
    N_("escultor"): {
        39: "Arco",
        125: "Bastão",
        65: "Varinha",
    },
    N_("fabricante"): {
        87: "Escudo",
        124: "Prismaradita",
        23: "Troféu",
    },
    N_("fazendeiro"): {
        30: "Guloseima",
        88: "Pão",
        129: "Óleo",
    },
    N_("faz-tudo"): {
        50: "Chave",
        228: "Fragmalma",
        104: "Prisma",
        205: "Rede de captura",
    },
    N_("ferreiro"): {
        93: "Adaga",
        80: "Espada",
        163: "Gadanha",
        111: "Lança",
        73: "Machado",
        42: "Martelo",
        52: "Pá",
        199: "Picareta",
    },
    N_("joalheiro"): {
        33: "Amuleto",
        17: "Anel",
    },
    N_("lenhador"): {
        62: "Extrato",
        149: "Gravura de forjamagia",
        170: "Tábua",
    },
    N_("mineiro"): {
        153: "Liga",
        184: "Orbe de forjamagia",
        189: "Pedra de alma",
        66: "Pedra preciosa",
    },
    N_("pescador"): {
        64: "Peixe comestível",
        72: "Líquido",
    },
    N_("sapateiro"): {
        45: "Botas",
        58: "Cinto",
    },
}
ITEM_TYPE_TO_PROFESSION: dict[int, str] = {
    type_id: profession for profession, types in PROFESSION_TO_ITEM_TYPE.items() for type_id in types
}
