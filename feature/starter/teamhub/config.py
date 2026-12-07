"""Application configuration.

Values can be overridden with ``TEAMHUB_``-prefixed environment variables
(``TEAMHUB_SECRET_KEY``, ``TEAMHUB_DATABASE_URL``...) or by passing a dict to
``create_app``. When ``DATABASE_URL`` is not set the SQLite database lives in
the Flask instance folder; uploads go to ``instance/uploads``.
"""

from datetime import timedelta

# Feature modules, in load order. Migrations run in this order too, so a module
# must come after the modules whose tables it references.
INSTALLED_MODULES = [
    "teamhub.modules.accounts",
    "teamhub.modules.workspaces",
    "teamhub.modules.plans",
    "teamhub.modules.projects",
    "teamhub.modules.tasks",
    "teamhub.modules.comments",
    "teamhub.modules.activity",
    "teamhub.modules.notifications",
]


class Config:
    SECRET_KEY = "dev-only-change-me"
    DATABASE_URL: str | None = None
    UPLOAD_FOLDER: str | None = None
    INSTALLED_MODULES = list(INSTALLED_MODULES)

    DEFAULT_LOCALE = "en"
    DEFAULT_TIMEZONE = "UTC"
    LOGIN_VIEW = "accounts.login"

    PASSWORD_HASH_ITERATIONS = 600_000
    PASSWORD_MIN_LENGTH = 8
    API_TOKEN_TOUCH_INTERVAL = timedelta(minutes=5)
    CSRF_ENABLED = True

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(days=14)

    INVITATION_TTL = timedelta(days=7)
    TRIAL_DAYS = 14
    TRIAL_PLAN = "team"

    # Tasks due within this many working days (workspace calendar) are "due soon".
    DUE_SOON_WORKING_DAYS = 2
    COMMENT_EDIT_WINDOW = timedelta(minutes=15)

    JOB_MAX_ATTEMPTS = 3
    JOB_RETRY_BASE_SECONDS = 60
    JOB_RETRY_MAX_SECONDS = 3600


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "testing"
    # In-memory database unless the caller provides DATABASE_URL.
    DATABASE_URL = "sqlite://"
    PASSWORD_HASH_ITERATIONS = 1_000
    CSRF_ENABLED = False
