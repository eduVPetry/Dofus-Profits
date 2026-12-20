"""Notifications through ntfy: one HTTPS request per message; failures are logged, never raised."""

from __future__ import annotations

import threading
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests
from pytest_mock import MockerFixture

from app.models.config import NotificationSettings
from app.services.notifier import send_notification, send_notification_in_background, wait_for_pending_notifications

SETTINGS = NotificationSettings(topic="dofus-profits-teste")
MESSAGE: dict[str, Any] = {"settings": SETTINGS, "title": "Título", "message": "Preços de ferreiro extraídos"}


@pytest.fixture
def post(mocker: MockerFixture) -> MagicMock:
    """A fake ntfy server that accepts everything."""
    return mocker.patch("app.services.notifier.HttpsSession.post")


def test_publishes_the_message_as_json_to_the_topic(post: MagicMock) -> None:
    assert send_notification(**MESSAGE) is True

    (url,) = post.call_args.args
    assert url == "https://ntfy.sh/"
    body = post.call_args.kwargs["json"]
    assert (body["topic"], body["title"], body["message"]) == (
        "dofus-profits-teste",
        "Título",
        "Preços de ferreiro extraídos",
    )
    assert body["priority"] == 3  # ntfy's default: nothing waits for the player
    assert post.call_args.kwargs["timeout"] > 0


def test_a_notification_that_waits_for_the_player_alerts_the_phone(post: MagicMock) -> None:
    send_notification(**MESSAGE, urgent=True)
    assert post.call_args.kwargs["json"]["priority"] == 4


def test_uses_the_players_own_server(post: MagicMock) -> None:
    send_notification(**{**MESSAGE, "settings": NotificationSettings(topic="t", server="https://ntfy.example.com")})
    assert post.call_args.args == ("https://ntfy.example.com/",)


@pytest.mark.parametrize(
    "error",
    [requests.ConnectionError("refused"), requests.Timeout("slow"), requests.HTTPError("429 Too Many Requests")],
    ids=["refused", "timeout", "refused-by-server"],
)
def test_failures_are_logged_not_raised(post: MagicMock, caplog: pytest.LogCaptureFixture, error: Exception) -> None:
    if isinstance(error, requests.HTTPError):
        post.return_value.raise_for_status.side_effect = error  # the server answered with an error
    else:
        post.side_effect = error
    assert send_notification(**MESSAGE) is False
    assert "Notification not sent" in caplog.text


def test_background_sends_are_awaited_at_exit(mocker: MockerFixture) -> None:
    release = threading.Event()
    sent: list[str] = []

    def slow_send(**kwargs: Any) -> bool:
        release.wait(5)
        sent.append(kwargs["title"])
        return True

    mocker.patch("app.services.notifier.send_notification", slow_send)
    send_notification_in_background(**MESSAGE)

    assert wait_for_pending_notifications(0.05) == 1  # still running after the timeout: reported, not blocking
    release.set()
    assert wait_for_pending_notifications(5) == 0
    assert sent == ["Título"]
