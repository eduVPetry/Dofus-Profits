"""Keep the interface's translation files in step with the code.

Usage (from anywhere):
    python scripts/translations.py

Every text marked in the code (``_``, ``N_`` and ``ngettext``, from
``app/models/i18n.py``) is extracted to ``app/locale/dofus_profits.pot``. Each language's
``app/locale/<language>/LC_MESSAGES/dofus_profits.po`` then gets the new texts, empty, and loses
the texts no longer in the code; the translations already written are kept. Last, each ``.po`` is
compiled to the ``.mo`` the program reads. Run it after changing a text in the code, and after
writing translations in a ``.po``. ``tests/test_translations.py`` fails while any file is out of step.

Needs Babel (``dev-requirements.txt``); the program itself reads the ``.mo`` files with Python's
own ``gettext``.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from babel import Locale
from babel.messages.catalog import Catalog
from babel.messages.extract import DEFAULT_KEYWORDS, extract_from_file
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po, write_po

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))  # started from anywhere, the program's own code is found

from app.models.i18n import DOMAIN, LOCALE_DIR, SOURCE_LANGUAGE  # noqa: E402
from app.models.languages import LANGUAGES  # noqa: E402

PROJECT = "Dofus Profits"
BUGS = "https://github.com/eduVPetry/Dofus-Profits/issues"
HEADER = (
    "# The texts of Dofus Profits' interface, in {language}. Written in English in the code;\n"
    "# made by scripts/translations.py: only the msgstr lines are written by hand.\n"
    "# Distributed under the GNU GPL v3, as the program.\n"
    "#"
)
FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)
# Lines of the files' headers that change on every run: left out, so the files change only with the texts
UNSTABLE_HEADERS = (b'"POT-Creation-Date: ', b'"PO-Revision-Date: ', b'"Last-Translator: ', b'"Language-Team: ')
# The program's code: the app package, the way to start it, and the scripts the player runs
SOURCES = (
    REPO_ROOT / "app",
    REPO_ROOT / "window.py",
    REPO_ROOT / "scripts" / "backup_data.py",
    REPO_ROOT / "scripts" / "restore_data.py",
    REPO_ROOT / "scripts" / "install_desktop_entry.py",
)
# Comments for translators, put just before the text: "# TRANSLATORS: ..."
COMMENT_TAGS = ("TRANSLATORS:",)
TEMPLATE = LOCALE_DIR / f"{DOMAIN}.pot"
# The languages translated: every interface language but the one the texts are written in
TRANSLATED_LANGUAGES = tuple(language for language in LANGUAGES if language != SOURCE_LANGUAGE)


def source_files() -> list[Path]:
    """Every Python file of the program, in a fixed order."""
    files: list[Path] = []
    for source in SOURCES:
        files.extend(sorted(source.rglob("*.py")) if source.is_dir() else [source])
    return files


def extract(files: Iterable[Path] | None = None) -> Catalog:
    """The texts marked in ``files`` (the program's, by default), each with the files it is in."""
    catalog = new_catalog(None)
    for path in source_files() if files is None else files:
        where = path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else path.name
        for lineno, message, comments, context in extract_from_file(
            "python", path, keywords=DEFAULT_KEYWORDS, comment_tags=COMMENT_TAGS, strip_comment_tags=True
        ):
            catalog.add(message, locations=[(where, lineno)], auto_comments=comments, context=context)
    return catalog


def new_catalog(language: str | None) -> Catalog:
    """An empty catalogue: the template's (``None``), or a language's."""
    name = "every language" if language is None else Locale.parse(language).english_name
    return Catalog(
        locale=language,
        project=PROJECT,
        msgid_bugs_address=BUGS,
        charset="utf-8",
        header_comment=HEADER.format(language=name),
        fuzzy=False,
    )


def translated(catalog: Catalog) -> int:
    """How many texts of ``catalog`` have a translation (every form of a plural one)."""
    count = 0
    for message in catalog:
        if not message.id:
            continue  # the header
        strings = message.string if isinstance(message.string, tuple) else (message.string,)
        count += all(strings)
    return count


def po_path(language: str) -> Path:
    """Where ``language``'s translations are written."""
    return LOCALE_DIR / language / "LC_MESSAGES" / f"{DOMAIN}.po"


def mo_path(language: str) -> Path:
    """Where ``language``'s compiled translations are read by the program."""
    return po_path(language).with_suffix(".mo")


def po_bytes(catalog: Catalog) -> bytes:
    """A catalogue as a ``.po`` or ``.pot`` file. Without line numbers, so a text that moves in the
    code does not change the files."""
    out = BytesIO()
    write_po(out, catalog, width=120, include_lineno=False, sort_output=True)
    lines = out.getvalue().splitlines(keepends=True)
    return b"".join(line for line in lines if not line.startswith(UNSTABLE_HEADERS))


def mo_bytes(catalog: Catalog) -> bytes:
    """A catalogue compiled as the program reads it (``gettext``). Its dates are fixed: the ``.po``
    has none, and the time of compiling would change the file every time."""
    catalog.creation_date = catalog.revision_date = FIXED_DATE
    out = BytesIO()
    write_mo(out, catalog)
    return out.getvalue()


def read_catalog(path: Path, language: str | None = None) -> Catalog:
    """A ``.po`` or ``.pot`` file."""
    with path.open("rb") as file:
        return read_po(file, locale=language)


def updated(language: str, template: Catalog) -> Catalog:
    """``language``'s translations with the template's texts: new ones empty, old ones dropped, the
    rest kept. A text whose wording changed is not matched to its old translation: it starts empty."""
    path = po_path(language)
    if path.exists():
        catalog = read_catalog(path, language)
    else:
        catalog = new_catalog(language)
    catalog.update(template, no_fuzzy_matching=True)
    catalog.obsolete.clear()  # a text no longer in the code is not kept
    return catalog


def main() -> int:
    """Extract, update and compile every language's files. Returns the exit code."""
    template = extract()
    TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    TEMPLATE.write_bytes(po_bytes(template))
    for language in TRANSLATED_LANGUAGES:
        catalog = updated(language, template)
        po_path(language).parent.mkdir(parents=True, exist_ok=True)
        po_path(language).write_bytes(po_bytes(catalog))
        # Read back, as the tests compile it: the same .mo from the same .po
        mo_path(language).write_bytes(mo_bytes(read_catalog(po_path(language), language)))
        print(f"{language}: {translated(catalog)} of {len(template)} texts translated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
