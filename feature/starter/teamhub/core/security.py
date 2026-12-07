"""Passwords, API tokens, sessions and CSRF.

Passwords are hashed with PBKDF2-HMAC-SHA256 and stored as
``pbkdf2_sha256$<iterations>$<salt>$<hash>``. API tokens are random strings
shown to the user once; only their SHA-256 digest is stored.

Authentication:

* API requests (``/api/...``) authenticate with ``Authorization: Bearer
  <token>``. The browser UI may also call the API with its session cookie,
  but state-changing session calls must carry ``X-Requested-With`` (which a
  cross-site form cannot set).
* HTML pages use the Flask session cookie and a per-session CSRF token for
  form posts.

How users and tokens are looked up is owned by the accounts module, which
installs loaders with ``set_user_loaders``.
"""

import base64
import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any
from urllib.parse import urlsplit

from flask import Flask, abort, current_app, g, has_app_context, redirect, request, session, url_for

from teamhub.core.errors import Unauthorized

ALGORITHM = "pbkdf2_sha256"
DEFAULT_ITERATIONS = 600_000
SALT_BYTES = 16
TOKEN_PREFIX = "th_"
CSRF_SESSION_KEY = "_csrf_token"
CSRF_FORM_FIELD = "csrf_token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
EXTENSION_KEY = "teamhub.security"


# --------------------------------------------------------------------------
# Passwords
# --------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4))


def _configured_iterations() -> int:
    if has_app_context():
        return int(current_app.config.get("PASSWORD_HASH_ITERATIONS", DEFAULT_ITERATIONS))
    return DEFAULT_ITERATIONS


def hash_password(password: str, *, iterations: int | None = None, salt: bytes | None = None) -> str:
    iterations = iterations or _configured_iterations()
    salt = salt or secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{ALGORITHM}${iterations}${_b64(salt)}${_b64(digest)}"


def _split_hash(encoded: str) -> tuple[int, bytes, bytes] | None:
    try:
        algorithm, iterations, salt, digest = encoded.split("$")
        if algorithm != ALGORITHM:
            return None
        return int(iterations), _unb64(salt), _unb64(digest)
    except (ValueError, TypeError):
        return None


def verify_password(password: str, encoded: str) -> bool:
    parts = _split_hash(encoded or "")
    if parts is None:
        return False
    iterations, salt, expected = parts
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def needs_rehash(encoded: str) -> bool:
    """True when the stored hash uses fewer iterations than currently configured."""
    parts = _split_hash(encoded or "")
    return parts is None or parts[0] < _configured_iterations()


# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------


def generate_api_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def generate_secret(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def token_hint(raw: str) -> str:
    """Short, non-secret prefix used to recognise a token in listings."""
    return raw[: len(TOKEN_PREFIX) + 6]


# --------------------------------------------------------------------------
# Current user
# --------------------------------------------------------------------------


@dataclass
class UserLoaders:
    by_id: Callable[[int], Any | None]
    by_token: Callable[[str], Any | None]


def set_user_loaders(app: Flask, *, by_id: Callable[[int], Any | None], by_token: Callable[[str], Any | None]) -> None:
    app.extensions[EXTENSION_KEY] = UserLoaders(by_id=by_id, by_token=by_token)


def _loaders() -> UserLoaders | None:
    return current_app.extensions.get(EXTENSION_KEY)


def bearer_token() -> str | None:
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def _load_request_user() -> None:
    g.current_user = None
    g.auth_method = None
    loaders = _loaders()
    if loaders is None:
        return
    is_api = request.path.startswith("/api/")
    if is_api and "Authorization" in request.headers:
        raw = bearer_token()
        user = loaders.by_token(raw) if raw else None
        if user is not None and getattr(user, "is_active", True):
            g.current_user = user
            g.auth_method = "token"
        return
    user_id = session.get("user_id")
    if user_id is None:
        return
    if is_api and request.method not in SAFE_METHODS and not request.headers.get("X-Requested-With"):
        return
    user = loaders.by_id(user_id)
    if user is None or not getattr(user, "is_active", True):
        session.pop("user_id", None)
        return
    g.current_user = user
    g.auth_method = "session"


def current_user() -> Any | None:
    return g.get("current_user")


def require_user() -> Any:
    user = current_user()
    if user is None:
        raise Unauthorized()
    return user


def login_user(user: Any) -> None:
    session.clear()
    session["user_id"] = user.id
    session.permanent = True
    g.current_user = user
    g.auth_method = "session"


def logout_user() -> None:
    session.clear()
    g.current_user = None
    g.auth_method = None


def api_auth_required(view: Callable) -> Callable:
    """Reject API requests without an authenticated user (401)."""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        require_user()
        return view(*args, **kwargs)

    return wrapper


def login_required(view: Callable) -> Callable:
    """Redirect anonymous visitors of HTML pages to the login page."""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if current_user() is None:
            return redirect(url_for(current_app.config["LOGIN_VIEW"], next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapper


def is_safe_redirect(target: str | None) -> bool:
    """Only allow relative, same-site redirect targets."""
    if not target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//")


# --------------------------------------------------------------------------
# CSRF
# --------------------------------------------------------------------------


def csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = generate_secret(24)
        session[CSRF_SESSION_KEY] = token
    return token


def _check_csrf() -> None:
    if not current_app.config.get("CSRF_ENABLED", True):
        return
    if request.method in SAFE_METHODS or request.path.startswith("/api/"):
        return
    if request.endpoint == "static":
        return
    expected = session.get(CSRF_SESSION_KEY)
    submitted = request.form.get(CSRF_FORM_FIELD) or request.headers.get("X-CSRF-Token")
    if not expected or not submitted or not hmac.compare_digest(expected, submitted):
        abort(400, description="The form has expired. Please reload the page and try again.")


def init_app(app: Flask) -> None:
    app.before_request(_load_request_user)
    app.before_request(_check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["current_user"] = current_user
