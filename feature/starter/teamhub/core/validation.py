"""Small input-validation helpers.

``Validator`` reads typed values out of a mapping (a JSON body or form data)
and collects one message per invalid field. ``check()`` raises a single
``ValidationError`` carrying all of them in ``details["fields"]``::

    v = Validator(data)
    name = v.string("name", required=True, max_length=80)
    timezone = v.timezone("timezone")
    v.check()

Only keys that are present are read for partial updates; use ``v.has()``.
"""

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from flask import request

from teamhub.core import timeutil
from teamhub.core.errors import ValidationError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_MAX_LENGTH = 254

_MISSING = object()


def json_body() -> dict[str, Any]:
    """The request body as a JSON object; empty bodies become ``{}``."""
    if not request.data:
        return {}
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    return data


def form_data() -> dict[str, Any]:
    """Form fields as a plain dict; repeated fields become lists."""
    result: dict[str, Any] = {}
    for key in request.form:
        values = request.form.getlist(key)
        result[key] = values if len(values) > 1 else values[0]
    return result


def normalize_email(value: str) -> str:
    return value.strip().lower()


def is_valid_email(value: str) -> bool:
    return len(value) <= EMAIL_MAX_LENGTH and bool(EMAIL_RE.match(value))


def clean_text(value: str) -> str:
    """NFC-normalize and strip surrounding whitespace."""
    return unicodedata.normalize("NFC", value).strip()


class Validator:
    def __init__(self, data: Mapping[str, Any] | None) -> None:
        self.data: Mapping[str, Any] = data or {}
        self.errors: dict[str, str] = {}

    # -- bookkeeping ---------------------------------------------------------

    def has(self, name: str) -> bool:
        return name in self.data

    def add_error(self, name: str, message: str) -> None:
        self.errors.setdefault(name, message)

    @property
    def ok(self) -> bool:
        return not self.errors

    def check(self) -> None:
        if self.errors:
            raise ValidationError.for_fields(self.errors)

    def reject_unknown(self, allowed: Iterable[str]) -> None:
        allowed = set(allowed)
        for name in self.data:
            if name not in allowed:
                self.add_error(name, "is not a recognised field")

    def _raw(self, name: str, required: bool) -> Any:
        value = self.data.get(name, _MISSING)
        if value is _MISSING or value is None:
            if required:
                self.add_error(name, "is required")
            return _MISSING
        return value

    # -- scalar fields -------------------------------------------------------

    def string(
        self,
        name: str,
        *,
        required: bool = False,
        default: str | None = None,
        min_length: int | None = None,
        max_length: int | None = None,
        strip: bool = True,
    ) -> str | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return default
        if not isinstance(value, str):
            self.add_error(name, "must be a string")
            return default
        value = clean_text(value) if strip else value
        if value == "":
            if required:
                self.add_error(name, "is required")
            return default
        if min_length is not None and len(value) < min_length:
            self.add_error(name, f"must be at least {min_length} characters")
        elif max_length is not None and len(value) > max_length:
            self.add_error(name, f"must be at most {max_length} characters")
        return value

    def email(self, name: str, *, required: bool = False) -> str | None:
        value = self.string(name, required=required, max_length=EMAIL_MAX_LENGTH)
        if value is None:
            return None
        value = normalize_email(value)
        if not is_valid_email(value):
            self.add_error(name, "must be a valid email address")
        return value

    def integer(
        self,
        name: str,
        *,
        required: bool = False,
        default: int | None = None,
        min_value: int | None = None,
        max_value: int | None = None,
    ) -> int | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return default
        if isinstance(value, bool):
            self.add_error(name, "must be an integer")
            return default
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            value = int(value.strip())
        if not isinstance(value, int):
            self.add_error(name, "must be an integer")
            return default
        if min_value is not None and value < min_value:
            self.add_error(name, f"must be at least {min_value}")
        elif max_value is not None and value > max_value:
            self.add_error(name, f"must be at most {max_value}")
        return value

    def boolean(self, name: str, *, required: bool = False, default: bool | None = None) -> bool | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "1", "on", "yes"):
            return True
        if isinstance(value, str) and value.lower() in ("false", "0", "off", "no"):
            return False
        self.add_error(name, "must be a boolean")
        return default

    def choice(
        self,
        name: str,
        choices: Iterable[str],
        *,
        required: bool = False,
        default: str | None = None,
    ) -> str | None:
        choices = tuple(choices)
        value = self.string(name, required=required)
        if value is None:
            return default
        if value not in choices:
            self.add_error(name, "must be one of: " + ", ".join(choices))
            return default
        return value

    def date(self, name: str, *, required: bool = False, default: dt.date | None = None) -> dt.date | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return default
        if isinstance(value, str) and value.strip() == "" and not required:
            return default
        try:
            return timeutil.parse_date(value)
        except ValueError:
            self.add_error(name, "must be a date in YYYY-MM-DD format")
            return default

    def timezone(self, name: str, *, required: bool = False, default: str | None = None) -> str | None:
        value = self.string(name, required=required, max_length=64)
        if value is None:
            return default
        if not timeutil.is_valid_timezone(value):
            self.add_error(name, "must be a valid IANA timezone such as Europe/Paris")
            return default
        return value

    def weekday(self, name: str, *, required: bool = False, default: int | None = None) -> int | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return default
        try:
            return timeutil.parse_weekday(value)
        except ValueError:
            self.add_error(name, "must be a weekday (mon-sun or 0-6)")
            return default

    # -- collections ---------------------------------------------------------

    def string_list(self, name: str, *, required: bool = False, max_items: int | None = None) -> list[str] | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return None
        if isinstance(value, str):
            value = [part for part in value.split(",")]
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            self.add_error(name, "must be a list of strings")
            return None
        items = [clean_text(item) for item in value if item.strip()]
        if max_items is not None and len(items) > max_items:
            self.add_error(name, f"must contain at most {max_items} items")
        return items

    def integer_list(self, name: str, *, required: bool = False) -> list[int] | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return None
        if not isinstance(value, list) or not all(
            isinstance(item, int) and not isinstance(item, bool) for item in value
        ):
            self.add_error(name, "must be a list of integers")
            return None
        return list(dict.fromkeys(value))

    def working_days(self, name: str, *, required: bool = False) -> tuple[int, ...] | None:
        value = self._raw(name, required)
        if value is _MISSING:
            return None
        try:
            if not isinstance(value, (str, list, tuple)):
                raise ValueError(name)
            return timeutil.parse_working_days(value)
        except ValueError:
            self.add_error(name, "must be a non-empty list of weekdays (mon-sun)")
            return None


def field_errors(error: Exception) -> dict[str, str]:
    """Per-field messages carried by a ``ValidationError``/``Conflict`` (for forms)."""
    details = getattr(error, "details", None) or {}
    fields = details.get("fields")
    return dict(fields) if isinstance(fields, dict) else {}
