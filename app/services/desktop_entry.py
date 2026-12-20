"""Dofus Profits in the Linux application menu and launcher: a desktop entry for the player alone.

``scripts/install_desktop_entry.py`` writes ``dofus-profits.desktop`` to the player's applications
folder (``$XDG_DATA_HOME/applications``, by default ``~/.local/share/applications``), where every
Linux desktop (KDE Plasma, GNOME and the others) finds it and lists the program: in the menu, the
launcher's search, and as a favourite pinned to the taskbar. The entry starts ``window.py`` with
the Python that ran the script, the project's environment (``.venv``) when it was active, from the
repository's folder, with the program's icon (``app/icons/icon.png``). Nothing is copied: the entry
points into the repository, so moving the repository, or making the environment again elsewhere,
needs the script run again.

The package has no script: View > Show in the application menu writes the entry, which starts the
package's own program, or removes it. It points into the package's folder in the same way.

The window names itself after the entry (``APP_ID``, Qt's desktop file name): on Wayland that is how
the taskbar knows the window is this program, to show its name and icon and to group it with a
pinned favourite.

The entry's description is written in every interface language at once (``Comment[pt]=...``), so the
menu shows it in the desktop's language, whatever the program's.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ..models.i18n import N_, SOURCE_LANGUAGE, in_language
from ..models.languages import LANGUAGES
from ..models.path_utils import PROGRAM_ICON, REPOSITORY_ROOT

APP_ID = "dofus-profits"  # the entry's file name, without .desktop, and the window's desktop file name
NAME = "Dofus Profits"  # the program's name, the same in every language
COMMENT = N_("Work out what manufacturing earns in Dofus")
WINDOW_SCRIPT = REPOSITORY_ROOT / "window.py"

# Characters that make an argument of Exec need double quotes (the Desktop Entry Specification)
_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")
_ESCAPED_IN_QUOTES = set('"`$\\')


def applications_dir() -> Path:
    """The player's own applications folder, which every Linux desktop reads its menu from."""
    data_home = os.environ.get("XDG_DATA_HOME") or ""
    base = Path(data_home) if os.path.isabs(data_home) else Path.home() / ".local" / "share"
    return base / "applications"


def entry_path() -> Path:
    """Where the entry is written: ``dofus-profits.desktop`` in the player's applications folder."""
    return applications_dir() / f"{APP_ID}.desktop"


def _string(value: str) -> str:
    """``value`` as a desktop entry's string: a backslash and the control characters escaped."""
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")


def _exec_argument(argument: str) -> str:
    """One argument of the Exec key, quoted when it needs to be, before the string's own escaping."""
    argument = argument.replace("%", "%%")  # a lone % starts a field code (%f, %u...)
    if not _RESERVED & set(argument):
        return argument
    return '"' + "".join("\\" + char if char in _ESCAPED_IN_QUOTES else char for char in argument) + '"'


def packaged_program() -> Path | None:
    """The Linux package's own program; None when run from the source code, or on another system."""
    if sys.platform.startswith("linux") and getattr(sys, "frozen", False):  # set by PyInstaller
        return Path(sys.executable)
    else:
        return None


def entry_text(program: Path) -> str:
    """The desktop entry starting the window with ``program``, the package's own or a Python, the
    description in every language."""
    packaged = program == packaged_program()
    arguments = (program,) if packaged else (program, WINDOW_SCRIPT)
    folder = program.parent if packaged else REPOSITORY_ROOT
    command = " ".join(_exec_argument(str(argument)) for argument in arguments)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.5",
        f"Name={NAME}",
        f"Comment={_string(COMMENT)}",
    ]
    for language in LANGUAGES:
        if language != SOURCE_LANGUAGE:
            lines.append(f"Comment[{language}]={_string(in_language(language, COMMENT))}")
    lines += [
        f"Exec={_string(command)}",
        f"Path={_string(str(folder))}",
        f"Icon={_string(str(PROGRAM_ICON))}",
        "Terminal=false",
        "Categories=Game;",  # one main category, or some menus list it twice
        "Keywords=Dofus;manufacture;craft;profit;market;kamas;",
        "StartupNotify=true",
        f"StartupWMClass={APP_ID}",
    ]
    return "\n".join(lines) + "\n"


def installed(program: Path) -> bool:
    """Whether the menu has the entry starting the window with ``program``: not one left by another
    copy of the program, or by this one before its folder was moved."""
    try:
        return entry_path().read_text(encoding="utf-8") == entry_text(program)
    except OSError, UnicodeDecodeError:
        return False


def install(program: Path) -> Path:
    """Write the entry starting the window with ``program``, over an earlier one. Returns its path.
    Raises ``OSError`` when the folder cannot be made or the file written."""
    path = entry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(entry_text(program), encoding="utf-8")
    return path


def uninstall() -> bool:
    """Remove the entry. Returns whether there was one. Raises ``OSError`` when it cannot be removed."""
    path = entry_path()
    if not path.exists():
        return False
    path.unlink()
    return True
