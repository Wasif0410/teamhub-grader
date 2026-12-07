"""Schema history for the activity module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="activity_0001_entries",
        description="Per-project activity feed",
        up=sql(
            """
            CREATE TABLE activity_entries (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                project_id INTEGER NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
                actor_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                event VARCHAR(50) NOT NULL,
                entity_type VARCHAR(30) NOT NULL,
                entity_id INTEGER NOT NULL,
                task_id INTEGER,
                data JSON NOT NULL,
                created_at DATETIME NOT NULL
            );
            CREATE INDEX ix_activity_entries_project_id ON activity_entries (project_id)
            """
        ),
    ),
]
