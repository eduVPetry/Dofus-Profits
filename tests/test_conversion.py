"""The switch of the saved prices to the game's item ids at start: what the controller does
(``app/controllers/conversion.py``), and how the terminal asks and reports it (through ``main.py``).
The window's side is tested in test_window.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from flow_harness import NOW, SERVER, App

import main
from app.controllers.conversion import Conversion, NeedsInternet, conversion_needed, convert
from app.models import backup
from app.models.backup import BackupError
from app.models.config import Config, Thresholds
from app.models.dofus_types import GameItem, IdRecipeEntry, ItemId
from app.models.io_utils import CorruptDataFileError, save_by_id, save_data
from app.models.path_utils import (
    get_game_items_path,
    get_game_recipes_path,
    get_prices_dir,
    get_profession_path,
    get_resource_prices_path,
    get_resources_path,
    get_servers_dir,
    get_state_path,
)
from app.models.price_copy import CopyError, LeftOut
from app.services.game_api import ApiError

T1 = "2026-12-01T10:00:00"
ESPADA, FERRO, PO_RESOURCE, PO_CONSUMABLE = 10, 100, 104, 105

CATALOGUE: dict[ItemId, GameItem] = {
    ESPADA: {"name": "Espada", "market": "equipamentos", "level": 10},
    FERRO: {"name": "Ferro", "market": "recursos"},
    PO_RESOURCE: {"name": "Pó", "market": "recursos"},
    PO_CONSUMABLE: {"name": "Pó", "market": "consumíveis"},  # neither Pó is an ingredient: which one?
}
RECIPES: dict[ItemId, IdRecipeEntry] = {ESPADA: {"recipe": {FERRO: 3}}}


def _write_game() -> None:
    """The catalogue and recipes by id, as a download writes them."""
    save_by_id(CATALOGUE, get_game_items_path())
    save_by_id(RECIPES, get_game_recipes_path("ferreiro"))


def _write_old(server: str = SERVER) -> None:
    """A server's prices saved by name, as before the switch: one name no item has, one that two items have."""
    save_data({"Espada": {"sell_price": 900, "time_updated": T1}}, get_profession_path(server, "ferreiro"))
    save_data(
        {"Ferro": {"price": 10, "time_updated": T1}, "Fero": {"price": 1}, "Pó": {"price": 3}},
        get_resources_path(server),
    )


def _old_files() -> dict[Path, bytes]:
    """Every file saved by name, with its bytes."""
    return {p: p.read_bytes() for p in sorted(get_servers_dir().rglob("*")) if p.is_file()}


def _backups() -> list[Path]:
    """The backups made so far (each test has its own backup folder)."""
    root = backup.DEFAULT_BACKUP_ROOT
    return sorted(root.iterdir()) if root.is_dir() else []


def _config() -> Config:
    """A configuration whose recipes were never downloaded."""
    return Config(
        servers=[SERVER],
        professions=["ferreiro"],
        thresholds=Thresholds(item_update_hours=12, resource_update_hours=2, api_update_hours=24),
    )


def _no_download() -> None:
    """A download no test of a downloaded catalogue may need."""
    pytest.fail("nothing may be downloaded")


LEFT_OUT = [LeftOut("recursos.json", "Fero", 0), LeftOut("recursos.json", "Pó", 2)]


# ---------------------------------------------------------------- what has to be converted
def test_nothing_is_converted_without_prices_saved_by_name() -> None:
    _write_game()
    assert conversion_needed() is None


def test_every_server_saved_by_name_is_converted_and_the_internet_is_needed_without_the_catalogue() -> None:
    _write_old("draco")
    _write_old("orukam")

    assert conversion_needed() == Conversion(servers=["draco", "orukam"], download=True)
    _write_game()
    assert conversion_needed() == Conversion(servers=["draco", "orukam"], download=False)


def test_a_server_already_converted_is_not_converted_again() -> None:
    _write_game()
    _write_old()

    conversion = conversion_needed()
    assert conversion is not None
    convert(_config(), conversion, _no_download)

    assert conversion_needed() is None


# ---------------------------------------------------------------- converting
def test_converting_backs_up_first_then_copies_and_lists_what_was_left_out() -> None:
    _write_game()
    _write_old()
    old = _old_files()

    converted = convert(_config(), Conversion([SERVER], download=False), _no_download)

    assert _backups() == [converted.backup]
    assert json.loads((converted.backup / "data/servers/draco/recursos.json").read_text(encoding="utf-8"))["Pó"] == {
        "price": 3
    }  # the backup holds the prices as they were
    assert converted.left_out == {SERVER: LEFT_OUT}
    assert json.loads(get_resource_prices_path(SERVER).read_text(encoding="utf-8")) == {
        "100": {"price": 10, "time_updated": T1}
    }
    assert _old_files() == old  # never changed nor deleted


def test_the_catalogue_is_downloaded_first_when_it_never_was() -> None:
    _write_old()
    config = _config()

    converted = convert(config, Conversion([SERVER], download=True), _write_game)

    assert converted.left_out == {SERVER: LEFT_OUT}
    assert config.last_api_update is not None and get_state_path().exists()  # the download is recorded


def test_the_conversion_matches_the_portuguese_names_whatever_the_game_language() -> None:
    _write_old()
    _write_game()
    english = {item_id: {**item, "name": f"{item['name']} (en)"} for item_id, item in CATALOGUE.items()}
    save_by_id(english, get_game_items_path("en"))
    config = _config()
    config.game_language = "en"

    converted = convert(config, Conversion([SERVER], download=False), _no_download)

    assert converted.left_out == {SERVER: LEFT_OUT}  # the old files name the items in Portuguese


def test_only_the_portuguese_catalogue_is_needed_to_convert() -> None:
    _write_old()
    _write_game()  # Portuguese only, as an older version downloaded it

    assert conversion_needed() == Conversion(servers=[SERVER], download=False)


def test_without_the_internet_nothing_is_copied() -> None:
    _write_old()

    def offline() -> None:
        raise ApiError("falha ao baixar equipamentos (ConnectionError: sem rede)")

    with pytest.raises(NeedsInternet, match="sem rede"):
        convert(_config(), Conversion([SERVER], download=True), offline)

    assert not get_prices_dir().exists()
    assert len(_backups()) == 1  # made before the download, as always


def test_a_damaged_file_stops_the_conversion_before_anything_is_done() -> None:
    _write_game()
    _write_old("draco")
    _write_old("orukam")
    get_resources_path("orukam").write_text("{not json", encoding="utf-8")

    with pytest.raises(CorruptDataFileError):
        convert(_config(), Conversion(["draco", "orukam"], download=True), _no_download)

    assert _backups() == [] and not get_prices_dir().exists()  # not even draco: its list would be lost


def test_a_backup_that_cannot_be_made_stops_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    _write_old()
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_ROOT", Path.cwd() / "backups")  # inside the data: refused

    with pytest.raises(BackupError):
        convert(_config(), Conversion([SERVER], download=True), _no_download)

    assert not get_prices_dir().exists() and not get_game_items_path().exists()


# ---------------------------------------------------------------- the terminal
@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with recent recipes and its prices still saved by name."""
    app = App(monkeypatch)
    app.config.last_api_update = NOW
    app.write_config()
    _write_game()
    _write_old()
    monkeypatch.setattr(main, "download_from_api", _no_download)
    return app


def test_the_terminal_explains_asks_and_converts(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.input.push(["s", "1", "10"])  # convert, server draco, then "Encerrar"

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 0  # reached the menu
    (folder,) = _backups()
    out = capsys.readouterr().out
    assert "Os preços destes servidores ainda estão guardados pelo nome: Draco." in out
    assert f"fazer um backup dos seus dados em {backup.DEFAULT_BACKUP_ROOT};" in out
    assert "baixar o catálogo" not in out  # already downloaded
    assert (
        "Convertendo os preços…\n"
        f"Backup feito em {folder}.\n"
        "Preços de Draco convertidos, menos 2 que não puderam ser copiados:\n"
        "  recursos.json: [Fero] não está no catálogo do jogo\n"
        "  recursos.json: [Pó] é o nome de 2 itens\n"
        "Leia ou digite esses preços de novo. Eles continuam nos arquivos antigos, em data/servers/.\n"
    ) in out
    assert get_resource_prices_path(SERVER).exists()


def test_the_terminal_says_when_everything_was_converted(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    save_data({"Ferro": {"price": 10}}, get_resources_path(SERVER))
    app.input.push(["s", "1", "10"])

    with pytest.raises(SystemExit):
        main.run()

    out = capsys.readouterr().out
    assert "Preços de Draco convertidos.\n" in out and "Leia ou digite" not in out


def test_answering_no_changes_nothing_and_closes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    old = _old_files()
    app.input.push(["n"])

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 0
    assert "Nada foi alterado" in capsys.readouterr().out
    assert _backups() == [] and not get_prices_dir().exists() and _old_files() == old


def test_the_terminal_says_when_the_internet_is_needed(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    get_game_items_path().unlink()  # never downloaded

    def offline() -> None:
        raise ApiError("falha ao baixar equipamentos (ConnectionError: sem rede)")

    monkeypatch.setattr(main, "download_from_api", offline)
    app.input.push(["s"])

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert "baixar o catálogo de itens do jogo pela API (é preciso estar conectado à internet);" in captured.out
    assert "É preciso estar conectado à internet uma vez para converter os preços" in captured.err
    assert "sem rede" in captured.err
    assert not get_prices_dir().exists()


def test_the_terminal_says_when_the_backup_fails(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_ROOT", Path.cwd() / "backups")  # inside the data: refused
    app.input.push(["s"])

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "Não foi possível fazer o backup" in err and "Nada foi alterado" in err
    assert not get_prices_dir().exists()


def test_the_terminal_says_when_the_copy_fails(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(server: str, catalogue: object) -> list[LeftOut]:
        raise CopyError(f"os preços de {server} já foram copiados")

    monkeypatch.setattr("app.controllers.conversion.copy_server", refused)
    app.input.push(["s"])

    with pytest.raises(SystemExit) as excinfo:
        main.run()

    assert excinfo.value.code == 1
    assert "Não foi possível converter os preços: os preços de draco já foram copiados." in capsys.readouterr().err


def test_a_damaged_file_saved_by_name_is_reported_and_left_as_it_is(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    damaged = get_resources_path(SERVER)
    damaged.write_text("{not json", encoding="utf-8")
    app.input.push(["s"])

    with pytest.raises(SystemExit) as excinfo:
        main.main()

    assert excinfo.value.code == 1
    assert str(damaged.resolve()) in capsys.readouterr().err
    assert damaged.read_text(encoding="utf-8") == "{not json" and not get_prices_dir().exists()
    assert _backups() == []
