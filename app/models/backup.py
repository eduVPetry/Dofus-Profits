"""Backups of the player's data: every data and configuration file copied to a new folder outside
the program's, each copy checked against the original; and putting them back.

Run by ``scripts/backup_data.py`` and ``scripts/restore_data.py``. A backup never writes over an existing folder, and a backup folder inside the data root is
refused (the program could back up into its own data).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Sequence
from pathlib import Path

from . import clock
from .i18n import _
from .io_utils import DataFileWriteError, atomic_write
from .path_utils import data_root

# Paths relative to the data root that hold the player's data
DATA_PATHS: tuple[str, ...] = (
    "data/prices",
    "data/game",
    "config/config.yaml",
    "config/local.yaml",
    "config/state.yaml",
)

MANIFEST = "MANIFEST.json"  # in a backup's folder: every file's path and SHA-256
DEFAULT_BACKUP_ROOT = Path.home() / "DofusProfits-backups"


class BackupError(Exception):
    """A backup could not be made or restored, or a copy did not match its original."""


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

    (dest / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def backup_now(backup_root: Path) -> tuple[Path, dict[str, str]]:
    """Back up the data root into a new folder named after the current time, under ``backup_root``.
    Returns the folder and the manifest."""
    dest = backup_root / clock.now().strftime("%Y%m%d-%H%M%S")
    return dest, backup(data_root(), dest)


# ---------------------------------------------------------------- restoring
def _is_data_file(rel: str) -> bool:
    """Whether a manifest's path is one a backup may hold: never outside the data root's data and
    settings, whatever the manifest says."""
    if "\\" in rel or ":" in rel or any(part in ("", ".", "..") for part in rel.split("/")):
        return False
    return any(rel == path or rel.startswith(f"{path}/") for path in DATA_PATHS)


def _read_backup(source: Path) -> dict[str, bytes]:
    """Every file of the backup in ``source``, by its path, each matching the manifest."""
    try:
        manifest = json.loads((source / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BackupError(
            _("The folder is not a backup, or its list of files is damaged: {path}").format(path=source)
        ) from exc
    if not isinstance(manifest, dict) or not manifest:
        raise BackupError(_("The folder is not a backup, or its list of files is damaged: {path}").format(path=source))

    files: dict[str, bytes] = {}
    for rel, expected in manifest.items():
        if not _is_data_file(rel):
            raise BackupError(
                _("The backup has a file this version of the program does not use: {path}").format(path=rel)
            )
        try:
            content = (source / rel).read_bytes()
        except OSError as exc:
            raise BackupError(_("A file of the backup cannot be read: {path}").format(path=rel)) from exc
        if hashlib.sha256(content).hexdigest() != expected:
            raise BackupError(_("A file of the backup is damaged: {path}").format(path=rel))
        files[rel] = content
    return files


def _chosen(files: dict[str, bytes], only: Sequence[str], root: Path) -> dict[str, bytes]:
    """The ``files`` that ``only`` names: files or folders, given from the data root or in full."""
    chosen: dict[str, bytes] = {}
    for name in only:
        path = Path(name)
        if path.is_absolute() and path.is_relative_to(root):
            path = path.relative_to(root)
        rel = path.as_posix()
        found = {file: content for file, content in files.items() if file == rel or file.startswith(f"{rel}/")}
        if not found:
            raise BackupError(_("The backup does not have this file: {path}").format(path=name))
        chosen |= found
    return chosen


def restore(source: Path, backup_root: Path, only: Sequence[str] = ()) -> tuple[list[str], Path | None]:
    """Put the files of the backup in ``source`` back into the data root, or just those ``only`` names.

    Nothing is changed unless the whole backup is good and the current data was first backed up under
    ``backup_root``. Files the backup does not have are left alone. Returns the files restored and
    the folder of the current data's backup (None when there was no data). Raises ``BackupError``.
    """
    root = data_root()
    files = _read_backup(source)
    if only:
        files = _chosen(files, only, root)

    previous: Path | None = None
    if any(_iter_files(root / rel) for rel in DATA_PATHS):
        previous = backup_root / clock.now().strftime("%Y%m%d-%H%M%S-before-restore")
        try:
            backup(root, previous)
        except OSError as exc:
            raise BackupError(_("The current data could not be backed up first ({error})").format(error=exc)) from exc

    try:
        for rel, content in files.items():
            target = root / rel
            atomic_write(target, content)
            if target.read_bytes() != content:
                raise BackupError(_("The check of the copied file failed: {path}").format(path=rel))
    except (BackupError, DataFileWriteError, OSError) as exc:  # the files before it are already restored
        if previous is None:
            raise BackupError(_("only part of the files were restored ({error})").format(error=exc)) from exc
        raise BackupError(
            _("only part of the files were restored ({error}). The data as it was before is in {folder}").format(
                error=exc, folder=previous
            )
        ) from exc
    return list(files), previous
