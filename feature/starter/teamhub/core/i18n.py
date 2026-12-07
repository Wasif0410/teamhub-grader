"""Translations.

Catalogs are flat JSON files in ``teamhub/translations/<locale>.json`` mapping
dotted keys to strings with optional ``{placeholders}``::

    t("members.invited", email="ana@example.com")

The active locale is stored on ``flask.g`` for the duration of a request.
Missing keys fall back to English and then to the key itself, so a missing
translation never breaks a page.
"""

import json
import logging
from functools import cache
from pathlib import Path
from typing import Any

from flask import Flask, current_app, g, has_app_context, has_request_context

log = logging.getLogger(__name__)

SUPPORTED_LOCALES = ("en", "fr")
DEFAULT_LOCALE = "en"
LOCALE_NAMES = {"en": "English", "fr": "Français"}

CATALOG_DIR = Path(__file__).resolve().parent.parent / "translations"


@cache
def load_catalog(locale: str) -> dict[str, str]:
    path = CATALOG_DIR / f"{locale}.json"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def is_supported(locale: object) -> bool:
    return isinstance(locale, str) and locale in SUPPORTED_LOCALES


def default_locale() -> str:
    if has_app_context():
        configured = current_app.config.get("DEFAULT_LOCALE", DEFAULT_LOCALE)
        if is_supported(configured):
            return configured
    return DEFAULT_LOCALE


def resolve_locale(*candidates: str | None) -> str:
    """Return the first supported locale among ``candidates``, else the default."""
    for candidate in candidates:
        if is_supported(candidate):
            return candidate  # type: ignore[return-value]
    return default_locale()


def get_locale() -> str:
    if has_request_context():
        locale = g.get("locale")
        if is_supported(locale):
            return locale
    return default_locale()


def set_locale(locale: str | None) -> None:
    g.locale = resolve_locale(locale)


def t(key: str, locale: str | None = None, **params: Any) -> str:
    """Translate ``key`` into the active (or given) locale."""
    locale = locale or get_locale()
    text = load_catalog(locale).get(key)
    if text is None and locale != DEFAULT_LOCALE:
        text = load_catalog(DEFAULT_LOCALE).get(key)
    if text is None:
        log.debug("missing translation for %r", key)
        return key
    if params:
        try:
            return text.format(**params)
        except (KeyError, IndexError, ValueError):
            log.warning("bad placeholders for translation %r", key)
    return text


def _translate_filter(key: str, **params: Any) -> str:
    return t(key, **params)


def init_app(app: Flask) -> None:
    app.jinja_env.globals["t"] = t
    app.jinja_env.globals["current_locale"] = get_locale
    app.jinja_env.globals["locale_names"] = LOCALE_NAMES
    app.jinja_env.filters["t"] = _translate_filter
