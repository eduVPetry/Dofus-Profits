"""The languages the game (and its API) can be played in."""

from __future__ import annotations

# Each named in itself; Portuguese by default
GAME_LANGUAGES: dict[str, str] = {
    "pt": "Português",
    "en": "English",
    "fr": "Français",
    "es": "Español",
    "de": "Deutsch",
}
GAME_LANGUAGE_DEFAULT = "pt"
