import smtplib
import threading
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any, Sequence

import keyring


@dataclass(frozen=True)
class SMTPConfig:
    host: str = "smtp.gmail.com"
    port: int = 587
    username: str = "dofusprofits@gmail.com"
    display_name: str = "Dofus Profits"
    timeout: int = 60


def send_email(
    *,
    config: SMTPConfig,
    to: Sequence[str],
    subject: str,
    text: str,
) -> Any | None:
    if not to:
        print("Mail not sent. Provide at least one recipient.")
        return ""

    msg = EmailMessage()
    msg["From"] = formataddr((config.display_name, config.username))
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(text)

    server = smtplib.SMTP(config.host, config.port, timeout=config.timeout)
    try:
        server.ehlo()
        if not server.has_extn("starttls"):
            print("Mail not sent. Server does not advertise STARTTLS; aborting.")
            return ""
        server.starttls()  # uses ssl.create_default_context() internally
        server.ehlo()
        password = keyring.get_password("dofusprofits.smtp", "password")
        if not password:
            print("Mail not sent. SMTP password missing in keyring.")
            return ""
        server.login(config.username, password)
        server.send_message(msg, from_addr=config.username, to_addrs=to)
    finally:
        try:
            server.quit()
        except Exception:
            server.close()
    return msg.get("Message-ID")


def send_email_in_background(
    *,
    config: SMTPConfig,
    to: Sequence[str],
    subject: str,
    text: str,
) -> threading.Thread:
    t = threading.Thread(
        target=send_email,
        kwargs={
            "config": config,
            "to": to,
            "subject": subject,
            "text": text,
        },
        daemon=True,
        name="email-sender",
    )
    t.start()
    return t
