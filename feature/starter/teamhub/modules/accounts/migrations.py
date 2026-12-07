"""Schema history for the accounts module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="accounts_0001_users",
        description="Users",
        up=sql(
            """
            CREATE TABLE users (
                id INTEGER NOT NULL PRIMARY KEY,
                email VARCHAR(254) NOT NULL,
                name VARCHAR(120) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                last_login_at DATETIME,
                CONSTRAINT uq_users_email UNIQUE (email)
            )
            """
        ),
    ),
    Migration(
        id="accounts_0002_api_tokens",
        description="Personal API tokens (hashed)",
        up=sql(
            """
            CREATE TABLE api_tokens (
                id INTEGER NOT NULL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                name VARCHAR(80) NOT NULL,
                token_hash VARCHAR(64) NOT NULL,
                prefix VARCHAR(16) NOT NULL,
                created_at DATETIME NOT NULL,
                last_used_at DATETIME,
                revoked_at DATETIME,
                CONSTRAINT uq_api_tokens_token_hash UNIQUE (token_hash)
            );
            CREATE INDEX ix_api_tokens_user_id ON api_tokens (user_id)
            """
        ),
    ),
    Migration(
        id="accounts_0003_profile_fields",
        description="Mention handles and per-user locale/timezone preferences",
        up=sql(
            """
            ALTER TABLE users ADD COLUMN handle VARCHAR(40);
            UPDATE users SET handle = 'user' || id WHERE handle IS NULL;
            CREATE UNIQUE INDEX uq_users_handle ON users (handle);
            ALTER TABLE users ADD COLUMN locale VARCHAR(10);
            ALTER TABLE users ADD COLUMN timezone VARCHAR(64)
            """
        ),
    ),
]
