"""Schema history for the workspaces module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="workspaces_0001_workspaces",
        description="Workspaces and memberships",
        up=sql(
            """
            CREATE TABLE workspaces (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(80) NOT NULL,
                timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
                created_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                deleted_at DATETIME
            );
            CREATE TABLE memberships (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                role VARCHAR(20) NOT NULL,
                invited_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                CONSTRAINT uq_memberships_workspace_id UNIQUE (workspace_id, user_id)
            );
            CREATE INDEX ix_memberships_user_id ON memberships (user_id)
            """
        ),
    ),
    Migration(
        id="workspaces_0002_invitations",
        description="Email invitations with hashed tokens",
        up=sql(
            """
            CREATE TABLE invitations (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                email VARCHAR(254) NOT NULL,
                role VARCHAR(20) NOT NULL,
                token_hash VARCHAR(64) NOT NULL,
                invited_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                expires_at DATETIME NOT NULL,
                accepted_at DATETIME,
                accepted_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                revoked_at DATETIME,
                CONSTRAINT uq_invitations_token_hash UNIQUE (token_hash)
            );
            CREATE INDEX ix_invitations_workspace_id ON invitations (workspace_id)
            """
        ),
    ),
    Migration(
        id="workspaces_0003_settings",
        description="Locale and calendar settings per workspace",
        up=sql(
            """
            ALTER TABLE workspaces ADD COLUMN locale VARCHAR(10) NOT NULL DEFAULT 'en';
            ALTER TABLE workspaces ADD COLUMN working_days VARCHAR(32) NOT NULL DEFAULT 'mon,tue,wed,thu,fri';
            ALTER TABLE workspaces ADD COLUMN week_start INTEGER NOT NULL DEFAULT 0
            """
        ),
    ),
]
