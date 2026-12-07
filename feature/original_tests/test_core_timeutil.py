from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from teamhub.core import timeutil

MON_FRI = (0, 1, 2, 3, 4)


def test_isoformat_uses_z_suffix_and_converts_to_utc():
    paris = timezone(timedelta(hours=1))
    assert timeutil.isoformat(datetime(2026, 3, 2, 10, 0, tzinfo=paris)) == "2026-03-02T09:00:00Z"
    assert timeutil.isoformat(datetime(2026, 3, 2, 9, 0)) == "2026-03-02T09:00:00Z"
    assert timeutil.isoformat(None) is None


def test_naive_round_trip():
    aware = datetime(2026, 3, 2, 9, 15, tzinfo=UTC)
    naive = timeutil.to_naive_utc(aware)
    assert naive.tzinfo is None
    assert timeutil.from_naive_utc(naive) == aware


@pytest.mark.parametrize("value", ["2026-02-30", "2026-3-2", "2026-03-02T10:00:00", "", "tomorrow", None, 20260302])
def test_parse_date_is_strict(value):
    with pytest.raises(ValueError):
        timeutil.parse_date(value)


def test_parse_date_and_datetime():
    assert timeutil.parse_date(" 2026-03-02 ") == date(2026, 3, 2)
    assert timeutil.parse_datetime("2026-03-02T10:00:00Z") == datetime(2026, 3, 2, 10, tzinfo=UTC)
    assert timeutil.parse_datetime("2026-03-02T10:00:00+01:00") == datetime(2026, 3, 2, 9, tzinfo=UTC)
    assert timeutil.parse_datetime("2026-03-02T10:00:00") == datetime(2026, 3, 2, 10, tzinfo=UTC)


def test_timezones():
    assert timeutil.is_valid_timezone("Europe/Paris")
    assert not timeutil.is_valid_timezone("Mars/Olympus")
    assert not timeutil.is_valid_timezone(None)
    assert "UTC" in timeutil.timezone_choices()
    assert "Asia/Tokyo" in timeutil.timezone_choices()


def test_start_of_day_respects_dst():
    # Europe/Paris switches to summer time on 2026-03-29.
    assert timeutil.start_of_day(date(2026, 3, 28), "Europe/Paris") == datetime(2026, 3, 27, 23, tzinfo=UTC)
    assert timeutil.start_of_day(date(2026, 3, 30), "Europe/Paris") == datetime(2026, 3, 29, 22, tzinfo=UTC)
    assert timeutil.end_of_day(date(2026, 3, 29), "Europe/Paris") == datetime(2026, 3, 29, 22, tzinfo=UTC)


def test_parse_working_days_accepts_names_numbers_and_strings():
    assert timeutil.parse_working_days("mon,tue,wed") == (0, 1, 2)
    assert timeutil.parse_working_days(["Sunday", "monday", 4, "4"]) == (0, 4, 6)
    assert timeutil.format_working_days((4, 0, 0, 2)) == "mon,wed,fri"
    with pytest.raises(ValueError):
        timeutil.parse_working_days("")
    with pytest.raises(ValueError):
        timeutil.parse_working_days(["funday"])
    with pytest.raises(ValueError):
        timeutil.parse_working_days([7])


def test_add_working_days_skips_weekends():
    friday = date(2026, 3, 6)
    assert timeutil.add_working_days(friday, 1, MON_FRI) == date(2026, 3, 9)
    assert timeutil.add_working_days(friday, 0, MON_FRI) == friday
    assert timeutil.add_working_days(date(2026, 3, 2), 5, MON_FRI) == date(2026, 3, 9)
    assert timeutil.add_working_days(date(2026, 3, 9), -1, MON_FRI) == date(2026, 3, 6)


def test_add_working_days_with_custom_week():
    # Sunday-Thursday working week.
    sun_thu = timeutil.parse_working_days("sun,mon,tue,wed,thu")
    thursday = date(2026, 3, 5)
    assert timeutil.add_working_days(thursday, 1, sun_thu) == date(2026, 3, 8)


def test_working_days_between_counts_half_open_interval():
    monday = date(2026, 3, 2)
    assert timeutil.working_days_between(monday, monday, MON_FRI) == 0
    assert timeutil.working_days_between(monday, date(2026, 3, 6), MON_FRI) == 4
    assert timeutil.working_days_between(monday, date(2026, 3, 9), MON_FRI) == 5
    assert timeutil.working_days_between(monday, date(2026, 3, 30), MON_FRI) == 20
    assert timeutil.working_days_between(date(2026, 3, 9), monday, MON_FRI) == -5


def test_working_days_between_matches_add_working_days():
    start = date(2026, 3, 4)
    for n in range(0, 30):
        end = timeutil.add_working_days(start, n, MON_FRI)
        assert timeutil.working_days_between(start, end, MON_FRI) == n


def test_next_working_day_and_is_working_day():
    saturday = date(2026, 3, 7)
    assert not timeutil.is_working_day(saturday, MON_FRI)
    assert timeutil.next_working_day(saturday, MON_FRI) == date(2026, 3, 9)
    assert timeutil.next_working_day(date(2026, 3, 9), MON_FRI) == date(2026, 3, 9)


def test_weeks():
    assert timeutil.iso_week(date(2026, 1, 1)) == "2026-W01"
    assert timeutil.iso_week(date(2027, 1, 1)) == "2026-W53"
    wednesday = date(2026, 3, 4)
    assert timeutil.start_of_week(wednesday) == date(2026, 3, 2)
    assert timeutil.start_of_week(wednesday, week_start=6) == date(2026, 3, 1)
