"""HTTP sessions that only speak HTTPS, whatever a server answers.

The program's own addresses are all ``https://``, but a server may answer with a redirect to an
``http://`` one, and requests would follow it: the notification and its topic would then travel
unencrypted, and the recipes could be changed on the way.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import requests
from requests.adapters import BaseAdapter

from ..models.i18n import _


class InsecureConnectionRefused(requests.RequestException):
    """An unencrypted address was asked for, as by a redirect; nothing was sent to it."""


class _RefusingAdapter(BaseAdapter):
    """Refuses every request it is given."""

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: Any = None,
        verify: bool | str = True,
        cert: Any = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        # The address is left out: it is the server's choice, and this message may be logged
        raise InsecureConnectionRefused(_("the server redirected to an unencrypted address"), request=request)

    def close(self) -> None:
        """Nothing to close: no connection is ever made."""


class HttpsSession(requests.Session):
    """A session whose ``http://`` requests, redirects included, raise ``InsecureConnectionRefused``."""

    def __init__(self) -> None:
        super().__init__()
        self.mount("http://", _RefusingAdapter())
