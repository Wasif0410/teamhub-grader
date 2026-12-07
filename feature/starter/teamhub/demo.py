"""Demo data for local development (``flask --app teamhub seed-demo``)."""

from datetime import timedelta

from teamhub.core.errors import Conflict
from teamhub.modules.accounts import service as accounts
from teamhub.modules.comments import service as comments
from teamhub.modules.projects import service as projects
from teamhub.modules.tasks import labels
from teamhub.modules.tasks import service as tasks
from teamhub.modules.workspaces import service as workspaces

DEMO_PASSWORD = "demo-password"
DEMO_WORKSPACE = "Acme Studio"

DEMO_USERS = [
    ("alice@example.com", "Alice Martin", "owner"),
    ("bruno@example.com", "Bruno Lefèvre", "admin"),
    ("chloe@example.com", "Chloé Dubois", "member"),
    ("dmitri@example.com", "Dmitri Ivanov", "member"),
    ("emma@example.com", "Emma Schultz", "viewer"),
    ("farid@example.com", "Farid Haddad", "guest"),
]


def seed_demo() -> dict:
    """Create the demo users and workspace. Refuses to run twice."""
    if accounts.find_user_by_email(DEMO_USERS[0][0]) is not None:
        raise Conflict("Demo data is already loaded.")

    users = {}
    for email, name, _role in DEMO_USERS:
        users[email] = accounts.signup(email=email, name=name, password=DEMO_PASSWORD, timezone="Europe/Paris")

    owner = users[DEMO_USERS[0][0]]
    workspace = workspaces.create_workspace(owner, name=DEMO_WORKSPACE, timezone="Europe/Paris")
    for email, _name, role in DEMO_USERS[1:]:
        _invitation, token = workspaces.invite_member(owner, workspace, email=email, role=role)
        workspaces.accept_invitation(users[email], token)

    _seed_projects(workspace, users)
    return {
        "workspace": workspace.name,
        "workspace_id": workspace.id,
        "users": [(email, role) for email, _name, role in DEMO_USERS],
    }


DEMO_LABELS = [("bug", "#c4320a"), ("feature", "#4f46e5"), ("design", "#9333ea"), ("backend", "#0e7490")]

# (project key, title, status, priority, assignee email, due in N days, labels, estimate)
DEMO_TASKS = [
    ("WEB", "Audit the current site navigation", "done", "medium", "chloe", -6, ["design"], 3),
    ("WEB", "New homepage hero section", "in_review", "high", "chloe", 1, ["design", "feature"], 5),
    ("WEB", "Pricing page copy", "in_progress", "medium", "bruno", 3, ["feature"], 2),
    ("WEB", "Contact form drops accents in names", "todo", "urgent", "dmitri", -1, ["bug", "backend"], 2),
    ("WEB", "Set up redirects from old URLs", "todo", "high", "dmitri", 6, ["backend"], 3),
    ("WEB", "Cookie banner wording review", "todo", "low", None, None, [], 1),
    ("WEB", "Lighthouse pass on the blog", "todo", "medium", "farid", 9, ["feature"], 3),
    ("WEB", "Footer links point to staging", "done", "high", "dmitri", -2, ["bug"], 1),
    ("WEB", "Customer logos strip", "in_progress", "low", "chloe", 4, ["design"], 2),
    ("WEB", "Launch checklist", "todo", "high", "alice", 10, [], 2),
    ("APP", "Offline mode for task lists", "in_progress", "high", "dmitri", 5, ["feature", "backend"], 8),
    ("APP", "Crash when rotating on the board screen", "todo", "urgent", "dmitri", 0, ["bug"], 3),
    ("APP", "Push notification settings screen", "todo", "medium", "chloe", 8, ["feature", "design"], 5),
    ("APP", "Dark mode colour tokens", "in_review", "medium", "chloe", 2, ["design"], 3),
    ("APP", "Login with an expired token loops", "done", "high", "bruno", -3, ["bug", "backend"], 2),
    ("APP", "App store screenshots", "todo", "low", None, 14, ["design"], 2),
    ("APP", "Beta feedback triage", "in_progress", "medium", "alice", 1, [], 2),
    ("APP", "Reduce cold start time", "todo", "high", "bruno", 12, ["backend"], 5),
    ("APP", "Accessibility labels on icons", "todo", "medium", None, None, ["feature"], 3),
    ("APP", "Release notes for 2.4", "todo", "none", "alice", 7, [], 1),
]

DEMO_COMMENTS = [
    (1, "bruno", "@chloé the new hero looks great on desktop. Can we check the mobile crop?"),
    (1, "chloe", "Good catch, I'll export a taller version. @alice can you approve the copy?"),
    (3, "alice", 'Reproduced with "Zoë Lefèvre". @dmitri this is probably the form encoding.'),
    (10, "bruno", "Sync conflicts are the hard part. Let's keep last-write-wins for the beta."),
    (11, "dmitri", "Only happens on Android 13. Looking into it now."),
]


def _seed_projects(workspace, users) -> None:
    by_name = {email.split("@")[0]: users[email] for email in users}
    owner = by_name["alice"]
    label_ids = {
        name: labels.create_label(owner, workspace, {"name": name, "color": color}).id for name, color in DEMO_LABELS
    }
    web = projects.create_project(
        owner, workspace, {"name": "Website relaunch", "key": "WEB", "description": "New marketing site for Q2."}
    )
    app = projects.create_project(
        by_name["bruno"], workspace, {"name": "Mobile app", "key": "APP", "description": "iOS and Android client."}
    )
    projects.add_member(owner, web, by_name["farid"].id)
    by_key = {"WEB": web, "APP": app}

    today = workspace.today()
    created = []
    for key, title, status, priority, assignee, due_in, names, estimate in DEMO_TASKS:
        task = tasks.create_task(
            owner,
            by_key[key],
            {
                "title": title,
                "priority": priority,
                "assignee_id": by_name[assignee].id if assignee else None,
                "due_date": (today + timedelta(days=due_in)).isoformat() if due_in is not None else None,
                "label_ids": [label_ids[name] for name in names],
                "estimate": estimate,
            },
        )
        if status != "todo":
            tasks.update_task(owner, task, {"status": status})
        created.append(task)
    for index, author, body in DEMO_COMMENTS:
        comments.add_comment(by_name[author], created[index], {"body": body})
