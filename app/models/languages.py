"""The languages the game (and its API) can be played in."""

from __future__ import annotations

# Each named in itself
GAME_LANGUAGES: dict[str, str] = {
    "pt": "Português",
    "en": "English",
    "fr": "Français",
    "es": "Español",
    "de": "Deutsch",
}
GAME_LANGUAGE_DEFAULT = "en"  # the language a new player starts in
# The language the program was first written for: older files name their items in it, a state.yaml
# from before the setting played in it, and its catalogue keeps the name it always had (items.json)
ORIGINAL_GAME_LANGUAGE = "pt"
