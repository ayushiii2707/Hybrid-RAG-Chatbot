"""Outgoing email. Codes are only ever delivered here, never in an API response."""

import logging
import smtplib
from email.message import EmailMessage

from app.config import get_settings

logger = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    if not settings.can_send_codes:
        logger.error("No SMTP server configured; an email was not sent")  # never log a code in production
        return
    if not settings.smtp_host:
        logger.warning("No SMTP server configured; email for %s: %s", to, body)
        return
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.smtp_from, to, subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            server.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.exception("Could not send email")
