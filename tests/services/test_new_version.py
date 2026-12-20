"""A newer version of the program: which one this is, and what GitHub's latest release means for it."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
import requests
from requests.adapters import HTTPAdapter

from app.services import new_version


def _answer(monkeypatch: pytest.MonkeyPatch, body: bytes, status: int = 200) -> list[str]:
    """GitHub answers every request with ``body``. Returns the addresses asked."""
    asked: list[str] = []

    def send(_self: HTTPAdapter, request: requests.PreparedRequest, **_options: Any) -> requests.Response:
        asked.append(str(request.url))
        response = requests.Response()
        response.request, response.url, response.status_code = request, str(request.url), status
        response.raw = BytesIO(body)
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return asked


@pytest.mark.parametrize(
    ("text", "version"), [("v1.0.1\n", "1.0.1"), ("\n", None), ("1.0.1\n", None), ("v1.0-beta\n", None)]
)
def test_the_package_knows_its_version_from_its_tag(tmp_path: Path, text: str, version: str | None) -> None:
    file = tmp_path / "version.txt"
    file.write_text(text, encoding="utf-8")
    assert new_version.package_version(file) == version


def test_the_source_code_has_no_version() -> None:
    assert new_version.package_version() is None


@pytest.mark.parametrize(
    ("tag", "found"), [("v1.10.0", "1.10.0"), ("v2.0", "2.0"), ("v1.9.0", None), ("v1.8.9", None), ("nightly", None)]
)
def test_only_a_later_version_is_newer(monkeypatch: pytest.MonkeyPatch, tag: str, found: str | None) -> None:
    asked = _answer(monkeypatch, f'{{"tag_name": "{tag}"}}'.encode())
    assert new_version.newer_version("1.9.0") == found
    assert asked == [new_version.LATEST_RELEASE]


@pytest.mark.parametrize(
    ("body", "status"),
    [(b"not json", 200), (b"[]", 200), (b"{}", 200), (b'{"tag_name": 2}', 200), (b'{"tag_name": "v2.0.0"}', 403)],
)
def test_an_answer_that_gives_no_version_is_none(monkeypatch: pytest.MonkeyPatch, body: bytes, status: int) -> None:
    _answer(monkeypatch, body, status)
    assert new_version.newer_version("1.0.0") is None


def test_without_internet_there_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def send(*_arguments: Any, **_options: Any) -> requests.Response:
        raise requests.ConnectionError("no route")

    monkeypatch.setattr(HTTPAdapter, "send", send)
    assert new_version.newer_version("1.0.0") is None
