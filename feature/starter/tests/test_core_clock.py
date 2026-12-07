from datetime import UTC, date, datetime, timedelta

import pytest

from teamhub.core import clock


def test_now_is_frozen_by_default_in_tests(frozen_clock):
    assert clock.now() == datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    assert clock.is_frozen()


def test_freeze_accepts_strings_and_naive_datetimes():
    with clock.freeze("2026-01-15T12:30:00+02:00"):
        assert clock.now() == datetime(2026, 1, 15, 10, 30, tzinfo=UTC)
    with clock.freeze(datetime(2026, 1, 15, 8, 0)):
        assert clock.now() == datetime(2026, 1, 15, 8, 0, tzinfo=UTC)


def test_nested_freeze_restores_outer_value():
    with clock.freeze("2026-05-01T00:00:00Z"):
        with clock.freeze("2027-01-01T00:00:00Z"):
            assert clock.now().year == 2027
        assert clock.now() == datetime(2026, 5, 1, tzinfo=UTC)


def test_advance_moves_innermost_clock(frozen_clock):
    clock.advance(timedelta(hours=3))
    assert clock.now() == datetime(2026, 3, 2, 12, 0, tzinfo=UTC)
    frozen_clock.advance(days=1)
    assert clock.now() == datetime(2026, 3, 3, 12, 0, tzinfo=UTC)


def test_advance_requires_frozen_clock(monkeypatch):
    monkeypatch.setattr(clock, "_frozen", [])
    with pytest.raises(RuntimeError):
        clock.advance(hours=1)
    assert clock.now().tzinfo is not None


def test_today_in_uses_timezone():
    with clock.freeze("2026-03-02T23:30:00Z"):
        assert clock.today_in("UTC") == date(2026, 3, 2)
        assert clock.today_in("Europe/Paris") == date(2026, 3, 3)
        assert clock.today_in("America/Los_Angeles") == date(2026, 3, 2)


def test_freeze_rejects_garbage():
    with pytest.raises(TypeError):
        with clock.freeze(12345):  # type: ignore[arg-type]
            pass
    with pytest.raises(ValueError):
        with clock.freeze("not a date"):
            pass
