"""The interface's language: every text the player reads goes through ``_`` (or ``ngettext`` when it
counts something, ``pgettext`` when the same English means two things).

The texts are written in English, which is also what is shown when a text has no translation.
The other languages' translations, Portuguese included, are in ``app/locale/<language>/LC_MESSAGES/dofus_profits.po``,
compiled to the ``.mo`` file beside it; ``scripts/translations.py`` extracts the texts and compiles
them. A text that must be written before the language is known (a constant) is marked with ``N_``,
which only marks it, and translated with ``_`` where it is shown.

The interface's language is apart from the game's, though both are chosen from
``app/models/languages.py``: a player may read the program in English while playing in French.
Both interfaces share the language set here; it is changed only while nothing runs in the background.
"""

from __future__ import annotations

import gettext
from pathlib import Path

from .languages import LANGUAGES

SOURCE_LANGUAGE = "en"  # the language the texts are written in: it needs no translation

DOMAIN = "dofus_profits"
LOCALE_DIR = Path(__file__).resolve().parent.parent / "locale"

_translations: gettext.NullTranslations = gettext.NullTranslations()
_language = SOURCE_LANGUAGE


def set_language(language: str) -> None:
    """Show the interface in ``language`` from now on (one of ``LANGUAGES``). A language
    whose translations are missing shows the texts in English."""
    global _translations, _language
    if language not in LANGUAGES:
        raise ValueError(f"not an interface language: {language!r}")
    if language == SOURCE_LANGUAGE:
        _translations = gettext.NullTranslations()
    else:
        _translations = gettext.translation(DOMAIN, LOCALE_DIR, languages=[language], fallback=True)
    _language = language


def language() -> str:
    """The interface's language now."""
    return _language


def _(text: str) -> str:
    """``text`` in the interface's language."""
    return _translations.gettext(text)


def ngettext(singular: str, plural: str, n: int) -> str:
    """The text for ``n`` things, in the interface's language: ``singular`` for 1 in English."""
    return _translations.ngettext(singular, plural, n)


def pgettext(context: str, text: str) -> str:
    """``text`` in the interface's language, where ``context`` tells apart two meanings of it."""
    return _translations.pgettext(context, text)


def N_(text: str) -> str:
    """Mark ``text`` for translation without translating it: it is translated where it is shown."""
    return text


def in_language(language: str, text: str) -> str:
    """``text`` in ``language`` (one of ``LANGUAGES``), whatever the interface's language now: for
    texts written for every language at once, as the application menu's entry."""
    if language not in LANGUAGES:
        raise ValueError(f"not an interface language: {language!r}")
    if language == SOURCE_LANGUAGE:
        return text
    return gettext.translation(DOMAIN, LOCALE_DIR, languages=[language], fallback=True).gettext(text)
