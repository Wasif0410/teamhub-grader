"""Schema history for the tasks module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="tasks_0001_tasks",
        description="Tasks with per-project numbers",
        up=sql(
            """
            CREATE TABLE tasks (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                project_id INTEGER NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
                number INTEGER NOT NULL,
                title VARCHAR(200) NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status VARCHAR(20) NOT NULL DEFAULT 'todo',
                priority VARCHAR(10) NOT NULL DEFAULT 'none',
                assignee_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                due_date DATE,
                position FLOAT NOT NULL DEFAULT 0,
                completed_at DATETIME,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                CONSTRAINT uq_tasks_project_id UNIQUE (project_id, number)
            );
            CREATE INDEX ix_tasks_workspace_id ON tasks (workspace_id);
            CREATE INDEX ix_tasks_assignee_id ON tasks (assignee_id);
            CREATE INDEX ix_tasks_due_date ON tasks (due_date);
            CREATE INDEX ix_tasks_project_id_status_position ON tasks (project_id, status, position)
            """
        ),
    ),
    Migration(
        id="tasks_0002_labels",
        description="Workspace labels and the task/label link table",
        up=sql(
            """
            CREATE TABLE labels (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                name VARCHAR(40) NOT NULL,
                color VARCHAR(7) NOT NULL,
                created_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                CONSTRAINT uq_labels_workspace_id UNIQUE (workspace_id, name)
            );
            CREATE TABLE task_labels (
                task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
                label_id INTEGER NOT NULL REFERENCES labels (id) ON DELETE CASCADE,
                PRIMARY KEY (task_id, label_id)
            );
            CREATE INDEX ix_task_labels_label_id ON task_labels (label_id)
            """
        ),
    ),
    Migration(
        id="tasks_0003_planning_fields",
        description="Start dates and estimates",
        up=sql(
            """
            ALTER TABLE tasks ADD COLUMN start_date DATE;
            ALTER TABLE tasks ADD COLUMN estimate INTEGER
            """
        ),
    ),
    Migration(
        id="tasks_0004_watchers",
        description="Task watchers",
        up=sql(
            """
            CREATE TABLE task_watchers (
                task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                created_at DATETIME NOT NULL,
                PRIMARY KEY (task_id, user_id)
            );
            CREATE INDEX ix_task_watchers_user_id ON task_watchers (user_id)
            """
        ),
    ),
]
