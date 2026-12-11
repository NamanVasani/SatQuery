"""Shared "is Copernicus processing refused right now?" switch for batch features.

Planet chat and the monsoon tracker run many analyses in a row. When Copernicus refuses one for
quota (or a rejected key), every later call would fail the same way and could still count against
the account, so the batch stops at once and the switch stays on until the start of next month
(or until SATELLITE_QUOTA_BLOCKED_UNTIL, when the operator knows the reset date).

``is_quota_error`` matches the same refusals as farm_health.is_quota_error in PR #13; it is kept
here so these features work before that PR merges.
"""

from __future__ import annotations

from datetime import date

from fastapi import HTTPException

from .config import get_settings

_tripped_until: date | None = None


def is_quota_error(exc: HTTPException) -> bool:
    """True for Copernicus 401/402/403 processing refusals (quota used up or key refused)."""
    detail = str(exc.detail)
    return (
        any(f"({code})" in detail for code in (401, 402, 403))
        or "rejected SatQuery's key" in detail
        or "allowance" in detail.casefold()
        or "quota" in detail.casefold()
    )


def _first_of_next_month(today: date) -> date:
    return date(today.year + (today.month == 12), today.month % 12 + 1, 1)


def blocked_until(today: date | None = None) -> date | None:
    """The date processing is expected to work again, or None when it is not known to be refused."""
    today = today or date.today()
    candidates = []
    configured = get_settings().satellite_quota_blocked_until.strip()
    if configured:
        try:
            candidates.append(date.fromisoformat(configured))
        except ValueError:
            pass
    if _tripped_until is not None:
        candidates.append(_tripped_until)
    future = [day for day in candidates if day > today]
    return max(future) if future else None


def processing_blocked_until(today: date | None = None) -> date | None:
    """Like blocked_until(), but None while a backup imagery provider can do the work instead.

    Copernicus refusing processing only stops features when the admin forced Copernicus (no backups)."""
    from . import providers

    if providers.backup_available():
        return None
    return blocked_until(today)


def trip(today: date | None = None) -> date:
    """Remember a quota refusal until the start of next month."""
    global _tripped_until
    _tripped_until = _first_of_next_month(today or date.today())
    return _tripped_until


def reset() -> None:
    """Forget a runtime quota refusal (tests; or after the operator fixes the key)."""
    global _tripped_until
    _tripped_until = None


def message(until: date) -> str:
    return (
        "The free Copernicus satellite processing allowance is used up (or the key was refused), so no new "
        f"satellite pictures can be processed until {until.isoformat()}. Saved results still show."
    )
