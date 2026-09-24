from __future__ import annotations

import json

import pytest

from app.services import alerts, diagnostics, external_failures


class FakeResponse:
    status_code = 204
    text = ""


@pytest.mark.parametrize(
    ("status_code", "failure_kind"),
    [
        (401, "auth_failed"),
        (403, "permission_denied"),
        (404, "endpoint_not_found"),
        (429, "rate_limit"),
    ],
)
def test_cross_service_failure_contract_normalizes_provider_status_without_leaks(
    status_code, failure_kind
):
    exc = RuntimeError(
        "raw provider response source=document-content token=secret-token "
        "url=https://provider.example/v1?api_key=secret-key"
    )
    exc.status_code = status_code
    exc.code = "provider_error"
    exc.response = type(
        "Response",
        (),
        {"status_code": status_code, "headers": {"x-request-id": "request-123"}},
    )()

    detail = external_failures.external_service_failure_detail(
        stage="translate",
        external_service="openai",
        translation_provider="cloud",
        deployment="doc-prod",
        exc=exc,
    )
    summary = diagnostics.build_safe_diagnostic_summary(
        component="batch.translate",
        detail=detail,
        exc=exc,
        job_id="job-123",
    )
    payload = alerts.build_teams_alert_payload(
        {"APP_ENV": "production", "TEAMS_ALERT_HOST": "host-1"},
        source="batch.translate",
        message="Translation failed",
        job_id="job-123",
        detail=detail,
        now_ts=0,
    )

    assert detail["failure_kind"] == failure_kind
    assert summary["failure_kind"] == failure_kind
    assert payload["failure_kind"] == failure_kind
    serialized = json.dumps(
        {"detail": detail, "summary": summary, "payload": payload},
        ensure_ascii=False,
    )
    for forbidden in (
        "raw provider response",
        "document-content",
        "secret-token",
        "secret-key",
        "traceback",
        "prompt",
    ):
        assert forbidden not in serialized


def test_cross_service_alert_dedup_suppresses_same_failure_but_routes_distinct_failures():
    calls = []
    config = {
        "TEAMS_ALERT_ENABLED": True,
        "TEAMS_ALERT_WEBHOOK_URL": "https://teams.example/webhook",
        "TEAMS_ALERT_DEDUP_SECONDS": 900,
    }
    cache = alerts.AlertDedupCache()

    def fake_post(url, *, json, timeout):
        calls.append(json)
        return FakeResponse()

    base = {
        "external_service": "openai",
        "translation_provider": "cloud",
        "deployment": "doc-prod",
        "failure_kind": "timeout",
        "status_code": 429,
    }
    first = alerts.send_teams_alert(
        config,
        source="batch.translate",
        message="Translation failed",
        job_id="job-1",
        detail=base,
        post=fake_post,
        dedup_cache=cache,
        now=lambda: 1000.0,
    )
    duplicate = alerts.send_teams_alert(
        config,
        source="batch.translate",
        message="Translation failed",
        job_id="job-2",
        detail=base,
        post=fake_post,
        dedup_cache=cache,
        now=lambda: 1100.0,
    )
    distinct_failure = alerts.send_teams_alert(
        config,
        source="batch.translate",
        message="Translation failed",
        job_id="job-3",
        detail={**base, "failure_kind": "permission_denied"},
        post=fake_post,
        dedup_cache=cache,
        now=lambda: 1100.0,
    )
    distinct_component = alerts.send_teams_alert(
        config,
        source="ocr.pipeline",
        message="OCR failed",
        job_id="job-4",
        detail=base,
        post=fake_post,
        dedup_cache=cache,
        now=lambda: 1100.0,
    )

    assert first.sent is True
    assert duplicate.sent is False
    assert duplicate.reason == "deduplicated"
    assert distinct_failure.sent is True
    assert distinct_component.sent is True
    assert len(calls) == 3


def test_teams_delivery_failure_does_not_recurse_or_expose_provider_response():
    calls = []

    def fail_post(*_args, **_kwargs):
        calls.append(True)
        raise RuntimeError(
            "raw webhook response token=secret-token "
            "url=https://example.com/hooks?token=secret-token"
        )

    result = alerts.send_teams_alert(
        {
            "TEAMS_ALERT_ENABLED": True,
            "TEAMS_ALERT_WEBHOOK_URL": "https://teams.example/webhook",
        },
        source="worker.loop",
        message="Worker failure",
        detail={
            "failure_kind": "worker_failure",
            "raw_response": "provider response secret-token",
            "prompt": "source document content",
        },
        post=fail_post,
        dedup_cache=alerts.AlertDedupCache(),
        now=lambda: 1000.0,
    )

    assert result.sent is False
    assert result.reason == "delivery_failed"
    assert calls == [True]
