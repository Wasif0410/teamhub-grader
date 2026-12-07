from datetime import date

import pytest

from teamhub.core.errors import ValidationError
from teamhub.core.validation import Validator, field_errors, normalize_email


def test_string_rules():
    v = Validator({"name": "  Ada  ", "empty": "   ", "long": "x" * 11, "num": 5})
    assert v.string("name", required=True) == "Ada"
    assert v.string("empty") is None
    assert v.string("long", max_length=10) == "x" * 11
    assert v.string("num") is None
    assert v.string("missing", required=True) is None
    assert v.errors == {
        "long": "must be at most 10 characters",
        "num": "must be a string",
        "missing": "is required",
    }


def test_required_empty_string_is_reported():
    v = Validator({"name": ""})
    v.string("name", required=True)
    assert v.errors == {"name": "is required"}


def test_check_raises_with_all_field_errors():
    v = Validator({"email": "nope", "role": "king"})
    v.email("email", required=True)
    v.choice("role", ["admin", "member"], required=True)
    with pytest.raises(ValidationError) as excinfo:
        v.check()
    error = excinfo.value
    assert error.status_code == 422
    assert field_errors(error) == {
        "email": "must be a valid email address",
        "role": "must be one of: admin, member",
    }


def test_email_is_normalized():
    v = Validator({"email": "  Ada@Example.COM "})
    assert v.email("email") == "ada@example.com"
    assert normalize_email(" X@Y.Z ") == "x@y.z"


def test_integer_and_boolean():
    v = Validator({"a": "12", "b": True, "c": 3.5, "d": "on", "e": "maybe", "f": 0})
    assert v.integer("a") == 12
    assert v.integer("b") is None
    assert v.integer("c") is None
    assert v.boolean("d") is True
    assert v.boolean("e") is None
    assert v.integer("f", min_value=1) == 0
    assert set(v.errors) == {"b", "c", "e", "f"}


def test_dates_timezones_and_weekdays():
    v = Validator(
        {
            "due": "2026-03-10",
            "bad": "10/03/2026",
            "tz": "Europe/Paris",
            "badtz": "Europe/Atlantis",
            "week": "sun",
            "blank": "",
        }
    )
    assert v.date("due") == date(2026, 3, 10)
    assert v.date("bad") is None
    assert v.date("blank") is None
    assert v.timezone("tz") == "Europe/Paris"
    assert v.timezone("badtz") is None
    assert v.weekday("week") == 6
    assert set(v.errors) == {"bad", "badtz"}


def test_lists_and_working_days():
    v = Validator(
        {"labels": ["a", " b ", ""], "ids": [3, 1, 3], "bad_ids": [1, "2"], "days": ["mon", "fri"], "no_days": []}
    )
    assert v.string_list("labels") == ["a", "b"]
    assert v.integer_list("ids") == [3, 1]
    assert v.integer_list("bad_ids") is None
    assert v.working_days("days") == (0, 4)
    assert v.working_days("no_days") is None
    assert set(v.errors) == {"bad_ids", "no_days"}


def test_reject_unknown_fields():
    v = Validator({"name": "x", "colour": "red"})
    v.reject_unknown(["name"])
    assert v.errors == {"colour": "is not a recognised field"}
