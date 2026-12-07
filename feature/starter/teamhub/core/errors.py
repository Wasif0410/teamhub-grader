"""Application errors and their HTTP rendering.

Services raise ``APIError`` subclasses. For API requests (``/api/...``) they
are rendered as::

    {"error": {"code": "not_found", "message": "...", "details": {...}}}

HTML views usually catch them and flash the message; anything that escapes is
rendered with the shared ``error.html`` template.
"""

import logging
from typing import Any

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException, InternalServerError

log = logging.getLogger(__name__)


class APIError(Exception):
    status_code = 400
    code = "bad_request"
    default_message = "The request could not be processed."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        code: str | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details or {}
        if code is not None:
            self.code = code
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ValidationError(APIError):
    status_code = 422
    code = "validation_error"
    default_message = "The request contains invalid data."

    @classmethod
    def for_field(cls, field: str, message: str) -> "ValidationError":
        return cls(f"{field}: {message}", details={"fields": {field: message}})

    @classmethod
    def for_fields(cls, fields: dict[str, str]) -> "ValidationError":
        return cls(details={"fields": dict(fields)})


class Unauthorized(APIError):
    status_code = 401
    code = "unauthorized"
    default_message = "Authentication is required."


class PlanLimitReached(APIError):
    status_code = 402
    code = "plan_limit_reached"
    default_message = "This workspace has reached a limit of its current plan."


class Forbidden(APIError):
    status_code = 403
    code = "forbidden"
    default_message = "You do not have permission to perform this action."


class NotFound(APIError):
    status_code = 404
    code = "not_found"
    default_message = "The requested resource was not found."


class Conflict(APIError):
    status_code = 409
    code = "conflict"
    default_message = "The request conflicts with the current state of the resource."


_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
}


def is_api_request() -> bool:
    return request.path.startswith("/api/")


def json_error(status: int, code: str, message: str, details: dict | None = None) -> Response:
    response = jsonify({"error": {"code": code, "message": message, "details": details or {}}})
    response.status_code = status
    return response


def _render_html_error(status: int, message: str) -> tuple[str, int]:
    return render_template("error.html", status=status, message=message), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(APIError)
    def handle_api_error(error: APIError):
        if is_api_request():
            response = jsonify(error.to_dict())
            response.status_code = error.status_code
            return response
        if isinstance(error, Unauthorized):
            return redirect(url_for(app.config["LOGIN_VIEW"], next=request.full_path.rstrip("?")))
        return _render_html_error(error.status_code, error.message)

    @app.errorhandler(HTTPException)
    def handle_http_exception(error: HTTPException):
        status = error.code or 500
        if is_api_request():
            return json_error(status, _HTTP_CODES.get(status, "http_error"), error.description or "")
        return _render_html_error(status, error.description or error.name)

    @app.errorhandler(InternalServerError)
    def handle_internal_error(error: InternalServerError):
        original = getattr(error, "original_exception", None)
        if original is not None:
            log.error("unhandled exception", exc_info=original)
        if is_api_request():
            return json_error(500, "internal_error", "An unexpected error occurred.")
        return _render_html_error(500, "An unexpected error occurred.")
