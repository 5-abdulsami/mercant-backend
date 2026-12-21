"""Time helpers. All persisted timestamps are UTC; tenant timezone is for display/business days."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    return datetime.now(UTC)


def business_date(moment: datetime, timezone: str) -> date:
    """The tenant-local calendar date of a UTC moment (used for reports and rollups)."""
    return moment.astimezone(ZoneInfo(timezone)).date()


def business_day_bounds_utc(day: date, timezone: str) -> tuple[datetime, datetime]:
    """UTC [start, end) of a tenant-local calendar day."""
    tz = ZoneInfo(timezone)
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    end = datetime.fromordinal(day.toordinal() + 1).replace(tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)
