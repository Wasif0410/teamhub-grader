"""Account business logic: signup, authentication, API tokens and profiles."""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from flask import current_app
from sqlalchemy import Select, func, select

from teamhub.core import clock, i18n, security
from teamhub.core.db import session
from teamhub.core.errors import Conflict, NotFound, Unauthorized, ValidationError
from teamhub.core.validation import Validator, normalize_email

from .models import ApiToken, User

NAME_MAX_LENGTH = 120
HANDLE_MIN_LENGTH = 2
HANDLE_MAX_LENGTH = 32
TOKEN_NAME_MAX_LENGTH = 80
DEFAULT_TOKEN_NAME = "API token"

_HANDLE_STRIP_RE = re.compile(r"[^\w-]+")
_HANDLE_VALID_RE = re.compile(r"^[\w-]+$")


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------


def get_user(user_id: int) -> User | None:
    return session.get(User, user_id)


def get_active_user(user_id: int) -> User | None:
    user = session.get(User, user_id)
    return user if user is not None and user.is_active else None


def require_user_by_id(user_id: int) -> User:
    user = get_user(user_id)
    if user is None:
        raise NotFound("User not found.")
    return user


def find_user_by_email(email: str) -> User | None:
    return session.scalar(select(User).where(User.email == normalize_email(email)))


def find_user_by_handle(handle: str) -> User | None:
    return session.scalar(select(User).where(User.handle == normalize_handle(handle)))


def users_by_ids(user_ids: Iterable[int]) -> dict[int, User]:
    ids = set(user_ids)
    if not ids:
        return {}
    return {user.id: user for user in session.scalars(select(User).where(User.id.in_(ids)))}


# --------------------------------------------------------------------------
# Handles
# --------------------------------------------------------------------------


def normalize_handle(value: str) -> str:
    """Lowercase, NFKC-normalized handle without a leading ``@``."""
    value = unicodedata.normalize("NFKC", value).strip().lstrip("@")
    return value.lower()


def _handle_seed(name: str, email: str) -> str:
    base = normalize_handle(name).replace(" ", ".")
    base = _HANDLE_STRIP_RE.sub("", base.split(".")[0])
    if len(base) < HANDLE_MIN_LENGTH:
        base = _HANDLE_STRIP_RE.sub("", normalize_handle(email.split("@")[0]))
    if len(base) < HANDLE_MIN_LENGTH:
        base = "user"
    return base[: HANDLE_MAX_LENGTH - 4]


def handle_taken(handle: str, *, exclude_user_id: int | None = None) -> bool:
    query = select(func.count()).select_from(User).where(User.handle == handle)
    if exclude_user_id is not None:
        query = query.where(User.id != exclude_user_id)
    return bool(session.scalar(query))


def generate_handle(name: str, email: str) -> str:
    """A unique handle derived from the user's first name or email."""
    base = _handle_seed(name, email)
    candidate = base
    suffix = 1
    while handle_taken(candidate):
        suffix += 1
        candidate = f"{base}{suffix}"
    return candidate


def validate_handle(value: str) -> str:
    handle = normalize_handle(value)
    if not (HANDLE_MIN_LENGTH <= len(handle) <= HANDLE_MAX_LENGTH):
        raise ValidationError.for_field(
            "handle", f"must be between {HANDLE_MIN_LENGTH} and {HANDLE_MAX_LENGTH} characters"
        )
    if not _HANDLE_VALID_RE.match(handle):
        raise ValidationError.for_field("handle", "may only contain letters, digits, '_' and '-'")
    return handle


# --------------------------------------------------------------------------
# Signup and authentication
# --------------------------------------------------------------------------


def _min_password_length() -> int:
    return int(current_app.config.get("PASSWORD_MIN_LENGTH", 8))


def _validate_password(v: Validator, field: str, value: Any) -> str | None:
    if value is None or value == "":
        v.add_error(field, "is required")
        return None
    if not isinstance(value, str):
        v.add_error(field, "must be a string")
        return None
    if len(value) < _min_password_length():
        v.add_error(field, f"must be at least {_min_password_length()} characters")
        return None
    return value


def signup(
    *,
    email: Any,
    name: Any,
    password: Any,
    locale: Any = None,
    timezone: Any = None,
) -> User:
    """Create an account. Raises ``Conflict`` if the email is already registered."""
    v = Validator({"email": email, "name": name, "locale": locale, "timezone": timezone})
    email = v.email("email", required=True)
    name = v.string("name", required=True, max_length=NAME_MAX_LENGTH)
    locale = v.choice("locale", i18n.SUPPORTED_LOCALES)
    timezone = v.timezone("timezone")
    password = _validate_password(v, "password", password)
    v.check()

    if find_user_by_email(email) is not None:
        raise Conflict(
            "An account with this email address already exists.",
            details={"fields": {"email": "is already registered"}},
        )

    user = User(
        email=email,
        name=name,
        handle=generate_handle(name, email),
        password_hash=security.hash_password(password),
        locale=locale,
        timezone=timezone,
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def authenticate(email: Any, password: Any) -> User:
    """Return the user for valid credentials or raise ``Unauthorized``."""
    invalid = Unauthorized("Invalid email or password.", code="invalid_credentials")
    if not isinstance(email, str) or not isinstance(password, str) or not email or not password:
        raise invalid
    user = find_user_by_email(email)
    if user is None:
        # Spend comparable time so response timing does not reveal registered emails.
        security.hash_password(password)
        raise invalid
    if not user.is_active or not security.verify_password(password, user.password_hash):
        raise invalid
    if security.needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(password)
    user.last_login_at = clock.now()
    session.flush()
    return user


# --------------------------------------------------------------------------
# API tokens
# --------------------------------------------------------------------------


def create_api_token(user: User, name: Any = None) -> tuple[ApiToken, str]:
    """Issue a new token. The raw value is returned once and never stored."""
    v = Validator({"name": name})
    token_name = v.string("name", max_length=TOKEN_NAME_MAX_LENGTH) or DEFAULT_TOKEN_NAME
    v.check()
    raw = security.generate_api_token()
    token = ApiToken(
        user_id=user.id,
        name=token_name,
        token_hash=security.hash_token(raw),
        prefix=security.token_hint(raw),
    )
    session.add(token)
    session.flush()
    return token, raw


def issue_token_for_credentials(email: Any, password: Any, name: Any = None) -> tuple[ApiToken, str]:
    user = authenticate(email, password)
    return create_api_token(user, name)


def api_tokens_query(user: User, *, include_revoked: bool = False) -> Select:
    query = select(ApiToken).where(ApiToken.user_id == user.id)
    if not include_revoked:
        query = query.where(ApiToken.revoked_at.is_(None))
    return query


def list_api_tokens(user: User) -> list[ApiToken]:
    return list(session.scalars(api_tokens_query(user).order_by(ApiToken.id.desc())))


def revoke_api_token(user: User, token_id: int) -> ApiToken:
    token = session.get(ApiToken, token_id)
    if token is None or token.user_id != user.id:
        raise NotFound("API token not found.")
    if token.revoked_at is None:
        token.revoked_at = clock.now()
        session.flush()
    return token


def user_for_api_token(raw: str) -> User | None:
    """Resolve a raw bearer token to its active user, recording usage."""
    token = session.scalar(select(ApiToken).where(ApiToken.token_hash == security.hash_token(raw)))
    if token is None or token.revoked_at is not None:
        return None
    user = token.user
    if not user.is_active:
        return None
    now = clock.now()
    interval = current_app.config.get("API_TOKEN_TOUCH_INTERVAL")
    if token.last_used_at is None or interval is None or now - token.last_used_at >= interval:
        token.last_used_at = now
    return user


# --------------------------------------------------------------------------
# Profile
# --------------------------------------------------------------------------


PROFILE_FIELDS = ("name", "handle", "locale", "timezone")


def update_profile(user: User, data: Mapping[str, Any]) -> User:
    """Update the editable profile fields present in ``data``."""
    v = Validator(data)
    v.reject_unknown(PROFILE_FIELDS)
    changes: dict[str, Any] = {}
    if v.has("name"):
        changes["name"] = v.string("name", required=True, max_length=NAME_MAX_LENGTH)
    if v.has("locale"):
        changes["locale"] = v.choice("locale", i18n.SUPPORTED_LOCALES)
    if v.has("timezone"):
        changes["timezone"] = v.timezone("timezone")
    handle = v.string("handle", required=True) if v.has("handle") else None
    v.check()

    if handle is not None:
        handle = validate_handle(handle)
        if handle != user.handle and handle_taken(handle, exclude_user_id=user.id):
            raise Conflict("This handle is already taken.", details={"fields": {"handle": "is already taken"}})
        changes["handle"] = handle

    for field, value in changes.items():
        setattr(user, field, value)
    session.flush()
    return user


def change_password(user: User, current_password: Any, new_password: Any) -> None:
    if not isinstance(current_password, str) or not security.verify_password(current_password, user.password_hash):
        raise ValidationError.for_field("current_password", "is incorrect")
    v = Validator({})
    new_password = _validate_password(v, "new_password", new_password)
    v.check()
    user.password_hash = security.hash_password(new_password)
    session.flush()


def deactivate_user(user: User) -> None:
    """Disable sign-in and revoke all tokens. Data authored by the user is kept."""
    user.is_active = False
    now = clock.now()
    for token in user.tokens:
        if token.revoked_at is None:
            token.revoked_at = now
    session.flush()
