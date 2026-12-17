"""Admin audit trail: one log line per admin action (who, what, when), never secrets.

Lines go to the "satquery.audit" logger, so they appear in the server log
(Cloud Run: Logs Explorer, search for "admin-audit").
"""

import logging
from datetime import datetime, timezone

from fastapi import Request

log = logging.getLogger("satquery.audit")
_SAFE_VALUE_CHARS = 120


def _who(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if isinstance(user, dict):
        return f"user {user.get('id')} <{user.get('email', '')}>"
    return "local operator"


def _clean(value: object) -> str:
    """Short, single-line text so a value can never forge extra log lines."""
    text = str(value).replace("\r", " ").replace("\n", " ")
    return text[:_SAFE_VALUE_CHARS]


def admin_action(request: Request, action: str, **details: object) -> None:
    """Record an admin action. Pass only non-secret details (ids, dates, masked hints)."""
    when = datetime.now(timezone.utc).isoformat(timespec="seconds")
    extra = " ".join(f"{key}={_clean(value)}" for key, value in sorted(details.items()))
    log.warning("admin-audit when=%s who=%s action=%s %s", when, _clean(_who(request)), action, extra)


def admin_refused(request: Request) -> None:
    """Record a refused attempt to use an admin route."""
    log.warning(
        "admin-audit when=%s who=%s action=refused path=%s",
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
        _clean(_who(request)),
        _clean(request.url.path),
    )
