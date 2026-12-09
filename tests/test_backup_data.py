"""The backup script: every file copied and verified, never over an existing folder."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backup_data.py"


def _load_module() -> ModuleType:
    """The backup script, loaded from its file (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("backup_data", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup_data = _load_module()


def _make_repo(root: Path) -> Path:
    """A repository with a little data and config, to back up."""
    repo = root / "repo"
    (repo / "data" / "servers" / "draco").mkdir(parents=True)
    (repo / "data" / "servers" / "draco" / "recursos.json").write_text('{"Ferro": {"price": 10}}', encoding="utf-8")
    (repo / "data" / "recipes").mkdir(parents=True)
    (repo / "data" / "recipes" / "caçador.json").write_text("{}", encoding="utf-8")
    (repo / "data" / "game").mkdir(parents=True)
    (repo / "data" / "game" / "items.json").write_text("{}", encoding="utf-8")
    (repo / "config").mkdir()
    (repo / "config" / "config.yaml").write_text("servers: []\n", encoding="utf-8")
    return repo


def test_backup_copies_and_verifies_all_files(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    dest = tmp_path / "backups" / "b1"

    manifest = backup_data.backup(repo, dest)

    assert set(manifest) == {
        "data/servers/draco/recursos.json",
        "data/recipes/caçador.json",
        "data/game/items.json",
        "config/config.yaml",
    }
    assert (dest / "data/servers/draco/recursos.json").read_text(encoding="utf-8") == '{"Ferro": {"price": 10}}'
    assert json.loads((dest / "MANIFEST.json").read_text(encoding="utf-8")) == manifest


def test_backup_also_copies_data_left_in_the_old_folders(tmp_path: Path) -> None:
    # The data folders used to be under app/: a backup made before moving them has them too
    repo = _make_repo(tmp_path)
    (repo / "app" / "servers" / "draco").mkdir(parents=True)
    (repo / "app" / "servers" / "draco" / "ferreiro.json").write_text('{"Espada": {}}', encoding="utf-8")
    (repo / "app" / "game_data").mkdir(parents=True)
    (repo / "app" / "game_data" / "resources.csv").write_text("name\nFerro\n", encoding="utf-8")

    manifest = backup_data.backup(repo, tmp_path / "backups" / "b2")

    assert {"app/servers/draco/ferreiro.json", "app/game_data/resources.csv", "data/recipes/caçador.json"} <= set(
        manifest
    )


def test_backup_never_overwrites_existing_destination(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    dest = tmp_path / "existing"
    dest.mkdir()
    (dest / "keep.txt").write_text("old", encoding="utf-8")

    with pytest.raises(backup_data.BackupError):
        backup_data.backup(repo, dest)
    assert (dest / "keep.txt").read_text(encoding="utf-8") == "old"


def test_backup_refuses_destination_inside_repository(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    with pytest.raises(backup_data.BackupError):
        backup_data.backup(repo, repo / "backup")


def test_backup_refuses_when_there_is_no_data(tmp_path: Path) -> None:
    empty_repo = tmp_path / "empty"
    empty_repo.mkdir()
    with pytest.raises(backup_data.BackupError):
        backup_data.backup(empty_repo, tmp_path / "dest")
    assert not (tmp_path / "dest").exists()
