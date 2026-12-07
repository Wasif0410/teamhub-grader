"""Accounts JSON API: signup, token issuance and the current user's profile."""

from flask import Blueprint

from teamhub.core.pagination import SortKey, paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.core.validation import json_body

from . import serializers, service
from .models import ApiToken

bp = Blueprint("accounts_api", __name__, url_prefix="/api/v1")


@bp.post("/auth/signup")
def signup():
    data = json_body()
    user = service.signup(
        email=data.get("email"),
        name=data.get("name"),
        password=data.get("password"),
        locale=data.get("locale"),
        timezone=data.get("timezone"),
    )
    token, raw = service.create_api_token(user, data.get("token_name"))
    return {"user": serializers.user_profile(user), "token": raw}, 201


@bp.post("/auth/tokens")
def create_token():
    data = json_body()
    token, raw = service.issue_token_for_credentials(data.get("email"), data.get("password"), data.get("name"))
    return {"token": raw, "api_token": serializers.api_token(token)}, 201


@bp.get("/auth/tokens")
@api_auth_required
def list_tokens():
    page = paginate_request(
        service.api_tokens_query(current_user()),
        keys=[SortKey(ApiToken.id, "id")],
        descending=True,
    )
    return page.to_response(serializers.api_token)


@bp.delete("/auth/tokens/<int:token_id>")
@api_auth_required
def revoke_token(token_id: int):
    service.revoke_api_token(current_user(), token_id)
    return "", 204


@bp.get("/me")
@api_auth_required
def get_me():
    return serializers.user_profile(current_user())


@bp.patch("/me")
@api_auth_required
def update_me():
    user = service.update_profile(current_user(), json_body())
    return serializers.user_profile(user)


@bp.post("/me/password")
@api_auth_required
def change_password():
    data = json_body()
    service.change_password(current_user(), data.get("current_password"), data.get("new_password"))
    return "", 204
