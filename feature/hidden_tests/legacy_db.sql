-- META {"token": "th_0l7kcB7pBH1lHsAUmrdDjVOC5q40wufcQUfF6I-VR7I", "workspace_id": 1, "project_id": 1, "task_id": 1}
BEGIN TRANSACTION;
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
INSERT INTO "activity_entries" VALUES(1,1,1,1,'project.created','project',1,NULL,'{"name": "Ops", "key": "OPS", "private": false}','2026-03-02 09:00:00.000000');
INSERT INTO "activity_entries" VALUES(2,1,1,1,'project.member_added','project',1,NULL,'{"user_id": 1}','2026-03-02 09:00:00.000000');
INSERT INTO "activity_entries" VALUES(3,1,1,1,'task.created','task',1,1,'{"project_id": 1, "key": "OPS-1", "title": "Weekly backup check", "assignee_id": null, "due_date": "2026-03-04", "priority": "none", "status": "todo", "label_ids": [], "parent_id": null}','2026-03-02 09:00:00.000000');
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
INSERT INTO "api_tokens" VALUES(1,1,'API token','fe5110af6ffbe50cbcc12928ad15a850be008b4a3a0d5504519f0160e1dc72a3','th_0l7kcB','2026-03-02 09:00:00.000000','2026-03-02 09:00:00.000000',NULL);
CREATE TABLE comment_mentions (
                id INTEGER NOT NULL PRIMARY KEY,
                comment_id INTEGER NOT NULL REFERENCES comments (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE
            );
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
CREATE TABLE job_schedules (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                scope VARCHAR(50) NOT NULL DEFAULT '',
                last_scheduled_at DATETIME NOT NULL,
                last_local_date VARCHAR(10),
                CONSTRAINT uq_job_schedules_name UNIQUE (name, scope)
            );
CREATE TABLE jobs (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                payload JSON NOT NULL,
                run_at DATETIME NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'queued',
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                last_error TEXT,
                created_at DATETIME NOT NULL,
                finished_at DATETIME
            );
CREATE TABLE labels (
                id INTEGER NOT NULL PRIMARY KEY,
                workspace_id INTEGER NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
                name VARCHAR(40) NOT NULL,
                color VARCHAR(7) NOT NULL,
                created_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                CONSTRAINT uq_labels_workspace_id UNIQUE (workspace_id, name)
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
INSERT INTO "memberships" VALUES(1,1,1,'owner',NULL,'2026-03-02 09:00:00.000000','2026-03-02 09:00:00.000000');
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
CREATE TABLE project_members (
                id INTEGER NOT NULL PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                added_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                CONSTRAINT uq_project_members_project_id UNIQUE (project_id, user_id)
            );
INSERT INTO "project_members" VALUES(1,1,1,1,'2026-03-02 09:00:00.000000');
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
                archived_at DATETIME, last_task_number INTEGER NOT NULL DEFAULT 0,
                CONSTRAINT uq_projects_workspace_id UNIQUE (workspace_id, key)
            );
INSERT INTO "projects" VALUES(1,1,'Ops','OPS','',0,1,'2026-03-02 09:00:00.000000','2026-03-02 09:00:00.000000',NULL,1);
CREATE TABLE schema_migrations ( id VARCHAR(120) NOT NULL PRIMARY KEY, applied_at DATETIME NOT NULL);
INSERT INTO "schema_migrations" VALUES('core_0001_jobs','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('accounts_0001_users','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('accounts_0002_api_tokens','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('accounts_0003_profile_fields','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('workspaces_0001_workspaces','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('workspaces_0002_invitations','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('workspaces_0003_settings','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('plans_0001_workspace_plans','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('projects_0001_projects','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('projects_0002_task_counter','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('tasks_0001_tasks','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('tasks_0002_labels','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('tasks_0003_planning_fields','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('tasks_0004_watchers','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('comments_0001_comments','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('comments_0002_mentions','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('activity_0001_entries','2026-03-02 09:00:00');
INSERT INTO "schema_migrations" VALUES('notifications_0001_notifications','2026-03-02 09:00:00');
CREATE TABLE task_labels (
                task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
                label_id INTEGER NOT NULL REFERENCES labels (id) ON DELETE CASCADE,
                PRIMARY KEY (task_id, label_id)
            );
CREATE TABLE task_watchers (
                task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                created_at DATETIME NOT NULL,
                PRIMARY KEY (task_id, user_id)
            );
INSERT INTO "task_watchers" VALUES(1,1,'2026-03-02 09:00:00.000000');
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
                updated_at DATETIME NOT NULL, start_date DATE, estimate INTEGER,
                CONSTRAINT uq_tasks_project_id UNIQUE (project_id, number)
            );
INSERT INTO "tasks" VALUES(1,1,1,1,'Weekly backup check','','todo','none',NULL,1,'2026-03-04',1024.0,NULL,'2026-03-02 09:00:00.000000','2026-03-02 09:00:00.000000',NULL,NULL);
CREATE TABLE users (
                id INTEGER NOT NULL PRIMARY KEY,
                email VARCHAR(254) NOT NULL,
                name VARCHAR(120) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                last_login_at DATETIME, handle VARCHAR(40), locale VARCHAR(10), timezone VARCHAR(64),
                CONSTRAINT uq_users_email UNIQUE (email)
            );
INSERT INTO "users" VALUES(1,'legacy@example.com','Lea Legacy','pbkdf2_sha256$1000$lIbU/Sx0CGVwLKlXK2/5Jg$48n4Mj+HFYgIwVYtXU0Z737FM4TuOqlEi52aQQMpeBU',1,'2026-03-02 09:00:00.000000','2026-03-02 09:00:00.000000',NULL,'lea',NULL,NULL);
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
INSERT INTO "workspace_plans" VALUES(1,'free','team','2026-03-02 09:00:00.000000','2026-03-16 09:00:00.000000',NULL,'2026-03-02 09:00:00.000000',NULL);
CREATE TABLE workspaces (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(80) NOT NULL,
                timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
                created_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                deleted_at DATETIME
            , locale VARCHAR(10) NOT NULL DEFAULT 'en', working_days VARCHAR(32) NOT NULL DEFAULT 'mon,tue,wed,thu,fri', week_start INTEGER NOT NULL DEFAULT 0);
INSERT INTO "workspaces" VALUES(1,'Legacy','UTC',1,'2026-03-02 09:00:00.000000','2026-03-02 09:00:00.000000',NULL,'en','mon,tue,wed,thu,fri',0);
CREATE INDEX ix_jobs_status_run_at ON jobs (status, run_at);
CREATE INDEX ix_api_tokens_user_id ON api_tokens (user_id)
            ;
CREATE UNIQUE INDEX uq_users_handle ON users (handle);
CREATE INDEX ix_memberships_user_id ON memberships (user_id)
            ;
CREATE INDEX ix_invitations_workspace_id ON invitations (workspace_id)
            ;
CREATE INDEX ix_workspace_plans_trial_ends_at ON workspace_plans (trial_ends_at)
            ;
CREATE INDEX ix_project_members_user_id ON project_members (user_id)
            ;
CREATE INDEX ix_tasks_workspace_id ON tasks (workspace_id);
CREATE INDEX ix_tasks_assignee_id ON tasks (assignee_id);
CREATE INDEX ix_tasks_due_date ON tasks (due_date);
CREATE INDEX ix_tasks_project_id_status_position ON tasks (project_id, status, position)
            ;
CREATE INDEX ix_task_labels_label_id ON task_labels (label_id)
            ;
CREATE INDEX ix_task_watchers_user_id ON task_watchers (user_id)
            ;
CREATE INDEX ix_comments_task_id ON comments (task_id)
            ;
CREATE INDEX ix_comment_mentions_comment_id ON comment_mentions (comment_id);
CREATE INDEX ix_comment_mentions_user_id ON comment_mentions (user_id)
            ;
CREATE INDEX ix_activity_entries_project_id ON activity_entries (project_id)
            ;
CREATE INDEX ix_notifications_user_id_read_at ON notifications (user_id, read_at)
            ;
COMMIT;
