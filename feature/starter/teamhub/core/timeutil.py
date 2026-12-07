"""Date and time helpers shared across modules.

Inside the application datetimes are always timezone-aware UTC values. SQLite
stores them as naive UTC (see ``teamhub.core.db.UTCDateTime``). Due dates are
plain ``date`` objects interpreted in the workspace timezone.

Weekdays follow Python's numbering: Monday is 0 and Sunday is 6. Working days
are persisted as a comma separated list of short names (``"mon,tue,wed"``).
"""

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_WORKING_DAYS: tuple[int, ...] = (0, 1, 2, 3, 4)
DEFAULT_TIMEZONE = "UTC"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------
# Naive/aware conversion and serialization
# --------------------------------------------------------------------------


def ensure_aware(value: datetime) -> datetime:
    """Return ``value`` as an aware datetime, treating naive values as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def to_naive_utc(value: datetime) -> datetime:
    """Convert a datetime to naive UTC for storage."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def from_naive_utc(value: datetime | None) -> datetime | None:
    """Convert a stored naive UTC datetime back to an aware UTC datetime."""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(UTC)
    return value.replace(tzinfo=UTC)


def isoformat(value: datetime | None) -> str | None:
    """Serialize a datetime as ISO 8601 UTC with a trailing ``Z``."""
    if value is None:
        return None
    value = ensure_aware(value).astimezone(UTC)
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def date_isoformat(value: date | None) -> str | None:
    """Serialize a date as ``YYYY-MM-DD``."""
    return value.isoformat() if value is not None else None


def parse_date(value: str) -> date:
    """Parse a strict ``YYYY-MM-DD`` string.

    Raises ``ValueError`` for anything else, including datetimes.
    """
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise ValueError(f"invalid date: {value!r}")
    return date.fromisoformat(value.strip())


def parse_datetime(value: str) -> datetime:
    """Parse an ISO 8601 datetime into an aware UTC datetime.

    A trailing ``Z`` is accepted; naive values are interpreted as UTC.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid datetime: {value!r}")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return ensure_aware(parsed).astimezone(UTC)


# --------------------------------------------------------------------------
# Timezones
# --------------------------------------------------------------------------


@lru_cache(maxsize=256)
def get_zone(name: str) -> ZoneInfo:
    """Return the ``ZoneInfo`` for an IANA name, raising ``ValueError`` if unknown."""
    if not name or not isinstance(name, str):
        raise ValueError("timezone name is required")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown timezone: {name!r}") from exc


def is_valid_timezone(name: object) -> bool:
    if not isinstance(name, str):
        return False
    try:
        get_zone(name)
    except ValueError:
        return False
    return True


@lru_cache(maxsize=1)
def timezone_choices() -> tuple[str, ...]:
    """Timezones offered in the UI: canonical ``Area/City`` names plus UTC."""
    names = {
        name
        for name in available_timezones()
        if "/" in name and not name.startswith(("Etc/", "SystemV/", "posix/", "right/"))
    }
    names.add("UTC")
    return tuple(sorted(names))


def localize(value: datetime, tz_name: str) -> datetime:
    """Convert an aware (or naive UTC) datetime into the given timezone."""
    return ensure_aware(value).astimezone(get_zone(tz_name))


def local_date(value: datetime, tz_name: str) -> date:
    """The calendar date of ``value`` as seen in ``tz_name``."""
    return localize(value, tz_name).date()


def start_of_day(day: date, tz_name: str) -> datetime:
    """Aware UTC datetime of local midnight at the start of ``day``."""
    local = datetime.combine(day, time.min, tzinfo=get_zone(tz_name))
    return local.astimezone(UTC)


def end_of_day(day: date, tz_name: str) -> datetime:
    """Aware UTC datetime of local midnight at the end of ``day`` (exclusive)."""
    return start_of_day(day + timedelta(days=1), tz_name)


# --------------------------------------------------------------------------
# Working days
# --------------------------------------------------------------------------


def parse_weekday(value: int | str) -> int:
    """Parse a weekday given as ``0-6`` or a short/long English name."""
    if isinstance(value, bool):
        raise ValueError(f"invalid weekday: {value!r}")
    if isinstance(value, int):
        if 0 <= value <= 6:
            return value
        raise ValueError(f"invalid weekday: {value!r}")
    if isinstance(value, str):
        key = value.strip().lower()[:3]
        if key in WEEKDAYS:
            return WEEKDAYS.index(key)
        if key.isdigit():
            return parse_weekday(int(key))
    raise ValueError(f"invalid weekday: {value!r}")


def parse_working_days(value: str | Iterable[int | str]) -> tuple[int, ...]:
    """Parse working days from ``"mon,tue"`` or an iterable of names/numbers.

    Returns a sorted tuple of unique weekday numbers. At least one day is
    required.
    """
    if isinstance(value, str):
        items: Iterable[int | str] = [part for part in value.split(",") if part.strip()]
    else:
        items = value
    days = sorted({parse_weekday(item) for item in items})
    if not days:
        raise ValueError("at least one working day is required")
    return tuple(days)


def format_working_days(days: Iterable[int]) -> str:
    return ",".join(WEEKDAYS[day] for day in sorted(set(days)))


def weekday_name(day: int) -> str:
    return WEEKDAYS[day]


def is_working_day(day: date, working_days: Iterable[int] = DEFAULT_WORKING_DAYS) -> bool:
    return day.weekday() in set(working_days)


def next_working_day(day: date, working_days: Iterable[int] = DEFAULT_WORKING_DAYS) -> date:
    """The first working day on or after ``day``."""
    allowed = set(working_days)
    if not allowed:
        raise ValueError("at least one working day is required")
    current = day
    while current.weekday() not in allowed:
        current += timedelta(days=1)
    return current


def add_working_days(day: date, count: int, working_days: Iterable[int] = DEFAULT_WORKING_DAYS) -> date:
    """Move ``count`` working days forward (or backward when negative) from ``day``.

    ``day`` itself is not counted, so adding one working day to a Friday with a
    Monday-Friday week lands on the following Monday.
    """
    allowed = set(working_days)
    if not allowed:
        raise ValueError("at least one working day is required")
    step = 1 if count >= 0 else -1
    remaining = abs(count)
    current = day
    while remaining:
        current += timedelta(days=step)
        if current.weekday() in allowed:
            remaining -= 1
    return current


def working_days_between(start: date, end: date, working_days: Iterable[int] = DEFAULT_WORKING_DAYS) -> int:
    """Number of working days in the half-open interval ``(start, end]``.

    Returns a negative count when ``end`` is before ``start``.
    """
    if end == start:
        return 0
    if end < start:
        return -working_days_between(end, start, working_days)
    allowed = set(working_days)
    total_days = (end - start).days
    full_weeks, extra = divmod(total_days, 7)
    count = full_weeks * len(allowed)
    current = start + timedelta(days=full_weeks * 7)
    for _ in range(extra):
        current += timedelta(days=1)
        if current.weekday() in allowed:
            count += 1
    return count


# --------------------------------------------------------------------------
# Weeks
# --------------------------------------------------------------------------


def iso_week(day: date) -> str:
    """ISO week label such as ``2026-W09``."""
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def start_of_week(day: date, week_start: int = 0) -> date:
    """The first day of the week containing ``day``.

    ``week_start`` uses Python weekday numbers (0 = Monday, 6 = Sunday).
    """
    offset = (day.weekday() - week_start) % 7
    return day - timedelta(days=offset)
