"""Schema history for the notifications module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="notifications_0001_notifications",
        description="In-app notifications",
        up=sql(
            """
            CREATE TABLE notifications (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                actor_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                kind VARCHAR(20) NOT NULL,
                task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
                comment_id INTEGER,
                created_at DATETIME NOT NULL,
                read_at DATETIME
            );
            CREATE INDEX ix_notifications_user_id_read_at ON notifications (user_id, read_at)
            """
        ),
    ),
]
