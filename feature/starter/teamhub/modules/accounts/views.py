"""HTML pages for signing in, signing up and managing the account."""

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from teamhub.core import i18n, timeutil
from teamhub.core.errors import APIError
from teamhub.core.security import current_user, is_safe_redirect, login_required, login_user, logout_user
from teamhub.core.validation import field_errors, form_data

from . import service

bp = Blueprint("accounts", __name__, template_folder="templates")


def _next_url(default: str = "/") -> str:
    target = request.values.get("next")
    return target if is_safe_redirect(target) else default


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user() is not None:
        return redirect(_next_url())
    email = ""
    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        try:
            user = service.authenticate(email, request.form.get("password", ""))
        except APIError:
            error = i18n.t("auth.invalid_credentials")
        else:
            login_user(user)
            i18n.set_locale(user.locale)
            return redirect(_next_url())
    status = 401 if error else 200
    return render_template("accounts/login.html", email=email, error=error, next=_next_url("")), status


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user() is not None:
        return redirect(_next_url())
    values = {"email": request.args.get("email", ""), "name": "", "timezone": ""}
    errors: dict[str, str] = {}
    if request.method == "POST":
        values = form_data()
        timezone = values.get("timezone") or None
        if timezone and not timeutil.is_valid_timezone(timezone):
            timezone = None
        try:
            user = service.signup(
                email=values.get("email"),
                name=values.get("name"),
                password=values.get("password"),
                locale=i18n.get_locale(),
                timezone=timezone,
            )
        except APIError as exc:
            errors = field_errors(exc) or {"form": exc.message}
        else:
            login_user(user)
            flash(i18n.t("auth.welcome", name=user.name), "success")
            return redirect(_next_url(url_for("workspaces.index")))
    status = 422 if errors else 200
    return (
        render_template("accounts/signup.html", values=values, errors=errors, next=_next_url("")),
        status,
    )


@bp.post("/logout")
def logout():
    logout_user()
    flash(i18n.t("auth.signed_out"), "info")
    return redirect(url_for("accounts.login"))


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    user = current_user()
    errors: dict[str, str] = {}
    if request.method == "POST":
        data = form_data()
        changes = {key: data.get(key) or None for key in ("name", "handle", "locale", "timezone")}
        try:
            service.update_profile(user, changes)
        except APIError as exc:
            errors = field_errors(exc) or {"form": exc.message}
        else:
            i18n.set_locale(user.locale)
            flash(i18n.t("account.saved"), "success")
            return redirect(url_for("accounts.account"))
    return _render_account(errors=errors)


@bp.post("/account/password")
@login_required
def change_password():
    try:
        service.change_password(current_user(), request.form.get("current_password"), request.form.get("new_password"))
    except APIError as exc:
        return _render_account(password_errors=field_errors(exc) or {"form": exc.message})
    flash(i18n.t("account.password_changed"), "success")
    return redirect(url_for("accounts.account"))


@bp.post("/account/tokens")
@login_required
def create_token():
    try:
        token, raw = service.create_api_token(current_user(), request.form.get("name"))
    except APIError as exc:
        flash(exc.message, "error")
        return redirect(url_for("accounts.account"))
    # Shown once on the next page load, then discarded.
    session["new_api_token"] = raw
    flash(i18n.t("account.token_created", name=token.name), "success")
    return redirect(url_for("accounts.account") + "#tokens")


@bp.post("/account/tokens/<int:token_id>/revoke")
@login_required
def revoke_token(token_id: int):
    try:
        token = service.revoke_api_token(current_user(), token_id)
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("account.token_revoked", name=token.name), "info")
    return redirect(url_for("accounts.account") + "#tokens")


def _render_account(errors: dict | None = None, password_errors: dict | None = None):
    user = current_user()
    tokens = service.list_api_tokens(user)
    new_token = session.pop("new_api_token", None)
    status = 422 if (errors or password_errors) else 200
    return (
        render_template(
            "accounts/account.html",
            user=user,
            tokens=tokens,
            new_token=new_token,
            errors=errors or {},
            password_errors=password_errors or {},
            timezones=timeutil.timezone_choices(),
            locales=i18n.SUPPORTED_LOCALES,
        ),
        status,
    )
