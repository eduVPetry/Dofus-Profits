"""The items' pictures, from the API to the disk: what is kept, under which name, and what is refused."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests

from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_icons_dir
from app.services import item_icons
from app.services.item_icons import PNG_SIGNATURE, IconError, cached_icon, download_icon, icon_path, icon_url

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
