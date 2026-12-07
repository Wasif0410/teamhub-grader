"""Cursor (keyset) pagination for list endpoints.

List endpoints accept ``?limit=`` (default 25, max 100) and ``?cursor=`` and
respond with ``{"data": [...], "next_cursor": "<opaque>" | null}``.

A cursor is the URL-safe base64 encoding of the sort key of the last item on
the page. Sort keys must be unique, which in practice means the last key is
always the primary key::

    page = paginate(
        select(Membership).where(Membership.workspace_id == ws.id),
        keys=[SortKey(Membership.created_at, "created_at"), SortKey(Membership.id, "id")],
        limit=limit,
        cursor=cursor,
    )
    return page.to_response(serialize_member)
"""

import base64
import binascii
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from flask import request
from sqlalchemy import Select, and_, or_
from sqlalchemy.sql.elements import ColumnElement

from teamhub.core import timeutil
from teamhub.core.db import session
from teamhub.core.errors import ValidationError

DEFAULT_LIMIT = 25
MAX_LIMIT = 100


@dataclass(frozen=True)
class SortKey:
    """A column used for ordering and the attribute holding its value."""

    column: ColumnElement
    attr: str


@dataclass
class Page:
    items: list[Any]
    next_cursor: str | None

    def to_response(self, serialize: Callable[[Any], dict]) -> dict[str, Any]:
        return {"data": [serialize(item) for item in self.items], "next_cursor": self.next_cursor}


def _dump(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"dt": timeutil.isoformat(value)}
    if isinstance(value, date):
        return {"d": value.isoformat()}
    return value


def _load(value: Any) -> Any:
    if isinstance(value, dict):
        if "dt" in value:
            return timeutil.parse_datetime(value["dt"])
        if "d" in value:
            return date.fromisoformat(value["d"])
        raise ValueError("unknown cursor value")
    return value


def encode_cursor(values: Sequence[Any]) -> str:
    raw = json.dumps([_dump(v) for v in values], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, expected_length: int | None = None) -> list[Any]:
    """Decode a cursor produced by ``encode_cursor``; raises ``ValidationError``."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if not isinstance(values, list):
            raise ValueError("cursor must decode to a list")
        decoded = [_load(v) for v in values]
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
        raise ValidationError.for_field("cursor", "is not a valid cursor") from None
    if expected_length is not None and len(decoded) != expected_length:
        raise ValidationError.for_field("cursor", "is not a valid cursor")
    return decoded


def parse_limit(value: Any, default: int = DEFAULT_LIMIT, maximum: int = MAX_LIMIT) -> int:
    if value is None or value == "":
        return default
    try:
        limit = int(value)
    except (TypeError, ValueError):
        raise ValidationError.for_field("limit", "must be an integer") from None
    if limit < 1:
        raise ValidationError.for_field("limit", "must be at least 1")
    return min(limit, maximum)


def request_page_args() -> tuple[int, str | None]:
    """Read ``limit`` and ``cursor`` from the query string."""
    cursor = request.args.get("cursor") or None
    return parse_limit(request.args.get("limit")), cursor


def _after(keys: Sequence[SortKey], values: Sequence[Any], descending: bool) -> ColumnElement:
    clauses = []
    for index, key in enumerate(keys):
        equal_prefix = [keys[i].column == values[i] for i in range(index)]
        step = key.column < values[index] if descending else key.column > values[index]
        clauses.append(and_(*equal_prefix, step))
    return or_(*clauses)


def paginate(
    query: Select,
    *,
    keys: Sequence[SortKey],
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    descending: bool = False,
) -> Page:
    """Run ``query`` ordered by ``keys`` and return one page of results."""
    if not keys:
        raise ValueError("at least one sort key is required")
    if cursor:
        values = decode_cursor(cursor, expected_length=len(keys))
        query = query.where(_after(keys, values, descending))
    order = [k.column.desc() if descending else k.column.asc() for k in keys]
    rows = list(session.scalars(query.order_by(*order).limit(limit + 1)))
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = None
    if has_more and items:
        last = items[-1]
        next_cursor = encode_cursor([getattr(last, k.attr) for k in keys])
    return Page(items=items, next_cursor=next_cursor)


def paginate_request(query: Select, *, keys: Sequence[SortKey], descending: bool = False) -> Page:
    """``paginate`` using ``limit``/``cursor`` from the current request."""
    limit, cursor = request_page_args()
    return paginate(query, keys=keys, limit=limit, cursor=cursor, descending=descending)
