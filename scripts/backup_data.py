"""Back up Dofus Profits runtime data to a timestamped directory outside the repository.

Usage (from anywhere):
    python scripts/backup_data.py [--dest DIR]

By default backups go to ``~/DofusProfits-backups/<YYYYmmdd-HHMMSS>/``.
An existing backup directory is never overwritten, a destination inside the
repository is refused, and every copied file is verified by SHA-256.
The data root is the repository, or ``DOFUS_PROFITS_DATA`` when it is set.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))  # started from anywhere, the program's own code is found

from app.models.backup import DEFAULT_BACKUP_ROOT, BackupError, backup, backup_now  # noqa: E402
from app.models.path_utils import data_root  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """Copy the data and config files to a new folder and check every copy. Returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", type=Path, default=None, help="diretório de destino (não pode existir)")
    args = parser.parse_args(argv)

    try:
        if args.dest is None:
            dest, manifest = backup_now(DEFAULT_BACKUP_ROOT)
        else:
            dest, manifest = args.dest, backup(data_root(), args.dest)
    except BackupError as exc:
        print(f"Backup não realizado: {exc}", file=sys.stderr)
        return 1
    print(f"Backup concluído: {len(manifest)} arquivo(s) verificados em {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
