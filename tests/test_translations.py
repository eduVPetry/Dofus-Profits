"""The interface's translations: every text the player reads is marked in the code, the translation
files hold every marked text, and the language chosen is the one shown.

The interfaces' own behaviour in each language is tested with them (``test_flows.py`` and
``test_window.py``)."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest
from flow_harness import translate_to

from app.models import i18n
from app.models.dofus_types import MARKETS
from app.models.languages import LANGUAGES

ROOT = Path(__file__).resolve().parent.parent


def _script() -> ModuleType:
    """scripts/translations.py, loaded as a module."""
    spec = importlib.util.spec_from_file_location("translations", ROOT / "scripts" / "translations.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["translations"] = module
    spec.loader.exec_module(module)
    return module


translations = _script()
RUN_IT = "run python scripts/translations.py"


# ---------------------------------------------------------------- the files, in step with the code
def test_the_template_holds_every_text_marked_in_the_code() -> None:
    assert translations.TEMPLATE.read_bytes() == translations.po_bytes(translations.extract()), RUN_IT


@pytest.mark.parametrize("language", ["pt", "fr", "es", "de"])
def test_each_language_has_a_file_with_every_text(language: str) -> None:
    template = translations.read_catalog(translations.TEMPLATE)
    path = translations.po_path(language)
    assert path.read_bytes() == translations.po_bytes(translations.updated(language, template)), RUN_IT


@pytest.mark.parametrize("language", ["pt", "fr", "es", "de"])
def test_each_compiled_file_is_its_po_compiled(language: str) -> None:
    catalog = translations.read_catalog(translations.po_path(language), language)
    assert translations.mo_path(language).read_bytes() == translations.mo_bytes(catalog), RUN_IT


def test_every_language_but_english_is_translated() -> None:
    assert set(translations.TRANSLATED_LANGUAGES) == set(LANGUAGES) - {"en"}


def _placeholders(text: str) -> set[str]:
    """The ``{name}`` and ``%d`` a text is completed with."""
    # A name or a number, maybe with a format: "{ingredient id: whole quantity}" is a text
    return set(re.findall(r"\{\w*(?:[:!][^{}]*)?\}|%[sd]", text))


@pytest.mark.parametrize("language", ["pt", "fr", "es", "de"])
def test_a_translation_keeps_the_texts_placeholders(language: str) -> None:
    for message in translations.read_catalog(translations.po_path(language), language):
        if not message.id:
            continue  # the header
        ids = message.id if isinstance(message.id, tuple) else (message.id,)
        strings = message.string if isinstance(message.string, tuple) else (message.string,)
        wanted = set().union(*map(_placeholders, ids))
        for string in strings:
            # A plural's singular may say "one" instead of {n}; any other placeholder must be the text's
            assert not string or _placeholders(string) <= wanted, (language, message.id, string)


@pytest.mark.parametrize("language", ["pt", "fr", "es", "de"])
def test_a_translation_is_one_languages_text(language: str) -> None:
    # Not every language's at once, as a dictionary pasted whole into one entry once was
    for message in translations.read_catalog(translations.po_path(language), language):
        texts = [*(message.id if isinstance(message.id, tuple) else (message.id,))]
        texts += [*(message.string if isinstance(message.string, tuple) else (message.string,))]
        assert not any(text.startswith("{'") for text in texts), (language, message.id)


@pytest.mark.parametrize("language", ["pt", "fr", "es", "de"])
def test_every_text_is_translated(language: str) -> None:
    catalog = translations.read_catalog(translations.po_path(language), language)

    assert translations.translated(catalog) == len(catalog), RUN_IT


@pytest.mark.parametrize("language", ["pt", "fr", "es", "de"])
def test_a_yes_or_no_question_shows_the_letters_its_language_takes(language: str) -> None:
    i18n.set_language(language)
    yes, no = i18n.pgettext("yes", "y").upper(), i18n.pgettext("no", "n").upper()
    questions = [text for text in translations.read_catalog(translations.TEMPLATE) if "[Y/N]" in str(text.id)]

    assert questions  # the check reads something
    for question in questions:
        assert f"[{yes}/{no}]" in i18n._(question.id), question.id
    ready = i18n._("Ready to start reading the {market} prices? [Enter y/Y] ")
    assert f"{yes.lower()}/{yes}]" in ready


def test_the_files_are_made_again_when_the_code_changes(tmp_path: Path) -> None:
    code = tmp_path / "module.py"
    code.write_text('from app.models.i18n import _\n\nprint(_("Hello"))\nprint("not marked")\n', encoding="utf-8")

    catalog = translations.extract([code])

    assert [message.id for message in catalog if message.id] == ["Hello"]


def test_a_new_text_is_added_empty_and_an_old_one_dropped() -> None:
    template = translations.read_catalog(translations.TEMPLATE)
    template.add("A new text")
    template.delete("Quit")

    catalog = translations.updated("pt", template)

    assert not catalog["A new text"].string
    assert catalog.get("Quit") is None and "Quit" not in catalog.obsolete


# ---------------------------------------------------------------- every text the player reads is marked
# Texts of the program's code that the player reads and that are not translated, each said why
NOT_TRANSLATED = {
    ("app/models/i18n.py", "Português"),  # each language named in itself
    ("app/models/i18n.py", "Français"),
    ("app/models/i18n.py", "Español"),
    ("app/models/i18n.py", "Deutsch"),
    ("app/models/languages.py", "Português"),
    ("app/models/languages.py", "Français"),
    ("app/models/languages.py", "Español"),
    ("app/models/languages.py", "Deutsch"),
    ("app/models/config.py", None),  # the comment on top of state.yaml, a file, not the interface
    ("app/models/professions.py", None),  # the game's item types, kept only to be read in the code
    ("app/services/auto.py", "no offer"),  # the labels of the debug captures, for developers
    ("app/services/automation.py", "abort key"),  # names of the causes of a stop, for the code
    ("app/services/automation.py", "focus not given"),
    ("app/services/automation.py", "focus lost"),
    ("app/services/market_reading.py", None),  # the game's own texts, as the game writes them
    ("app/services/kwin_focus.py", None),  # a script for the desktop
    ("app/services/uinput_input.py", "Dofus Profits"),  # the virtual devices' name
    ("app/services/desktop_entry.py", "Dofus Profits"),  # the program's name in the application menu
    ("app/services/desktop_entry.py", "[Desktop Entry]"),  # the entry file's group, as the desktops read it
    ("app/views/window.py", "Dofus Profits"),  # the program's name, the dialogs' title
    ("main.py", None),  # the banner, the program's name
}
# Calls whose texts are for developers: logs and errors the program never shows
FOR_DEVELOPERS = {"debug", "info", "exception", "error", "getLogger", "ValueError", "TypeError", "RuntimeError"}
MARKERS = {"_", "N_", "ngettext", "pgettext"}
# Words in a row: the shape of a sentence; a key, a path or a format alone has none
PROSE = re.compile(r"[^\W\d_]{3,}\s+[^\W\d_]{2,}|[À-ÖØ-öø-ÿ]")


def _program_files() -> list[Path]:
    return [
        *sorted((ROOT / "app").rglob("*.py")),
        ROOT / "main.py",
        ROOT / "window.py",
        ROOT / "scripts" / "backup_data.py",
        ROOT / "scripts" / "install_desktop_entry.py",
    ]


def _unmarked(path: Path) -> list[tuple[int, str]]:
    """The texts of ``path`` that read as words and are neither marked nor a docstring nor for developers."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    docstrings = {
        node.body[0].value
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str) or node in docstrings:
            continue
        if not PROSE.search(node.value) or node.value in MARKETS:
            continue  # not words, or a market as the files name it (shown as _(market))
        parent = parents.get(node)
        while parent is not None and not isinstance(parent, ast.Call):
            parent = parents.get(parent)
        called = ""
        if parent is not None:
            function = parent.func
            called = function.id if isinstance(function, ast.Name) else getattr(function, "attr", "")
        if called not in MARKERS | FOR_DEVELOPERS:
            found.append((node.lineno, node.value))
    return found


def test_every_text_the_player_reads_is_marked_for_translation() -> None:
    left = []
    for path in _program_files():
        where = path.relative_to(ROOT).as_posix()
        for line, text in _unmarked(path):
            if (where, None) not in NOT_TRANSLATED and (where, text) not in NOT_TRANSLATED:
                left.append(f"{where}:{line}: {text!r}")
    assert left == [], "mark these with _() (or N_() for a constant), then run scripts/translations.py"


def test_the_check_finds_an_unmarked_text(tmp_path: Path) -> None:
    code = tmp_path / "module.py"
    code.write_text(
        '"""A docstring."""\nprint(_("A marked text"))\nprint(f"Text without a mark {1}")\nlog.debug("for devs")\n',
        encoding="utf-8",
    )

    assert _unmarked(code) == [(3, "Text without a mark ")]


# ---------------------------------------------------------------- choosing the language
def test_english_shows_the_texts_as_written() -> None:
    i18n.set_language("en")

    assert i18n.language() == "en"
    assert i18n._("Quit") == "Quit"
    assert i18n.ngettext("{n} item", "{n} items", 1) == "{n} item"
    assert i18n.ngettext("{n} item", "{n} items", 2) == "{n} items"
    assert i18n.pgettext("yes", "y") == "y"


def test_another_language_shows_its_translations_and_english_where_it_has_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    translate_to(monkeypatch, tmp_path, "fr", {"Quit": "Partir"})

    i18n.set_language("fr")

    assert i18n.language() == "fr"
    assert i18n._("Quit") == "Partir"
    assert i18n._("Back") == "Back"  # not translated yet: as written
    i18n.set_language("pt")
    assert i18n._("Quit") == "Encerrar"  # the other languages keep their own files


@pytest.mark.parametrize(("language", "quit"), [("pt", "Encerrar"), ("fr", "Quitter")])
def test_the_programs_own_files_are_read(language: str, quit: str) -> None:
    i18n.set_language(language)

    assert i18n._("Quit") == quit
    assert i18n._translations.info()["language"] == language  # the file was found and read


def test_a_language_the_program_does_not_know_is_refused() -> None:
    with pytest.raises(ValueError):
        i18n.set_language("it")
    assert i18n.language() == "en"


def test_a_constant_marked_is_translated_where_it_is_shown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    translate_to(monkeypatch, tmp_path, "fr", {"resources": "ressources"})
    market = i18n.N_("resources")

    i18n.set_language("fr")

    assert market == "resources" and i18n._(market) == "ressources"
