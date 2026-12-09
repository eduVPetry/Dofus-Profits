"""The backup (``app/models/backup.py``) and its script: every file copied and verified, never over
an existing folder."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
from flow_harness import NOW, FakeClock

from app.models import backup as backup_data
from app.models import clock

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backup_data.py"


def _load_module() -> ModuleType:
    """The backup script, loaded from its file (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("backup_data", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup_script = _load_module()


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


def test_backup_now_names_the_folder_after_the_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _make_repo(tmp_path)
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(repo))
    monkeypatch.setattr(clock, "now", FakeClock(NOW))

    dest, manifest = backup_data.backup_now(tmp_path / "backups")

    assert dest == tmp_path / "backups" / NOW.strftime("%Y%m%d-%H%M%S")
    assert "data/servers/draco/recursos.json" in manifest and (dest / "MANIFEST.json").is_file()


def test_the_script_backs_up_to_the_folder_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(_make_repo(tmp_path)))

    assert backup_script.main(["--dest", str(tmp_path / "chosen")]) == 0

    assert (tmp_path / "chosen" / "data/servers/draco/recursos.json").is_file()
    assert "Backup made: 4 files checked" in capsys.readouterr().out  # in English, with no language chosen


def test_the_script_backs_up_under_the_default_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(_make_repo(tmp_path)))
    monkeypatch.setattr(backup_script, "DEFAULT_BACKUP_ROOT", tmp_path / "home-backups")

    assert backup_script.main([]) == 0

    assert len(list((tmp_path / "home-backups").iterdir())) == 1


def test_the_script_reports_a_refused_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_repo(tmp_path)
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(repo))

    assert backup_script.main(["--dest", str(repo / "inside")]) == 1

    assert "Backup not made: The backup's destination cannot be inside the repository" in capsys.readouterr().err


def test_the_script_speaks_the_language_the_player_chose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_repo(tmp_path)
    (repo / "config").mkdir(exist_ok=True)
    (repo / "config" / "state.yaml").write_text("interface_language: pt\n", encoding="utf-8")
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(repo))

    assert backup_script.main(["--dest", str(tmp_path / "chosen")]) == 0

    assert "Backup concluído: 5 arquivos conferidos" in capsys.readouterr().out


def test_a_copy_that_does_not_match_its_original_fails_the_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path)
    dest = tmp_path / "backups" / "b3"
    real_sha256 = backup_data._sha256

    def damaged_copy(path: Path) -> str:
        return "0" * 64 if dest in path.parents else real_sha256(path)

    monkeypatch.setattr(backup_data, "_sha256", damaged_copy)

    with pytest.raises(backup_data.BackupError, match="Falha na verificação do arquivo copiado"):
        backup_data.backup(repo, dest)


def test_the_script_explains_itself_and_refuses_what_it_does_not_take(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DOFUS_PROFITS_DATA", str(_make_repo(tmp_path)))

    assert backup_script.main(["--help"]) == 0
    assert "Usage: python scripts/backup_data.py [--dest FOLDER]" in capsys.readouterr().out
    assert backup_script.main(["--dest"]) == 2
    assert "--dest needs a folder" in capsys.readouterr().err
    assert backup_script.main(["--everything"]) == 2
    assert "unexpected arguments: --everything" in capsys.readouterr().err
    assert backup_script.main([f"--dest={tmp_path / 'chosen'}"]) == 0
    assert (tmp_path / "chosen").is_dir()
