<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img alt="Teamhub" src="docs/assets/logo-light.svg" width="420">
  </picture>
</p>

<h3 align="center">A Jira-style project tracker for small teams, built as an example SaaS codebase.</h3>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-4f46e5">
  <img alt="Flask 3" src="https://img.shields.io/badge/flask-3-4f46e5">
  <img alt="SQLite" src="https://img.shields.io/badge/database-SQLite-4f46e5">
  <img alt="Example codebase" src="https://img.shields.io/badge/purpose-example%20codebase-7c3aed">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-it-does">What it does</a> ·
  <a href="#how-its-built">How it's built</a> ·
  <a href="docs/api.md">API reference</a>
</p>

<p align="center">
  <img alt="The project board: tasks in To do, In progress, In review and Done columns, each card showing labels, priority, due date and assignee" src="docs/assets/board.jpg" width="900">
</p>

> [!NOTE]
> Teamhub is an **example codebase** used for engineering exercises. It is a complete, working
> product, but it is not a hosted service and everything runs locally: no email, payments or
> outside services.

**Teamhub** lets a team plan and track its work. Each company gets its own **workspace** with
members and roles; inside it people create projects, move tasks across a board, comment and get
notified when something needs them.

## Quick start

You need **Python 3.12+** and [uv](https://docs.astral.sh/uv/). Works on Linux, macOS and Windows.

```sh
uv sync                                   # install dependencies
uv run flask --app teamhub init-db        # create the database
uv run flask --app teamhub seed-demo      # load a demo workspace
uv run flask --app teamhub run            # open http://127.0.0.1:5000
```

Sign in with any demo account below. They all use the password `demo-password`.

| Account | Role | Can |
|---|---|---|
| `alice@example.com` | owner | everything, including plans and ownership |
| `bruno@example.com` | admin | manage members and settings |
| `chloe@example.com` | member | create projects and work on tasks |
| `emma@example.com` | viewer | read only |
| `farid@example.com` | guest | only the projects they were added to |

## What it does

<table>
  <tr>
    <td width="50%"><img alt="Workspace dashboard with counters, my open tasks, tasks due soon and recently updated tasks" src="docs/assets/dashboard.jpg"></td>
    <td width="50%"><img alt="Task page with title, status, priority, assignee, dates, labels and a comment thread" src="docs/assets/task.jpg"></td>
  </tr>
  <tr>
    <td><b>Dashboard.</b> Your open tasks, what's due soon in your team's timezone, and what changed recently.</td>
    <td><b>Tasks.</b> Status, priority, assignee, dates, estimates, labels, watchers and comments with <code>@mentions</code>.</td>
  </tr>
</table>

| Area | Features |
|---|---|
| **Workspaces** | roles (owner, admin, member, viewer, guest), invitation links, timezone, working days, English or French |
| **Plans** | Free, Team and Business tiers with project and member limits, 14-day trial for new workspaces |
| **Projects** | short keys like `WEB`, public or private, archiving |
| **Tasks** | keys like `WEB-42`, drag-and-drop board, filters and sorting |
| **Collaboration** | comments, `@mentions`, project activity feed, in-app notifications |
| **API** | JSON REST API under `/api/v1` with token auth ([reference](docs/api.md)) |

## How it's built

```mermaid
flowchart LR
    B["Browser<br/>(HTML pages)"] --> APP
    C["API clients<br/>(JSON, bearer token)"] --> APP
    subgraph APP["Flask app"]
        M["Feature modules<br/>accounts · workspaces · plans · projects<br/>tasks · comments · activity · notifications"]
        K["Core<br/>database · migrations · permissions<br/>jobs · clock · i18n"]
        M --> K
    end
    APP --> D[("SQLite")]
```

Each feature lives in its own package under `teamhub/modules/` with its models, business logic,
API, pages, permission rules and migrations. Shared building blocks live in `teamhub/core/`.

```
teamhub/
  core/          shared infrastructure
  modules/       one package per feature
  templates/     base layout
  static/        app.css, app.js
tests/           pytest suite
docs/api.md      API reference
```

## Everyday commands

```sh
uv run pytest                                  # run the test suite
uv run flask --app teamhub jobs run-due        # run due background jobs (schedule with cron)
uv run flask --app teamhub create-user --email ana@example.com --name "Ana Silva"
```

Run `init-db` again after pulling changes: it applies new migrations and keeps your data.
Settings can be overridden with `TEAMHUB_`-prefixed environment variables, for example
`TEAMHUB_SECRET_KEY` and `TEAMHUB_DATABASE_URL`.
