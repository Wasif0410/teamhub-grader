"""Schema history for the plans module."""

from teamhub.core.migrate import Migration, sql

MIGRATIONS = [
    Migration(
        id="plans_0001_workspace_plans",
        description="Plan and trial state per workspace",
        up=sql(
            """
            CREATE TABLE workspace_plans (
                workspace_id INTEGER NOT NULL PRIMARY KEY REFERENCES workspaces (id) ON DELETE CASCADE,
                plan VARCHAR(20) NOT NULL DEFAULT 'free',
                trial_plan VARCHAR(20),
                trial_started_at DATETIME,
                trial_ends_at DATETIME,
                trial_ended_at DATETIME,
                changed_at DATETIME NOT NULL,
                changed_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL
            );
            CREATE INDEX ix_workspace_plans_trial_ends_at ON workspace_plans (trial_ends_at)
            """
        ),
    ),
]
