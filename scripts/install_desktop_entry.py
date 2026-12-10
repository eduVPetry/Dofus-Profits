"""Add Dofus Profits' window to the Linux application menu and launcher, or take it out.

Usage (from anywhere, with the project's environment active):
    python scripts/install_desktop_entry.py [--remove]

Writes ``~/.local/share/applications/dofus-profits.desktop`` (``app/services/desktop_entry.py``),
which starts ``window.py`` with the Python running this script. Run it again after moving the
repository or making the environment again; ``--remove`` deletes the entry.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))  # started from anywhere, the program's own code is found

from app.models.config import saved_interface_language  # noqa: E402
from app.models.i18n import _, set_language  # noqa: E402
from app.services.desktop_entry import install, uninstall  # noqa: E402


def _help() -> str:
    """How to run the script, in the player's language."""
    return "\n".join(
        [
            _("Usage: python scripts/install_desktop_entry.py [--remove]"),
            "",
            _(
                "Add Dofus Profits' window to the application menu and launcher, started with the Python "
                "running this script: run it with the program's environment active."
            ),
            "",
            "  --remove".ljust(18) + _("take it out of the application menu"),
            "  -h, --help".ljust(18) + _("show this help and quit"),
        ]
    )


def main(argv: list[str] | None = None) -> int:
    """Write the menu's entry, or remove it with ``--remove``. Returns the exit code.
    It speaks the program's language, as the player chose it."""
    set_language(saved_interface_language())
    args = sys.argv[1:] if argv is None else argv
    if args in (["-h"], ["--help"]):
        print(_help())
        return 0
    if args not in ([], ["--remove"]):
        problem = _("unexpected arguments: {arguments}").format(arguments=" ".join(args))
        print(f"{problem}\n\n{_help()}", file=sys.stderr)
        return 2
    platform = sys.platform  # read at run time: mypy would take the rest as unreachable on Windows
    if not platform.startswith("linux"):
        print(_("The application menu's entry is for Linux only."), file=sys.stderr)
        return 1

    try:
        if args == ["--remove"]:
            removed = uninstall()
            print(_("Removed from the application menu.") if removed else _("It was not in the application menu."))
            return 0
        if importlib.util.find_spec("PySide6") is None:
            print(
                _(
                    "This Python cannot open the window (PySide6 is missing): {python}. Activate the program's environment and run it again."
                ).format(python=sys.executable),
                file=sys.stderr,
            )
            return 1
        # sys.executable as started, not resolved: a virtual environment's python is a link to the system's
        path = install(Path(sys.executable).absolute())
    except OSError as problem:
        print(_("The application menu's entry was not changed: {error}").format(error=problem), file=sys.stderr)
        return 1
    print(_("Added to the application menu: {entry}").format(entry=path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
