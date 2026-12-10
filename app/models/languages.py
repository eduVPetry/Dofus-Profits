"""The languages the program can be used in: the game's (and its API's) and the interface's.

The two are set apart (a player may read the program in English while playing in French), but
either is chosen from these.
"""

from __future__ import annotations

# Each named in itself
LANGUAGES: dict[str, str] = {
    "pt": "Português",
    "en": "English",
    "fr": "Français",
    "es": "Español",
    "de": "Deutsch",
}
DEFAULT_LANGUAGE = "en"  # the language a new player starts in, for the game and the interface
