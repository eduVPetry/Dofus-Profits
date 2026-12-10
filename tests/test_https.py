"""The program's connections stay encrypted: a redirect to an http:// address is refused."""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from typing import Any

import pytest
import requests
from requests.adapters import BaseAdapter

from app.services import game_api
from app.services.https import HttpsSession, InsecureConnectionRefused


class _Redirecting(BaseAdapter):
    """Answers every request with a redirect to ``location``, or with success when already there."""

    def __init__(self, location: str) -> None:
        super().__init__()
        self.location = location
        self.asked: list[str] = []

    def send(self, request: requests.PreparedRequest, *args: Any, **kwargs: Any) -> requests.Response:
        self.asked.append(str(request.url))
        response = requests.Response()
        response.request, response.url = request, str(request.url)
        response.status_code = 200 if response.url == self.location else 307
        response.headers["Location"] = self.location
        response.raw = BytesIO(b"{}")
        return response

    def close(self) -> None:
        pass


@pytest.mark.parametrize("make_session", [HttpsSession, game_api.make_session], ids=["notifications", "recipes"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_redirect_to_an_unencrypted_address_is_refused(
    make_session: Callable[[], requests.Session], method: str
) -> None:
    session, server = make_session(), _Redirecting("http://example.com/secret")
    session.mount("https://", server)

    with pytest.raises(InsecureConnectionRefused) as refused:
        session.request(method, "https://example.com/", json={})

    assert server.asked == ["https://example.com/"]
    assert "example.com" not in str(refused.value)  # it may be logged


def test_a_redirect_to_another_encrypted_address_is_followed() -> None:
    session, server = HttpsSession(), _Redirecting("https://example.org/")
    session.mount("https://", server)

    assert session.get("https://example.com/").status_code == 200
    assert server.asked == ["https://example.com/", "https://example.org/"]
