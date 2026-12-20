"""The items' pictures: downloaded the first time one is shown, kept on disk, and shown in the
tooltip of the item's name."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import requests
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_icons_dir
from app.services import item_icons
from app.services.item_icons import PNG_SIGNATURE, IconError, cached_icon, download_icon, icon_path, icon_url
from app.views.item_icons import IconLoader, icon_loader, reset_icon_loader
from app.views.ranking_table import TIP_ICON_SIZE, name_tooltip

PICTURE = PNG_SIGNATURE + b"rest of the picture"


class _Answer:
    """What the fake API answers."""

    def __init__(self, status: int, content: bytes) -> None:
        self.status_code, self.content = status, content


class _Session(requests.Session):
    """Answers every request with ``answer``, or raises it; keeps the addresses asked for."""

    def __init__(self, answer: _Answer | Exception) -> None:
        super().__init__()
        self.answer, self.asked = answer, []  # type: ignore[var-annotated]

    def get(self, url: str | bytes, **kwargs: object) -> requests.Response:
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer  # type: ignore[return-value]


@pytest.fixture
def qt() -> Iterator[QApplication]:
    """The Qt application."""
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


# ---------------------------------------------------------------- downloading and keeping
def test_a_picture_is_kept_by_its_own_id_in_the_data_folder() -> None:
    session = _Session(_Answer(200, PICTURE))
    assert cached_icon(1309) is None

    path = download_icon(session, 1309)

    assert session.asked == ["https://api.dofusdu.de/dofus3/v1/img/item/1309-64.png"] == [icon_url(1309)]
    assert path == icon_path(1309) == get_icons_dir() / "1309.png" == cached_icon(1309)
    assert path.read_bytes() == PICTURE


@pytest.mark.parametrize(
    "answer",
    [
        _Answer(404, b"not found"),
        _Answer(200, b"<html>not a picture</html>"),
        _Answer(200, PNG_SIGNATURE + bytes(item_icons.MAX_BYTES)),  # far too big for one
        requests.ConnectionError("offline"),
    ],
    ids=["missing", "not-png", "too-big", "offline"],
)
def test_what_is_not_a_picture_is_never_kept(answer: _Answer | Exception) -> None:
    with pytest.raises(IconError):
        download_icon(_Session(answer), 1309)

    assert cached_icon(1309) is None


def test_a_picture_that_cannot_be_written_is_an_icon_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(path: Path, content: bytes) -> None:
        raise DataFileWriteError(path, "disk full")

    monkeypatch.setattr(item_icons, "atomic_write", refuse)

    with pytest.raises(IconError, match="disk full"):
        download_icon(_Session(_Answer(200, PICTURE)), 1309)


# ---------------------------------------------------------------- the loader
def _keeper(asked: list[int], fail: frozenset[int] = frozenset()) -> Callable[[requests.Session, int], Path]:
    """A download that writes the picture, or fails for the ids in ``fail``; it notes each id asked."""

    def download(session: requests.Session, icon: int) -> Path:
        asked.append(icon)
        if icon in fail:
            raise IconError("offline")
        path = icon_path(icon)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PICTURE)
        return path

    return download


def _wait_for(qt: QApplication, done: Callable[[], bool]) -> None:
    """Let the loader's thread and the window's events run until ``done``."""
    deadline = time.monotonic() + 5
    while not done() and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.005)
    assert done()


def test_each_picture_is_asked_for_once_a_run_whether_it_comes_or_not(qt: QApplication) -> None:
    asked: list[int] = []
    loader = IconLoader(_keeper(asked, fail=frozenset({2})), session=requests.Session)
    came: list[int] = []
    loader.ready.connect(came.append)

    for icon in (1, 2, 1, 2, 3):
        loader.ask(icon)
    _wait_for(qt, lambda: came == [1, 3] and len(asked) == 3)

    assert asked == [1, 2, 3]  # 2 failed: not asked again at each pointing
    assert loader.path(1) == icon_path(1) and loader.path(2) is None
    loader.ask(1)
    loader.ask(2)
    qt.processEvents()
    assert asked == [1, 2, 3]


def test_the_pictures_on_disk_are_known_without_a_download(qt: QApplication) -> None:
    get_icons_dir().mkdir(parents=True)
    icon_path(5).write_bytes(PICTURE)
    (get_icons_dir() / "not-a-picture-id.png").write_bytes(PICTURE)
    asked: list[int] = []

    loader = IconLoader(_keeper(asked), session=requests.Session)
    loader.ask(5)

    assert loader.path(5) == icon_path(5) and asked == []


def test_every_table_shares_one_loader(qt: QApplication) -> None:
    assert icon_loader() is icon_loader()
    first = icon_loader()
    reset_icon_loader()
    assert icon_loader() is not first


# ---------------------------------------------------------------- the tooltip
def test_the_tooltip_shows_the_picture_beside_the_set_or_either_alone(tmp_path: Path) -> None:
    picture = tmp_path / "7.png"
    source = QUrl.fromLocalFile(str(picture)).toString()

    assert name_tooltip(None, None) == "" and name_tooltip("Gobball Set", None) == "Gobball Set"
    assert name_tooltip(None, picture) == f'<img src="{source}" width="{TIP_ICON_SIZE}" height="{TIP_ICON_SIZE}">'
    both = name_tooltip("Set <Gobball> & co", picture)
    assert f'src="{source}"' in both and "Set &lt;Gobball&gt; &amp; co" in both  # the name is text, not markup
