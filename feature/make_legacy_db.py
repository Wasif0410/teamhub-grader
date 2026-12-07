"""Build hidden_tests/legacy_db.sql: a database created by the CLEAN app (before the feature).

Run from the clean app's repo root:  uv run python <path>/make_legacy_db.py <out.sql>
The dump has one owner (token in the header comment), a workspace, a project and a task.
"""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from teamhub import create_app
from teamhub.core import clock, db
from teamhub.core.db import init_db

out = Path(sys.argv[1])
tmp = Path(tempfile.mkdtemp()) / "legacy.db"
app = create_app({"TESTING": True, "DATABASE_URL": f"sqlite:///{tmp.as_posix()}"})
with clock.freeze("2026-03-02T09:00:00Z"):
    init_db(app)
    c = app.test_client()
    r = c.post("/api/v1/auth/signup", json={"email": "legacy@example.com", "name": "Lea Legacy", "password": "correct-horse-battery"})
    token = r.get_json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    ws = c.post("/api/v1/workspaces", json={"name": "Legacy", "timezone": "UTC"}, headers=h).get_json()
    pr = c.post(f"/api/v1/workspaces/{ws['id']}/projects", json={"name": "Ops", "key": "OPS"}, headers=h).get_json()
    tk = c.post(f"/api/v1/projects/{pr['id']}/tasks", json={"title": "Weekly backup check", "due_date": "2026-03-04"}, headers=h).get_json()
db.dispose(app)
conn = sqlite3.connect(tmp)
meta = {"token": token, "workspace_id": ws["id"], "project_id": pr["id"], "task_id": tk["id"]}
with out.open("w", encoding="utf-8", newline="\n") as fh:
    fh.write("-- META " + json.dumps(meta) + "\n")
    for line in conn.iterdump():
        fh.write(line + "\n")
conn.close()
print("wrote", out, meta)
