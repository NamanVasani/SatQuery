"""E-mail copies of "My places" alerts. OFF unless an SMTP account is configured.

Free (₹0) ways to switch it on (the owner signs up and creates the password himself):

* Gmail: turn on 2-Step Verification, then create an "App password" (Google Account -> Security).
  SMTP_HOST=smtp.gmail.com, SMTP_PORT=587, SMTP_USERNAME=<that Gmail address>, SMTP_PASSWORD=<app password>.
* Brevo free plan (300 e-mails a day): SMTP & API -> SMTP key.
  SMTP_HOST=smtp-relay.brevo.com, SMTP_PORT=587, SMTP_USERNAME=<Brevo SMTP login>,
  SMTP_PASSWORD=<SMTP key>, ALERT_EMAIL_FROM=<a sender address verified in Brevo>.

Sending never blocks or breaks a check: failures are logged and the in-app alert still exists.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import get_settings

log = logging.getLogger("satquery.alert_email")
TIMEOUT_SECONDS = 20


def _settings():
    s = get_settings()
    password = s.smtp_password.get_secret_value() if s.smtp_password else ""
    return (
        s.smtp_host.strip(),
        int(s.smtp_port),
        s.smtp_username.strip(),
        password,
        (s.alert_email_from.strip() or s.smtp_username.strip()),
    )


def configured() -> bool:
    host, _, username, password, sender = _settings()
    return bool(host and username and password and "@" in sender)


def build_message(to: str, alerts: list[dict], app_url: str = "") -> EmailMessage:
    """One e-mail listing every new alert from one check."""
    *_, sender = _settings()
    message = EmailMessage()
    first = alerts[0]
    message["Subject"] = (
        f"SatQuery alert: {first['title']} · {first['place_name']}"
        if len(alerts) == 1
        else f"SatQuery: {len(alerts)} new alerts for your places"
    )
    message["From"] = sender
    message["To"] = to
    lines = ["New changes were found at your watched places:", ""]
    for alert in alerts:
        lines += [f"• {alert['title']} · {alert['place_name']}", f"  {alert['message']}", ""]
    if app_url:
        lines.append(f"Open My places: {app_url.rstrip('/')}/places")
    lines += [
        "",
        "These are satellite estimates for awareness, not official warnings.",
        "You get this because e-mail alerts are on in SatQuery → My places. Turn them off there.",
    ]
    message.set_content("\n".join(lines))
    return message


def send(to: str, alerts: list[dict], app_url: str = "") -> bool:
    """Send one e-mail; True when the SMTP server accepted it. Never raises."""
    if not alerts or not configured() or "@" not in to:
        return False
    host, port, username, password, _ = _settings()
    try:
        message = build_message(to, alerts, app_url)
        context = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SECONDS, context=context) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS) as server:
                server.starttls(context=context)
                server.login(username, password)
                server.send_message(message)
        return True
    except Exception as exc:  # never let an e-mail problem break a check
        log.warning("alert e-mail not sent: %s", type(exc).__name__)
        return False
