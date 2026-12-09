"""INT-03: notification failures are logged, never raised; no recipient means no send."""

from __future__ import annotations

import smtplib
import threading
from typing import Any
from unittest.mock import MagicMock

import pytest
from keyring.errors import KeyringError
from pytest_mock import MockerFixture

from app.models.config import SENDER
from app.services import mailer
from app.services.mailer import SMTPConfig, send_email, send_email_in_background, wait_for_pending_emails

CONFIG = SMTPConfig()
MESSAGE: dict[str, Any] = {"config": CONFIG, "to": ["dono@example.com"], "subject": "Assunto", "text": "Texto"}


@pytest.fixture
def password(mocker: MockerFixture) -> Any:
    return mocker.patch("app.services.mailer.keyring.get_password", return_value="segredo")


@pytest.fixture
def smtp(mocker: MockerFixture) -> Any:
    server = MagicMock()
    server.has_extn.return_value = True
    factory = mocker.patch("app.services.mailer.smtplib.SMTP")
    factory.return_value.__enter__.return_value = server
    return server


def test_sends_with_starttls_and_login(password: Any, smtp: Any) -> None:
    assert send_email(**MESSAGE) is True

    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("dofusprofits@gmail.com", "segredo")
    msg = smtp.send_message.call_args.args[0]
    assert (msg["To"], msg["Subject"]) == ("dono@example.com", "Assunto")


def test_no_recipient_sends_nothing(password: Any, smtp: Any, caplog: pytest.LogCaptureFixture) -> None:
    assert send_email(**{**MESSAGE, "to": []}) is False
    smtp.send_message.assert_not_called()
    assert "nenhum destinatário" in caplog.text


def test_missing_password_does_not_connect(mocker: MockerFixture, smtp: Any) -> None:
    mocker.patch("app.services.mailer.keyring.get_password", return_value=None)
    assert send_email(**MESSAGE) is False
    smtp.ehlo.assert_not_called()


def test_keyring_failure_is_logged(mocker: MockerFixture, caplog: pytest.LogCaptureFixture) -> None:
    mocker.patch("app.services.mailer.keyring.get_password", side_effect=KeyringError("sem backend"))
    assert send_email(**MESSAGE) is False
    assert "keyring" in caplog.text


def test_server_without_starttls_is_refused(password: Any, smtp: Any) -> None:
    smtp.has_extn.return_value = False
    assert send_email(**MESSAGE) is False
    smtp.login.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [smtplib.SMTPAuthenticationError(535, b"bad"), ConnectionRefusedError("refused"), TimeoutError("slow")],
    ids=["auth", "refused", "timeout"],
)
def test_smtp_failures_are_logged_not_raised(
    password: Any, smtp: Any, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    smtp.login.side_effect = error
    assert send_email(**MESSAGE) is False
    assert "E-mail não enviado" in caplog.text


def test_background_sends_are_awaited_at_exit(mocker: MockerFixture) -> None:
    release = threading.Event()
    sent: list[str] = []

    def slow_send(**kwargs: Any) -> bool:
        release.wait(5)
        sent.append(kwargs["subject"])
        return True

    mocker.patch("app.services.mailer.send_email", slow_send)
    send_email_in_background(**MESSAGE)

    assert wait_for_pending_emails(0.05) == 1  # still running after the timeout: reported, not blocking
    release.set()
    assert wait_for_pending_emails(5) == 0
    assert sent == ["Assunto"]


def test_sender_and_keyring_entry_are_fixed() -> None:
    # D-12: changing any of these would break the password already stored on each machine
    assert (SENDER, mailer.KEYRING_SERVICE, mailer.KEYRING_USERNAME) == (
        "dofusprofits@gmail.com",
        "dofusprofits.smtp",
        "password",
    )
    assert SMTPConfig().username == SENDER
