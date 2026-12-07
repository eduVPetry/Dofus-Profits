from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backup_data.py"


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("backup_data", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup_data = _load_module()


def _make_repo(root: Path) -> Path:
    repo = root / "repo"
    (repo / "app" / "servers" / "draco").mkdir(parents=True)
    (repo / "app" / "servers" / "draco" / "recursos.json").write_text('{"Ferro": {"price": 10}}', encoding="utf-8")
    (repo / "app" / "recipes").mkdir(parents=True)
    (repo / "app" / "recipes" / "caçador.json").write_text("{}", encoding="utf-8")
    (repo / "config").mkdir()
    (repo / "config" / "config.yaml").write_text("servers: []\n", encoding="utf-8")
    return repo


def test_backup_copies_and_verifies_all_files(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    dest = tmp_path / "backups" / "b1"

    manifest = backup_data.backup(repo, dest)

    assert set(manifest) == {
        "app/servers/draco/recursos.json",
        "app/recipes/caçador.json",
        "config/config.yaml",
    }
    assert (dest / "app/servers/draco/recursos.json").read_text(encoding="utf-8") == '{"Ferro": {"price": 10}}'
    assert json.loads((dest / "MANIFEST.json").read_text(encoding="utf-8")) == manifest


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
