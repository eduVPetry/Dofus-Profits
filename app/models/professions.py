"""Which item types each profession crafts (domain knowledge). The recipes downloaded from the
API are sorted by it (``app/services/game_api.py``), and ``config.yaml``'s professions are checked
against it, so the list of professions is kept in one place.

A type is known by its id in the API, the same in every language of the game; its English name is
kept beside it, only to be read here. The handyman's "Crafting item" was listed by name before, but
no item of the API has that type, so it has no id to keep."""

from .i18n import N_, _

# Each profession as config.yaml and the data files name it; shown with ``profession_label``
PROFESSION_TO_ITEM_TYPE: dict[str, dict[int, str]] = {
    "tailor": {
        43: "Cloak",
        27: "Hat",
    },
    "alchemist": {
        151: "Drink",
        60: "Dungeon keeper essence",
        165: "Alchemy equipment",
        96: "Potion",
        144: "Smithmagic potion",
        25: "Teleportation potion",
        168: "Preparation",
        201: "Dye",
    },
    "hunter": {
        150: "Edible meat",
    },
    "carver": {
        39: "Bow",
        125: "Staff",
        65: "Wand",
    },
    "artificer": {
        87: "Shield",
        124: "Prysmaradite",
        23: "Trophy",
    },
    "farmer": {
        30: "Treat",
        88: "Bread",
        129: "Oil",
    },
    "handyman": {
        50: "Key",
        228: "Soul Splinter",
        104: "Prism",
        205: "Capturing net",
    },
    "smith": {
        93: "Dagger",
        80: "Sword",
        163: "Scythe",
        111: "Lance",
        73: "Axe",
        42: "Hammer",
        52: "Shovel",
        199: "Pickaxe",
    },
    "jeweller": {
        33: "Amulet",
        17: "Ring",
    },
    "lumberjack": {
        62: "Substrate",
        149: "Smithmagic Engraving",
        170: "Plank",
    },
    "miner": {
        153: "Alloy",
        184: "Smithmagic orb",
        189: "Soul stone",
        66: "Precious stone",
    },
    "fisherman": {
        64: "Edible fish",
        72: "Liquid",
    },
    "shoemaker": {
        45: "Boots",
        58: "Belt",
    },
}
ITEM_TYPE_TO_PROFESSION: dict[int, str] = {
    type_id: profession for profession, types in PROFESSION_TO_ITEM_TYPE.items() for type_id in types
}

# How each profession is shown, in the interface's language: the program's texts are written in
# Portuguese and translated from there
PROFESSION_LABELS: dict[str, str] = {
    "tailor": N_("alfaiate"),
    "alchemist": N_("alquimista"),
    "hunter": N_("caçador"),
    "carver": N_("escultor"),
    "artificer": N_("fabricante"),
    "farmer": N_("fazendeiro"),
    "handyman": N_("faz-tudo"),
    "smith": N_("ferreiro"),
    "jeweller": N_("joalheiro"),
    "lumberjack": N_("lenhador"),
    "miner": N_("mineiro"),
    "fisherman": N_("pescador"),
    "shoemaker": N_("sapateiro"),
}

# The Portuguese names older versions gave the professions, in config.yaml and as the names of the
# data files: still accepted in config.yaml, and used to find the files the program renames at start
LEGACY_PROFESSION_NAMES: dict[str, str] = {legacy: profession for profession, legacy in PROFESSION_LABELS.items()}


def profession_label(profession: str) -> str:
    """How a profession is shown, in the interface's language ("smith" is "ferreiro" in Portuguese)."""
    return _(PROFESSION_LABELS.get(profession, profession))
