from __future__ import annotations

import json

import pytest
from sqlalchemy import delete

from app import create_app
from app.config import TestingConfig
from app.services import audit_service, diagnostics, job_store
from tests.db_safety import configure_test_database


@pytest.fixture
def diagnostics_app(monkeypatch):
    configure_test_database(monkeypatch)
    monkeypatch.setattr(TestingConfig, "AUTH_ENABLED", False)
    app = create_app("testing")
    with job_store.session_scope() as session:
        session.execute(delete(job_store.SystemErrorLogRecord))
    return app


def test_safe_diagnostic_summary_allows_only_safe_fields_and_never_uses_exception_text():
    summary = diagnostics.build_safe_diagnostic_summary(
        component="batch.translate",
        job_id="a" * 32,
        exc=RuntimeError("raw provider response: source document content token=secret"),
        detail={
            "stage": "translate",
            "attempt": 3,
            "external_service": "openai",
            "provider": "local",
            "deployment": "doc-prod",
            "error_type": "RuntimeError: secret",
            "status_code": 429,
            "provider_error_code": "rate_limit_exceeded",
            "request_id": "request-123",
            "detail": "request timed out url=https://api.example/v1?token=secret",
            "traceback": "secret stack",
            "prompt": "source document content",
            "raw_response": "provider raw response",
            "api_key": "secret",
        },
    )

    assert summary == {
        "component": "batch.translate",
        "stage": "translate",
        "attempt": 3,
        "failure_kind": "rate_limit",
        "error_type": "RuntimeError",
        "status_code": 429,
        "provider_error_code": "rate_limit_exceeded",
        "request_id": "request-123",
        "external_service": "openai",
        "translation_provider": "local",
        "deployment": "doc-prod",
        "job_id": "a" * 32,
        "detail": "request timed out url=/v1",
    }


def test_record_system_error_persists_only_safe_diagnostic_summary(diagnostics_app):
    with diagnostics_app.app_context():
        assert audit_service.record_system_error(
            "worker.loop",
            "Worker loop failure",
            job_id="b" * 32,
            exc=RuntimeError("raw exception token=secret source text"),
            detail={
                "stage": "dispatch",
                "worker_id": "worker-1",
                "traceback": "secret stack",
                "exception_message": "raw exception token=secret",
                "raw_response": "provider raw response",
            },
        ) is True

    with job_store.session_scope() as session:
        row = session.query(job_store.SystemErrorLogRecord).one()

    payload = json.loads(row.detail_json or "{}")
    serialized = json.dumps(payload, ensure_ascii=False)
    assert payload == {
        "component": "worker.loop",
        "stage": "dispatch",
        "failure_kind": "unknown",
        "error_type": "RuntimeError",
        "job_id": "b" * 32,
    }
    assert row.error_type == "RuntimeError"
    assert "secret" not in serialized
    assert "raw response" not in serialized
    assert "traceback" not in serialized


def test_record_system_error_uses_minimum_safe_summary_when_builder_fails(diagnostics_app, monkeypatch):
    def fail_builder(**_kwargs):
        raise RuntimeError("diagnostics token=secret")

    monkeypatch.setattr(diagnostics, "build_safe_diagnostic_summary", fail_builder)

    with diagnostics_app.app_context():
        assert audit_service.record_system_error(
            "batch.translate",
            "Batch translate failed",
            job_id="c" * 32,
            exc=RuntimeError("provider raw response"),
        ) is True

    with job_store.session_scope() as session:
        row = session.query(job_store.SystemErrorLogRecord).one()

    assert json.loads(row.detail_json or "{}") == {
        "component": "batch.translate",
        "failure_kind": "unknown",
        "error_type": "diagnostics_failure",
        "job_id": "c" * 32,
    }


def test_record_system_error_removes_request_query_from_persisted_row(diagnostics_app):
    with diagnostics_app.test_request_context("/jobs/123?token=secret"):
        assert audit_service.record_system_error("worker.loop", "Worker loop failure") is True

    with job_store.session_scope() as session:
        row = session.query(job_store.SystemErrorLogRecord).one()

    assert row.request_path == "/jobs/123"
