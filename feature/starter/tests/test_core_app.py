"""App factory, module loading, migrations, error rendering and i18n."""

import json

import pytest
from sqlalchemy import inspect, text

from teamhub import create_app
from teamhub.core import db, i18n, migrate, modules
from teamhub.core.db import init_db
from teamhub.core.migrate import Migration, MigrationError


def test_create_app_loads_installed_modules(app):
    names = [spec.name for spec in modules.get_modules(app)]
    assert names == ["accounts", "workspaces", "plans", "projects", "tasks", "comments", "activity", "notifications"]
    assert modules.is_installed("plans", app)


def test_testing_app_defaults_to_in_memory_database():
    app = create_app({"TESTING": True})
    assert app.config["DATABASE_URL"] == "sqlite://"
    applied = init_db(app)
    assert "accounts_0001_users" in applied
    assert init_db(app) == []
    db.dispose(app)


def test_init_db_creates_schema_and_records_migrations(app):
    engine = db.get_engine(app)
    tables = set(inspect(engine).get_table_names())
    assert {
        "users",
        "api_tokens",
        "workspaces",
        "memberships",
        "invitations",
        "workspace_plans",
        "jobs",
        "schema_migrations",
    } <= tables
    applied = migrate.applied_migrations(engine)
    assert applied == [m.id for m in modules.all_migrations(app)]
    assert init_db(app) == []


def test_migrations_run_in_order_and_once(app):
    calls = []
    engine = db.get_engine(app)
    extra = [
        Migration("zz_0001_first", lambda conn: calls.append("first")),
        Migration("zz_0002_second", lambda conn: conn.exec_driver_sql("CREATE TABLE zz_demo (id INTEGER)")),
    ]
    assert migrate.run_migrations(engine, extra) == ["zz_0001_first", "zz_0002_second"]
    assert migrate.run_migrations(engine, extra) == []
    assert calls == ["first"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM zz_demo")).scalar() == 0


def test_failed_migration_is_not_recorded(app):
    engine = db.get_engine(app)

    def broken(conn):
        conn.exec_driver_sql("CREATE TABLE zz_partial (id INTEGER)")
        raise RuntimeError("bad migration")

    with pytest.raises(MigrationError):
        migrate.run_migrations(engine, [Migration("zz_0001_broken", broken)])
    assert "zz_0001_broken" not in migrate.applied_migrations(engine)


def test_duplicate_migration_ids_are_rejected():
    with pytest.raises(MigrationError):
        migrate.check_unique([Migration("a", lambda c: None), Migration("a", lambda c: None)])


def test_unknown_api_route_returns_json_404(client):
    response = client.get("/api/v1/nothing-here")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "not_found"


def test_wrong_method_returns_json_405(client):
    response = client.put("/api/v1/auth/signup", json={})
    assert response.status_code == 405
    assert response.get_json()["error"]["code"] == "method_not_allowed"


def test_non_object_json_body_is_rejected(client):
    response = client.post("/api/v1/auth/signup", data="[1, 2]", content_type="application/json")
    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "validation_error"


def test_html_404_uses_error_page(client):
    response = client.get("/definitely/not/a/page")
    assert response.status_code == 404
    assert b"Page not found" in response.data


def test_translation_lookup_and_fallback(app):
    with app.test_request_context():
        assert i18n.t("nav.members") == "Members"
        i18n.set_locale("fr")
        assert i18n.t("nav.members") == "Membres"
        assert i18n.t("auth.welcome", name="Zoé") == "Bienvenue sur Teamhub, Zoé !"
        assert i18n.t("no.such.key") == "no.such.key"
        i18n.set_locale("de")
        assert i18n.get_locale() == "en"


def test_catalogs_have_the_same_keys():
    en = json.loads((i18n.CATALOG_DIR / "en.json").read_text(encoding="utf-8"))
    fr = json.loads((i18n.CATALOG_DIR / "fr.json").read_text(encoding="utf-8"))
    assert set(en) == set(fr)
    for key, text_en in en.items():
        placeholders_en = {part.split("}")[0] for part in text_en.split("{")[1:]}
        placeholders_fr = {part.split("}")[0] for part in fr[key].split("{")[1:]}
        assert placeholders_en == placeholders_fr, key


def test_accept_language_selects_locale(client):
    response = client.get("/login", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    assert "Connexion à Teamhub".encode() in response.data
