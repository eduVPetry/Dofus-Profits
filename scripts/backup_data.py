"""Back up Dofus Profits runtime data to a timestamped directory outside the repository.

Usage (from anywhere):
    python scripts/backup_data.py [--dest DIR]

By default backups go to ``~/DofusProfits-backups/<YYYYmmdd-HHMMSS>/``.
An existing backup directory is never overwritten, a destination inside the
repository is refused, and every copied file is verified by SHA-256.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def data_root() -> Path:
    """Same rule as app/models/path_utils.py (kept here so the script runs on its own): DOFUS_PROFITS_DATA or the repo."""
    override = os.environ.get("DOFUS_PROFITS_DATA")
    return Path(override).expanduser().resolve() if override else REPO_ROOT


# Paths relative to the data root that hold user data.
DATA_PATHS: tuple[str, ...] = (
    "data/servers",
    "data/recipes",
    "data/game_data",
    "data/game",
    # Where the data folders were before they moved to data/: backed up too while they exist, so a backup
    # made before moving them (or on a machine not yet moved) has everything
    "app/servers",
    "app/recipes",
    "app/game_data",
    "config/config.yaml",
    "config/local.yaml",
    "config/state.yaml",
)

DEFAULT_BACKUP_ROOT = Path.home() / "DofusProfits-backups"


class BackupError(Exception):
    """The backup could not be made or did not match the originals."""

    pass


def _sha256(path: Path) -> str:
    """The file's SHA-256, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _iter_files(path: Path) -> list[Path]:
    """Every file under ``path`` (or ``path`` itself), sorted; nothing when it does not exist."""
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(p for p in path.rglob("*") if p.is_file())
    return []


def backup(repo_root: Path, dest: Path, data_paths: tuple[str, ...] = DATA_PATHS) -> dict[str, str]:
    """Copy ``data_paths`` from ``repo_root`` into the new directory ``dest``.

    Returns the manifest ``{relative_path: sha256}``. Raises ``BackupError`` on
    any refusal or verification failure.
    """
    repo_root = repo_root.resolve()
    dest = dest.resolve()

    if dest == repo_root or repo_root in dest.parents:
        raise BackupError(f"O destino do backup não pode ficar dentro do repositório: {dest}")
    if dest.exists():
        raise BackupError(f"O destino do backup já existe e não será sobrescrito: {dest}")

    sources = [f for rel in data_paths for f in _iter_files(repo_root / rel)]
    if not sources:
        raise BackupError("Nenhum dado encontrado para backup.")

    dest.mkdir(parents=True)
    manifest: dict[str, str] = {}
    for src in sources:
        rel = src.relative_to(repo_root)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        src_hash, dst_hash = _sha256(src), _sha256(target)
        if src_hash != dst_hash:
            raise BackupError(f"Falha na verificação do arquivo copiado: {rel}")
        manifest[rel.as_posix()] = src_hash

    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    """Copy the data and config files to a new folder and check every copy. Returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", type=Path, default=None, help="diretório de destino (não pode existir)")
    args = parser.parse_args(argv)

    dest = args.dest or DEFAULT_BACKUP_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        manifest = backup(data_root(), dest)
    except BackupError as exc:
        print(f"Backup não realizado: {exc}", file=sys.stderr)
        return 1
    print(f"Backup concluído: {len(manifest)} arquivo(s) verificados em {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
