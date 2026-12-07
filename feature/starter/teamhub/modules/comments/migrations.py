"""Schema history for the comments module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="comments_0001_comments",
        description="Comments on tasks",
        up=sql(
            """
            CREATE TABLE comments (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
                author_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                body TEXT NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                edited_at DATETIME
            );
            CREATE INDEX ix_comments_task_id ON comments (task_id)
            """
        ),
    ),
    Migration(
        id="comments_0002_mentions",
        description="Resolved @mentions per comment",
        up=sql(
            """
            CREATE TABLE comment_mentions (
                id INTEGER NOT NULL PRIMARY KEY,
                comment_id INTEGER NOT NULL REFERENCES comments (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE
            );
            CREATE INDEX ix_comment_mentions_comment_id ON comment_mentions (comment_id);
            CREATE INDEX ix_comment_mentions_user_id ON comment_mentions (user_id)
            """
        ),
    ),
]
