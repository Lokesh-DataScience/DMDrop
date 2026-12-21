# app/lib/timefmt.py — show times in IST (India, UTC+5:30, no daylight saving). The database keeps UTC.
from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(UTC).astimezone(IST)


def to_ist(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(IST)


def fmt_ist(dt: datetime | None, pattern: str = "%d %b %I:%M %p") -> str:
    """For templates, 12-hour clock: '21 Dec 10:35 AM'. Empty for None."""
    d = to_ist(dt)
    return d.strftime(pattern) if d else ""
