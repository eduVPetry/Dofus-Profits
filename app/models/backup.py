"""Backups of the player's data: every data and configuration file copied to a new folder outside
the program's, each copy checked against the original.

Run by ``scripts/backup_data.py``, and by the program itself before it copies the prices to a new
form. A backup never writes over an existing folder, and a backup folder inside the data root is
refused (the program could back up into its own data).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from . import clock
from .i18n import _
from .path_utils import data_root

# Paths relative to the data root that hold the player's data
DATA_PATHS: tuple[str, ...] = (
    "data/servers",
    "data/prices",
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
        raise BackupError(_("The backup's destination cannot be inside the repository: {path}").format(path=dest))
    if dest.exists():
        raise BackupError(
            _("The backup's destination already exists and will not be overwritten: {path}").format(path=dest)
        )

    sources = [f for rel in data_paths for f in _iter_files(repo_root / rel)]
    if not sources:
        raise BackupError(_("No data found to back up."))

    dest.mkdir(parents=True)
    manifest: dict[str, str] = {}
    for src in sources:
        rel = src.relative_to(repo_root)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        src_hash, dst_hash = _sha256(src), _sha256(target)
        if src_hash != dst_hash:
            raise BackupError(_("The check of the copied file failed: {path}").format(path=rel))
        manifest[rel.as_posix()] = src_hash

    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def backup_now(backup_root: Path | None = None) -> tuple[Path, dict[str, str]]:
    """Back up the data root into a new folder named after the current time, under ``backup_root``
    (``DEFAULT_BACKUP_ROOT`` when not given, read at each call). Returns the folder and the manifest."""
    root = DEFAULT_BACKUP_ROOT if backup_root is None else backup_root
    dest = root / clock.now().strftime("%Y%m%d-%H%M%S")
    return dest, backup(data_root(), dest)
