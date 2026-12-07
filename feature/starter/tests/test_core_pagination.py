from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from teamhub.core import pagination
from teamhub.core.errors import ValidationError
from teamhub.core.pagination import SortKey
from teamhub.modules.accounts.models import User
from tests.factories import make_user


def test_cursor_round_trip_preserves_types():
    values = [datetime(2026, 3, 2, 9, 0, tzinfo=UTC), date(2026, 3, 2), 42, "WEB-7", None]
    cursor = pagination.encode_cursor(values)
    assert "=" not in cursor
    assert pagination.decode_cursor(cursor) == values


@pytest.mark.parametrize("cursor", ["not-base64!!", "e30", pagination.encode_cursor([{"x": 1}])])
def test_invalid_cursor_is_a_validation_error(cursor):
    with pytest.raises(ValidationError) as excinfo:
        pagination.decode_cursor(cursor)
    assert excinfo.value.details == {"fields": {"cursor": "is not a valid cursor"}}


def test_cursor_length_must_match_sort_keys():
    with pytest.raises(ValidationError):
        pagination.decode_cursor(pagination.encode_cursor([1, 2]), expected_length=1)


@pytest.mark.parametrize(("raw", "expected"), [(None, 25), ("", 25), ("10", 10), ("500", 100), (7, 7)])
def test_parse_limit(raw, expected):
    assert pagination.parse_limit(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-3", "ten"])
def test_parse_limit_rejects_bad_values(raw):
    with pytest.raises(ValidationError):
        pagination.parse_limit(raw)


def test_paginate_walks_all_rows_without_duplicates(ctx):
    created = [make_user(name=f"Pager {i}") for i in range(7)]
    query = select(User).where(User.name.like("Pager %"))
    keys = [SortKey(User.id, "id")]

    seen = []
    cursor = None
    pages = 0
    while True:
        page = pagination.paginate(query, keys=keys, limit=3, cursor=cursor)
        seen.extend(user.id for user in page.items)
        pages += 1
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert seen == [u.id for u in created]
    assert pages == 3


def test_paginate_descending_with_composite_key(ctx, frozen_clock):
    users = []
    for i in range(5):
        users.append(make_user(name=f"Desc {i}"))
        if i % 2:
            frozen_clock.advance(minutes=1)
    query = select(User).where(User.name.like("Desc %"))
    keys = [SortKey(User.created_at, "created_at"), SortKey(User.id, "id")]
    first = pagination.paginate(query, keys=keys, limit=2, descending=True)
    second = pagination.paginate(query, keys=keys, limit=2, cursor=first.next_cursor, descending=True)
    third = pagination.paginate(query, keys=keys, limit=2, cursor=second.next_cursor, descending=True)
    ordered = [u.id for u in first.items + second.items + third.items]
    expected = [u.id for u in sorted(users, key=lambda u: (u.created_at, u.id), reverse=True)]
    assert ordered == expected
    assert third.next_cursor is None


def test_page_to_response():
    page = pagination.Page(items=[1, 2], next_cursor="abc")
    assert page.to_response(lambda n: {"n": n}) == {"data": [{"n": 1}, {"n": 2}], "next_cursor": "abc"}
