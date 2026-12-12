"""Notifications on the player's phone, through ntfy (https://ntfy.sh).

A long price update tells the player when it has finished, so they can leave the program reading.
The player subscribes to a topic in the ntfy app and gives its name in Settings > Notifications
(or in ``config/local.yaml``, which wins);
nothing else is needed: no account and no password. Whoever knows the topic can read what is sent
to it, so the topic should be hard to guess.

Failures are logged and never interrupt the application.
"""

from __future__ import annotations

import logging
import threading
import time

import requests

from ..models.config import NotificationSettings
from ..models.i18n import _
from .https import HttpsSession

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15
TAGS = ["moneybag"]  # the icon ntfy shows next to the message
# ntfy's priorities: 3 is the default; 4 makes the phone alert the player at once
DEFAULT_PRIORITY = 3
URGENT_PRIORITY = 4


def send_notification(*, settings: NotificationSettings, title: str, message: str, urgent: bool = False) -> bool:
    """Publish one message to the topic; ``urgent`` when the program waits for the player.
    Returns True when the server accepted it; logs and returns False otherwise."""
    # Published as JSON to the server's root, so the title and the message can hold any character
    priority = URGENT_PRIORITY if urgent else DEFAULT_PRIORITY
    body = {"topic": settings.topic, "title": title, "message": message, "tags": TAGS, "priority": priority}
    try:
        with HttpsSession() as session:
            response = session.post(f"{settings.server}/", json=body, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
    except requests.RequestException as exc:
        log.warning(_("Notification not sent: %s: %s"), exc.__class__.__name__, exc)
        return False
    return True


_pending: list[threading.Thread] = []


def send_notification_in_background(
    *, settings: NotificationSettings, title: str, message: str, urgent: bool = False
) -> threading.Thread:
    """Send the notification in a background thread, so the update goes on meanwhile; failures are logged."""
    t = threading.Thread(
        target=send_notification,
        kwargs={"settings": settings, "title": title, "message": message, "urgent": urgent},
        daemon=True,  # a hung server must not keep the process alive past wait_for_pending_notifications()
        name="notifier",
    )
    _pending.append(t)
    t.start()
    return t


def wait_for_pending_notifications(timeout: float) -> int:
    """Give background sends up to ``timeout`` seconds in total. Returns how many are still running."""
    deadline = time.monotonic() + timeout
    for t in _pending:
        t.join(max(0.0, deadline - time.monotonic()))
    _pending[:] = [t for t in _pending if t.is_alive()]
    if _pending:
        log.warning(_("%d notification(s) still being sent were dropped on closing."), len(_pending))
    return len(_pending)
