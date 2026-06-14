"""US/Eastern clock + market-session helpers (zoneinfo with a safe fallback)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _et_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/New_York")
    except Exception:  # pragma: no cover - only if tz database is missing
        # EDT fallback (correct Mar-Nov). Logged by callers if it matters.
        return timezone(timedelta(hours=-4))


ET = _et_tz()


def now_et() -> datetime:
    return datetime.now(ET)


def et_today_iso() -> str:
    return now_et().date().isoformat()


def session_for(dt: datetime) -> str:
    """premarket | regular | afterhours | closed (weekends/holidays approx)."""
    if dt.weekday() >= 5:
        return "closed"
    mins = dt.hour * 60 + dt.minute
    if mins < 4 * 60:
        return "closed"
    if mins < 9 * 60 + 30:
        return "premarket"
    if mins < 16 * 60:
        return "regular"
    if mins < 20 * 60:
        return "afterhours"
    return "closed"
