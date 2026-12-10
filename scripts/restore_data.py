"""Put Dofus Profits' data back from a backup made by ``scripts/backup_data.py``.

Usage (from anywhere, with the window closed and the project's environment active):
    python scripts/restore_data.py FOLDER [FILE ...]

Every file of the backup is checked (SHA-256) before anything is changed, and the current data is
first copied to ``~/DofusProfits-backups/<YYYYmmdd-HHMMSS>-before-restore/``. With one or more
FILEs (files or folders of the data, such as ``config/state.yaml``), only those are restored.
Files that the backup does not have are left as they are.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))  # started from anywhere, the program's own code is found

from app.models.backup import DEFAULT_BACKUP_ROOT, BackupError, restore  # noqa: E402
from app.models.config import saved_interface_language  # noqa: E402
from app.models.i18n import _, ngettext, set_language  # noqa: E402
from app.views.window_lock import lock_single_window, window_lock_path  # noqa: E402


def _help() -> str:
    """How to run the script, in the player's language."""
    folder = _("FOLDER")
    # TRANSLATORS: the word that stands for a file's name typed in a command, in capitals
    file = _("FILE")
    return "\n".join(
        [
            _("Usage: python scripts/restore_data.py {folder} [{file} ...]").format(folder=folder, file=file),
            "",
            _(
                "Put Dofus Profits' data back from a backup, with the window closed. Every file of the backup is "
                "checked first, and the current data is copied to a new folder in {folder}."
            ).format(folder=DEFAULT_BACKUP_ROOT),
            "",
            f"  {folder}".ljust(18) + _("the backup's folder"),
            f"  {file}".ljust(18) + _("restore only this file or folder of the data, such as config/state.yaml"),
            "  -h, --help".ljust(18) + _("show this help and quit"),
        ]
    )


def main(argv: list[str] | None = None) -> int:
    """Restore the backup given. Returns the exit code. It speaks the program's language, as the
    player chose it."""
    set_language(saved_interface_language())
    args = sys.argv[1:] if argv is None else argv
    if args in (["-h"], ["--help"]):
        print(_help())
        return 0
    if not args or any(arg.startswith("-") for arg in args):
        problem = (
            _("unexpected arguments: {arguments}").format(arguments=" ".join(args))
            if args
            else _("The backup's folder is missing.")
        )
        print(f"{problem}\n\n{_help()}", file=sys.stderr)
        return 2

    lock = lock_single_window(window_lock_path())  # an open window would save its own data over the restored
    if lock is None:
        print(_("Dofus Profits is open: close its window first."), file=sys.stderr)
        return 1
    source = Path(args[0]).expanduser()
    try:
        restored, previous = restore(source, DEFAULT_BACKUP_ROOT, args[1:])
    except BackupError as exc:
        print(_("Data not restored: {error}").format(error=exc), file=sys.stderr)
        return 1
    finally:
        lock.unlock()
    print(
        ngettext(
            "Data restored: {n} file checked, from {folder}",
            "Data restored: {n} files checked, from {folder}",
            len(restored),
        ).format(n=len(restored), folder=source)
    )
    if previous is not None:
        print(_("The data as it was before is in {folder}").format(folder=previous))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
