"""JSON representations of account resources."""

from typing import Any

from teamhub.core.timeutil import isoformat

from .models import ApiToken, User


def user_summary(user: User) -> dict[str, Any]:
    """Compact representation embedded in other resources."""
    return {"id": user.id, "name": user.name, "handle": user.handle, "email": user.email}


def user_profile(user: User) -> dict[str, Any]:
    return {
        **user_summary(user),
        "locale": user.locale,
        "timezone": user.timezone,
        "created_at": isoformat(user.created_at),
        "last_login_at": isoformat(user.last_login_at),
    }


def api_token(token: ApiToken) -> dict[str, Any]:
    return {
        "id": token.id,
        "name": token.name,
        "prefix": token.prefix,
        "created_at": isoformat(token.created_at),
        "last_used_at": isoformat(token.last_used_at),
        "revoked_at": isoformat(token.revoked_at),
    }
