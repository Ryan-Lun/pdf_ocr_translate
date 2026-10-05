from __future__ import annotations

from types import SimpleNamespace

import pytest
from flask import request
from sqlalchemy import text

from app import create_app
from app.config import TestingConfig
from app.services import job_store, session_policy
from tests.db_safety import configure_test_database


@pytest.fixture
def auth_app(monkeypatch):
    engine = configure_test_database(monkeypatch)
    schema = job_store.current_database_schema()
    with engine.begin() as conn:
        conn.execute(
            text(
                f"IF OBJECT_ID(N'{schema}.document_templates', N'U') IS NOT NULL "
                f"DROP TABLE {job_store.qualified_table_name('document_templates', engine)};"
            )
        )
    job_store.Base.metadata.create_all(
        engine,
        tables=[job_store.DocumentTemplateRecord.__table__],
        checkfirst=True,
    )
    monkeypatch.setattr(TestingConfig, "AUTH_ENABLED", True)
    monkeypatch.setattr(TestingConfig, "AUTH_STUB_ENABLED", True)
    monkeypatch.setattr(TestingConfig, "SECRET_KEY", "test-secret")
    app = create_app("testing")
    return app


@pytest.fixture
def app(auth_app):
    return auth_app


@pytest.fixture
def auth_client(auth_app):
    return auth_app.test_client()


def test_workspace_redirects_to_login_when_auth_enabled(auth_client):
    resp = auth_client.get("/workspace/pdf-overlay")

    assert resp.status_code == 302
    assert resp.headers["Location"].startswith("/auth/login?next=")
    assert "/workspace/pdf-overlay" in resp.headers["Location"]


def test_stub_login_redirects_to_requested_page(auth_client):
    resp = auth_client.post(
        "/auth/login?next=/workspace/pdf-overlay",
        data={"username": "tester", "display_name": "Test User"},
        follow_redirects=False,
    )

    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/workspace/pdf-overlay")


def test_logged_in_user_can_access_workspace(auth_client):
    auth_client.post(
        "/auth/login",
        data={"username": "tester", "display_name": "Test User"},
        follow_redirects=False,
    )

    resp = auth_client.get("/workspace/pdf-overlay")

    assert resp.status_code == 200


def test_api_requires_auth_when_auth_enabled(auth_client):
    resp = auth_client.get("/api/jobs")

    assert resp.status_code == 401
    assert resp.get_json() == {"ok": False, "error": "Authentication required."}


def test_logout_clears_session(auth_client):
    auth_client.post("/auth/login", data={"username": "tester"}, follow_redirects=False)

    logout_resp = auth_client.get("/auth/logout", follow_redirects=False)
    after_resp = auth_client.get("/workspace/pdf-overlay", follow_redirects=False)

    assert logout_resp.status_code == 302
    assert logout_resp.headers["Location"].endswith("/auth/login")
    assert after_resp.status_code == 302


def _login_stub(auth_client):
    return auth_client.post(
        "/auth/login",
        data={"username": "tester", "display_name": "Test User"},
        follow_redirects=False,
    )


def test_session_refresh_requires_authentication(auth_client):
    response = auth_client.post("/api/auth/session/refresh")

    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "Authentication required."}


def test_api_session_idle_timeout_returns_expired_error(auth_client, monkeypatch):
    auth_client.application.config.update(
        AUTH_IDLE_TIMEOUT_MINUTES=1,
        AUTH_MAX_SESSION_HOURS=12,
    )
    monkeypatch.setattr(session_policy.time, "time", lambda: 10_000)
    _login_stub(auth_client)

    with auth_client.session_transaction() as flask_session:
        flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] = 9_900

    response = auth_client.get("/api/jobs")

    assert response.status_code == 401
    assert response.get_json() == {
        "ok": False,
        "error_code": "AUTH_SESSION_EXPIRED",
        "error": "登入已逾時，請重新登入。",
    }


def test_api_session_absolute_timeout_wins_over_recent_activity(auth_client, monkeypatch):
    auth_client.application.config.update(
        AUTH_IDLE_TIMEOUT_MINUTES=60,
        AUTH_MAX_SESSION_HOURS=1,
    )
    monkeypatch.setattr(session_policy.time, "time", lambda: 10_000)
    _login_stub(auth_client)

    with auth_client.session_transaction() as flask_session:
        flask_session[session_policy.SESSION_LOGIN_AT_KEY] = 6_399
        flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] = 9_999

    response = auth_client.get("/api/jobs")

    assert response.status_code == 401
    assert response.get_json()["error_code"] == "AUTH_SESSION_EXPIRED"


def test_session_expiry_does_not_change_running_job_state(auth_client, monkeypatch):
    job_id = "f" * 32
    job_store.create_job(
        job_id=job_id,
        job_type="ocr_overlay",
        stage="translate",
        status="running",
        worker_id="worker-test",
    )
    try:
        auth_client.application.config.update(
            AUTH_IDLE_TIMEOUT_MINUTES=1,
            AUTH_MAX_SESSION_HOURS=12,
        )
        monkeypatch.setattr(session_policy.time, "time", lambda: 10_000)
        _login_stub(auth_client)
        with auth_client.session_transaction() as flask_session:
            flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] = 9_900

        response = auth_client.get("/api/jobs")

        assert response.status_code == 401
        record = job_store.get_job(job_id)
        assert record is not None
        assert record.status == "running"
        assert record.cancel_requested is False
    finally:
        with job_store.session_scope() as session:
            record = session.get(job_store.JobRecord, job_id)
            if record is not None:
                session.delete(record)


def test_editor_presence_heartbeat_does_not_refresh_idle_activity(auth_app):
    with auth_app.test_request_context("/api/job/job/editor-presence", method="POST"):
        request.url_rule = SimpleNamespace(endpoint="api.editor_presence")
        assert session_policy.is_qualifying_activity() is False


def test_api_get_polling_does_not_refresh_idle_activity(auth_client, monkeypatch):
    auth_client.application.config.update(
        AUTH_IDLE_TIMEOUT_MINUTES=60,
        AUTH_MAX_SESSION_HOURS=12,
    )
    clock = {"value": 10_000}
    monkeypatch.setattr(session_policy.time, "time", lambda: clock["value"])
    _login_stub(auth_client)
    with auth_client.session_transaction() as flask_session:
        flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] = 9_940
    clock["value"] = 10_010

    response = auth_client.get("/api/jobs")

    assert response.status_code == 200
    with auth_client.session_transaction() as flask_session:
        assert flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] == 9_940


def test_session_refresh_updates_last_activity(auth_client, monkeypatch):
    auth_client.application.config.update(
        AUTH_IDLE_TIMEOUT_MINUTES=60,
        AUTH_MAX_SESSION_HOURS=12,
    )
    clock = {"value": 10_000}
    monkeypatch.setattr(session_policy.time, "time", lambda: clock["value"])
    _login_stub(auth_client)
    clock["value"] = 10_120

    response = auth_client.post("/api/auth/session/refresh")

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert response.get_json()["session"]["idle_warning_seconds"] == 300
    with auth_client.session_transaction() as flask_session:
        assert flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] == 10_120


def test_legacy_session_without_lifecycle_metadata_gets_baseline(auth_client, monkeypatch):
    monkeypatch.setattr(session_policy.time, "time", lambda: 10_000)
    _login_stub(auth_client)
    with auth_client.session_transaction() as flask_session:
        flask_session.pop(session_policy.SESSION_LOGIN_AT_KEY, None)
        flask_session.pop(session_policy.SESSION_LAST_ACTIVITY_KEY, None)

    response = auth_client.post("/api/auth/session/refresh")

    assert response.status_code == 200
    with auth_client.session_transaction() as flask_session:
        assert flask_session[session_policy.SESSION_LOGIN_AT_KEY] == 10_000
        assert flask_session[session_policy.SESSION_LAST_ACTIVITY_KEY] == 10_000
