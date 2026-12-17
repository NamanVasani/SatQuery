"""Optional CAPTCHA for sign-in and sign-up: Cloudflare Turnstile (free).

Off unless BOTH TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are set, so current
users are never blocked by default. See docs/SECURITY.md for how to switch it on.
"""

import logging

import httpx
from fastapi import HTTPException

from .config import get_settings

log = logging.getLogger("satquery.captcha")
VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
FAILED = "The 'I am human' check did not pass. Please tick it again and retry."


def _secret() -> str:
    secret = get_settings().turnstile_secret_key
    return secret.get_secret_value().strip() if secret else ""


def site_key() -> str | None:
    """The public site key when the CAPTCHA is switched on, else None."""
    key = get_settings().turnstile_site_key.strip()
    return key if key and _secret() else None


async def require(token: str, client_address: str = "") -> None:
    """Refuse the request unless Turnstile confirms the token (no-op when switched off)."""
    if site_key() is None:
        return
    if not token:
        raise HTTPException(400, FAILED)
    data = {"secret": _secret(), "response": token}
    if client_address:
        data["remoteip"] = client_address
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            reply = await http.post(VERIFY_URL, data=data)
        ok = reply.status_code == 200 and bool(reply.json().get("success"))
    except (httpx.HTTPError, ValueError):
        log.warning("Turnstile could not be reached; sign-in refused for safety")
        raise HTTPException(
            503, "The 'I am human' check is not reachable right now. Please try again shortly."
        ) from None
    if not ok:
        raise HTTPException(400, FAILED)
