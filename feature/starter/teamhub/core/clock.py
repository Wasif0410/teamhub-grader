"""The application clock.

Every piece of code that needs the current time goes through this module
instead of calling ``datetime.now()`` or ``date.today()``. That keeps time
handling in one place and lets tests (and the job runner) pin "now" to a known
value::

    with clock.freeze("2026-03-02T09:00:00Z") as frozen:
        ...
        frozen.advance(hours=2)   # or clock.advance(timedelta(hours=2))

Freezes can be nested; the innermost one wins and the outer value is restored
when it exits.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from teamhub.core import timeutil


class FrozenClock:
    """A handle on a frozen point in time that can be moved explicitly."""

    def __init__(self, at: datetime) -> None:
        self.at = at

    def advance(self, delta: timedelta | None = None, **kwargs: float) -> datetime:
        """Move the frozen time forward by ``delta`` or ``timedelta(**kwargs)``."""
        step = delta if delta is not None else timedelta(**kwargs)
        self.at = self.at + step
        return self.at

    def set(self, at: datetime | str) -> datetime:
        self.at = _coerce(at)
        return self.at

    def __repr__(self) -> str:
        return f"<FrozenClock {timeutil.isoformat(self.at)}>"


_frozen: list[FrozenClock] = []


def _coerce(at: datetime | str) -> datetime:
    if isinstance(at, str):
        return timeutil.parse_datetime(at)
    if isinstance(at, datetime):
        return timeutil.ensure_aware(at).astimezone(UTC)
    raise TypeError(f"cannot freeze clock at {at!r}")


def now() -> datetime:
    """Current time as a timezone-aware UTC datetime."""
    if _frozen:
        return _frozen[-1].at
    return datetime.now(UTC)


def today_in(tz_name: str) -> date:
    """Today's date in the given IANA timezone."""
    return timeutil.local_date(now(), tz_name)


def is_frozen() -> bool:
    return bool(_frozen)


@contextmanager
def freeze(at: datetime | str) -> Iterator[FrozenClock]:
    """Freeze the clock at ``at`` for the duration of the ``with`` block."""
    frozen = FrozenClock(_coerce(at))
    _frozen.append(frozen)
    try:
        yield frozen
    finally:
        _frozen.remove(frozen)


def advance(delta: timedelta | None = None, **kwargs: float) -> datetime:
    """Advance the innermost frozen clock. Raises if the clock is not frozen."""
    if not _frozen:
        raise RuntimeError("clock.advance() requires a frozen clock")
    return _frozen[-1].advance(delta, **kwargs)
