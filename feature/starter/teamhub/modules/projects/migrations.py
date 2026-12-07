"""Schema history for the projects module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="projects_0001_projects",
        description="Projects and project members",
        up=sql(
            """
            CREATE TABLE projects (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                name VARCHAR(80) NOT NULL,
                key VARCHAR(6) NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                private BOOLEAN NOT NULL DEFAULT 0,
                created_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                archived_at DATETIME,
                CONSTRAINT uq_projects_workspace_id UNIQUE (workspace_id, key)
            );
            CREATE TABLE project_members (
                id INTEGER NOT NULL PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                added_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                CONSTRAINT uq_project_members_project_id UNIQUE (project_id, user_id)
            );
            CREATE INDEX ix_project_members_user_id ON project_members (user_id)
            """
        ),
    ),
    Migration(
        id="projects_0002_task_counter",
        description="Per-project task number sequence",
        up=sql("ALTER TABLE projects ADD COLUMN last_task_number INTEGER NOT NULL DEFAULT 0"),
    ),
]
