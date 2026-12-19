"""Which item types each profession manufactures (domain knowledge). The recipes downloaded from the
API are sorted by it (``app/services/game_api.py``), and ``config.yaml``'s professions are checked
against it, so the list of professions is kept in one place.

A type is known by its id in the API, the same in every language of the game; its English name is
kept beside it, only to be read here."""

from .i18n import N_, _

# Each profession as config.yaml and the data files name it; shown with ``profession_label``, in the
# interface's language
PROFESSION_TO_ITEM_TYPE: dict[str, dict[int, str]] = {
    N_("tailor"): {
        43: "Cloak",
        27: "Hat",
    },
    N_("alchemist"): {
        151: "Drink",
        60: "Dungeon keeper essence",
        165: "Alchemy equipment",
        96: "Potion",
        70: "Conquest potion",
        144: "Smithmagic potion",
        25: "Teleportation potion",
        168: "Preparation",
        201: "Dye",
    },
    N_("hunter"): {
        150: "Edible meat",
    },
    N_("breeder"): {
        205: "Capturing net",
        249: "Makina",
        257: "Paddock Fuel",
    },
    N_("carver"): {
        39: "Bow",
        125: "Staff",
        65: "Wand",
    },
    N_("artificer"): {
        87: "Shield",
        124: "Prysmaradite",
        23: "Trophy",
    },
    N_("farmer"): {
        30: "Treat",
        88: "Bread",
        129: "Oil",
    },
    N_("handyman"): {
        50: "Key",
        228: "Soul Splinter",
        104: "Prism",
        259: "Smithmagic Shard",
    },
    N_("smith"): {
        93: "Dagger",
        80: "Sword",
        163: "Scythe",
        111: "Lance",
        73: "Axe",
        42: "Hammer",
        52: "Shovel",
        199: "Pickaxe",
    },
    N_("jeweller"): {
        33: "Amulet",
        17: "Ring",
    },
    N_("lumberjack"): {
        62: "Substrate",
        149: "Smithmagic Engraving",
        170: "Plank",
    },
    N_("miner"): {
        153: "Alloy",
        184: "Smithmagic orb",
        189: "Soul stone",
        66: "Precious stone",
        260: "Smithmagic Gem",
    },
    N_("fisherman"): {
        64: "Edible fish",
        72: "Liquid",
    },
    N_("shoemaker"): {
        45: "Boots",
        58: "Belt",
    },
}
ITEM_TYPE_TO_PROFESSION: dict[int, str] = {
    type_id: profession for profession, types in PROFESSION_TO_ITEM_TYPE.items() for type_id in types
}


# The choice of every profession at once, in the window: never a profession of config.yaml or a file's name
ALL_PROFESSIONS = N_("all professions")


def profession_label(profession: str) -> str:
    """How a profession is shown, in the interface's language ("smith" is "ferreiro" in Portuguese)."""
    return _(profession)
