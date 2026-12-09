"""E-mail notifications (INT-03). Failures are logged and never interrupt the application."""

from __future__ import annotations

import logging
import smtplib
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr

import keyring
from keyring.errors import KeyringError

log = logging.getLogger(__name__)

# The notification account (owner decision D-12): every installation sends from it.
SENDER = "dofusprofits@gmail.com"

# Where its SMTP password is kept: the OS keyring, never a file. These names must stay
# stable (D-12): changing them would make every machine store the password again.
KEYRING_SERVICE = "dofusprofits.smtp"
KEYRING_USERNAME = "password"


@dataclass(frozen=True)
class SMTPConfig:
    username: str = SENDER
    host: str = "smtp.gmail.com"
    port: int = 587
    display_name: str = "Dofus Profits"
    timeout: int = 60


def send_email(*, config: SMTPConfig, to: Sequence[str], subject: str, text: str) -> bool:
    """Send one message. Returns True when the server accepted it; logs and returns False otherwise."""
    if not to:
        log.warning("E-mail não enviado: nenhum destinatário.")
        return False

    try:
        password = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
    except KeyringError as exc:
        log.warning("E-mail não enviado: falha ao ler a senha SMTP do keyring (%s).", exc)
        return False
    if not password:
        log.warning("E-mail não enviado: senha SMTP ausente no keyring (serviço %r).", KEYRING_SERVICE)
        return False

    msg = EmailMessage()
    msg["From"] = formataddr((config.display_name, config.username))
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(text)

    try:
        with smtplib.SMTP(config.host, config.port, timeout=config.timeout) as server:
            server.ehlo()
            if not server.has_extn("starttls"):
                log.warning("E-mail não enviado: o servidor não oferece STARTTLS.")
                return False
            server.starttls()  # uses ssl.create_default_context() internally
            server.ehlo()
            server.login(config.username, password)
            server.send_message(msg, from_addr=config.username, to_addrs=list(to))
    except (smtplib.SMTPException, OSError) as exc:
        log.warning("E-mail não enviado: %s: %s", exc.__class__.__name__, exc)
        return False
    return True


_pending: list[threading.Thread] = []


def send_email_in_background(*, config: SMTPConfig, to: Sequence[str], subject: str, text: str) -> threading.Thread:
    t = threading.Thread(
        target=send_email,
        kwargs={"config": config, "to": list(to), "subject": subject, "text": text},
        daemon=True,  # a hung server must not keep the process alive past wait_for_pending_emails()
        name="email-sender",
    )
    _pending.append(t)
    t.start()
    return t


def wait_for_pending_emails(timeout: float) -> int:
    """Give background sends up to ``timeout`` seconds in total. Returns how many are still running."""
    deadline = time.monotonic() + timeout
    for t in _pending:
        t.join(max(0.0, deadline - time.monotonic()))
    _pending[:] = [t for t in _pending if t.is_alive()]
    if _pending:
        log.warning("%d e-mail(s) ainda em envio foram abandonados ao encerrar.", len(_pending))
    return len(_pending)
