"""Back up Dofus Profits runtime data to a timestamped directory outside the repository.

Usage (from anywhere):
    python scripts/backup_data.py [--dest DIR]

By default backups go to ``~/DofusProfits-backups/<YYYYmmdd-HHMMSS>/``.
An existing backup directory is never overwritten, a destination inside the
repository is refused, and every copied file is verified by SHA-256.
The data root is the repository, or ``DOFUS_PROFITS_DATA`` when it is set.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))  # started from anywhere, the program's own code is found

from app.models.backup import DEFAULT_BACKUP_ROOT, BackupError, backup, backup_now  # noqa: E402
from app.models.config import saved_interface_language  # noqa: E402
from app.models.i18n import _, ngettext, set_language  # noqa: E402
from app.models.path_utils import data_root  # noqa: E402


def _help() -> str:
    """How to run the script, in the player's language."""
    # TRANSLATORS: the word that stands for the folder typed after --dest, in capitals
    folder = _("FOLDER")
    return "\n".join(
        [
            _("Usage: python scripts/backup_data.py [--dest {folder}]").format(folder=folder),
            "",
            _(
                "Back up Dofus Profits' data (prices, recipes, catalogue and settings) to a new folder, "
                "by default in {folder}. Every copy is checked; an existing backup is never overwritten."
            ).format(folder=DEFAULT_BACKUP_ROOT),
            "",
            f"  --dest {folder}".ljust(18) + _("destination folder (must not exist yet)"),
            "  -h, --help".ljust(18) + _("show this help and quit"),
        ]
    )


def _destination(args: list[str]) -> Path | None | str:
    """The folder asked for with ``--dest`` (None: the default one), or "help" for ``--help``.
    Raises ``ValueError`` with what is wrong, in the player's language. The script takes one option,
    so its texts, help included, are its own: Python's parser of arguments speaks only English."""
    if args in (["-h"], ["--help"]):
        return "help"
    if not args:
        return None
    if args[0] == "--dest" and len(args) == 2:
        return Path(args[1])
    if args[0].startswith("--dest=") and len(args) == 1 and args[0] != "--dest=":
        return Path(args[0].removeprefix("--dest="))
    if args == ["--dest"]:
        raise ValueError(_("--dest needs a folder"))
    raise ValueError(_("unexpected arguments: {arguments}").format(arguments=" ".join(args)))


def main(argv: list[str] | None = None) -> int:
    """Copy the data and config files to a new folder and check every copy. Returns the exit code.
    It speaks the program's language, as the player chose it."""
    set_language(saved_interface_language())
    try:
        chosen = _destination(sys.argv[1:] if argv is None else argv)
    except ValueError as problem:
        print(f"{problem}\n\n{_help()}", file=sys.stderr)
        return 2
    if chosen == "help":
        print(_help())
        return 0

    try:
        if chosen is None:
            dest, manifest = backup_now(DEFAULT_BACKUP_ROOT)
        else:
            assert isinstance(chosen, Path)
            dest, manifest = chosen, backup(data_root(), chosen)
    except BackupError as exc:
        print(_("Backup not made: {error}").format(error=exc), file=sys.stderr)
        return 1
    print(
        ngettext(
            "Backup made: {n} file checked in {folder}", "Backup made: {n} files checked in {folder}", len(manifest)
        ).format(n=len(manifest), folder=dest)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
