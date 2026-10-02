from types import SimpleNamespace
from uuid import uuid4

from pytest import raises

from app.services import (
    alerts,
    glossary,
    glossary_classification_preview as preview_service,
    job_handlers,
    job_store,
    state,
)


def _items(count=3):
    return [{"cn": f"詞彙{i}", "en": f"Term {i}"} for i in range(count)]


def test_preview_classifies_only_pending_items_in_batches(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()
    calls = []

    def fake_classifier(**kwargs):
        calls.append(kwargs["source_term"])
        return {
            "validation_type": "lexical_required",
            "suggested_validation_type": "lexical_required",
            "classification_source": "ai",
            "classification_status": "succeeded",
            "classification_reason": "technical term",
            "classifier_model": "test-model",
        }

    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", fake_classifier)
    created = preview_service.create_preview(
        library_id=library.library_id,
        owner_work_id="owner-a",
        items=[{"cn": "固定", "en": "Fixed", "strict_required": True}, *_items(55)],
    )
    preview_service.classify_preview(created["id"], library_name=library.name, department_code=library.department_code)
    result = preview_service.get_preview(created["id"], "owner-a")

    assert result["status"] == "completed"
    assert result["completed_count"] == 56
    assert len(calls) == 55
    assert result["counts"]["manual_strict"] == 1
    assert result["counts"]["ai_lexical"] == 55


def test_preview_rejects_owner_scope_and_keeps_legacy_manual(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()
    calls = []
    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", lambda **kwargs: calls.append(kwargs) or {})
    created = preview_service.create_preview(
        library_id=library.library_id,
        owner_work_id="owner-a",
        items=[
            {"cn": "既有", "en": "Existing", "validation_type": "lexical_required"},
            {"cn": "衝突", "en": "Conflict", "strict_required": True, "validation_type": "reference_only"},
        ],
    )
    result = preview_service.get_preview(created["id"], "owner-a")

    assert result["items"][0]["status"] == "manual"
    assert result["items"][1]["status"] == "invalid"
    assert calls == []
    try:
        preview_service.get_preview(created["id"], "owner-b")
    except ValueError as exc:
        assert "not found" in str(exc).lower()
    else:
        raise AssertionError("preview must be isolated by owner")


def test_review_requires_explicit_strict_downgrade_confirmation_and_audits(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()
    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", lambda **kwargs: {
        "validation_type": "lexical_required",
        "classification_source": "ai",
        "classification_status": "succeeded",
    })
    created = preview_service.create_preview(
        library_id=library.library_id, owner_work_id="owner-review",
        items=[{"cn": "嚴格詞", "en": "Strict Term", "strict_required": True}, {"cn": "一般詞", "en": "Normal Term"}],
    )
    preview_service.classify_preview(created["id"], library_name=library.name, department_code=library.department_code)
    with raises(ValueError, match="Explicit confirmation"):
        preview_service.review_item(created["id"], "item_000001", "owner-review", "lexical_required")
    item = preview_service.review_item(
        created["id"], "item_000001", "owner-review", "lexical_required",
        confirm_strict_downgrade=True,
    )
    assert item["reviewed_validation_type"] == "lexical_required"
    events = glossary.list_glossary_audit_events(action="classification_preview_review")
    assert any(event["after"]["reviewed_validation_type"] == "lexical_required" for event in events)


def test_discard_blocks_apply_and_allows_new_preview(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()
    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", lambda **kwargs: {
        "validation_type": "lexical_required",
        "classification_source": "ai",
        "classification_status": "succeeded",
    })
    created = preview_service.create_preview(
        library_id=library.library_id, owner_work_id="owner-discard",
        items=[{"cn": "捨棄詞", "en": "Discarded Term"}],
    )
    preview_service.classify_preview(created["id"], library_name=library.name, department_code=library.department_code)
    preview_service.discard_preview(created["id"], "owner-discard")
    with raises(ValueError, match="not found"):
        preview_service.get_preview(created["id"], "owner-discard")
    with raises(ValueError, match="not found"):
        preview_service.apply_preview(created["id"], "owner-discard")
    replacement = preview_service.create_preview(
        library_id=library.library_id, owner_work_id="owner-discard",
        items=[{"cn": "新詞", "en": "New Term"}],
    )
    assert replacement["id"] != created["id"]


def test_apply_uses_saved_classification_and_audits_each_entry(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()
    calls = []

    def fake_classifier(**kwargs):
        calls.append(kwargs["source_term"])
        return {
            "validation_type": "lexical_required",
            "classification_source": "ai",
            "classification_status": "succeeded",
        }

    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", fake_classifier)
    created = preview_service.create_preview(
        library_id=library.library_id, owner_work_id="owner-apply",
        items=[{"cn": "套用詞", "en": "Applied Term"}],
    )
    preview_service.classify_preview(created["id"], library_name=library.name, department_code=library.department_code)
    applied = preview_service.apply_preview(created["id"], "owner-apply")
    assert applied == 1
    assert calls == ["套用詞"]
    entries = glossary.load_department_glossary_items(library.library_id)
    assert any(entry["cn"] == "套用詞" for entry in entries)
    events = glossary.list_glossary_audit_events(action="classification_preview_apply")
    assert any(event["after"].get("preview_id") == created["id"] for event in events)

def test_preview_requires_human_approval_before_persisting_variants(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()

    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", lambda **kwargs: {
        "validation_type": "lexical_required",
        "suggested_validation_type": "lexical_required",
        "classification_source": "ai",
        "classification_status": "succeeded",
        "classification_reason": "詞形建議",
        "suggested_variants": [{"term": "records", "kind": "inflection"}, {"term": "recorded", "kind": "inflection"}, {"term": "define", "kind": "derivation"}],
    })
    created = preview_service.create_preview(
        library_id=library.library_id, owner_work_id="owner-variants",
        items=[{"cn": "紀錄", "en": "Record"}],
    )
    preview_service.classify_preview(
        created["id"], library_name=library.name,
        department_code=library.department_code,
    )
    classified = preview_service.get_preview(created["id"], "owner-variants")
    assert classified["items"][0]["suggested_variants"] == [{"term": "records", "kind": "inflection"}, {"term": "recorded", "kind": "inflection"}, {"term": "define", "kind": "derivation"}]
    assert classified["items"][0]["approved_variants"] == []

    preview_service.review_item(
        created["id"], "item_000001", "owner-variants",
        "lexical_required", approved_variants=["records"],
    )
    preview_service.apply_preview(created["id"], "owner-variants")
    entries = glossary.list_department_glossary_entries(library.library_id)
    entry = next(entry for entry in entries if entry.source_term == "紀錄")
    assert entry.approved_variants == ("records",)


def test_classification_fallback_preserves_preview_for_review_and_apply(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()

    def fail_classifier(**_kwargs):
        raise RuntimeError("provider response must not leak")

    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", fail_classifier)
    created = preview_service.create_preview(
        library_id=library.library_id,
        owner_work_id="owner-fallback",
        items=[{"cn": "失敗詞", "en": "Fallback Term"}],
    )

    preview_service.classify_preview(
        created["id"], library_name=library.name, department_code=library.department_code
    )
    classified = preview_service.get_preview(created["id"], "owner-fallback")

    assert classified["status"] == preview_service.PREVIEW_STATUS_COMPLETED
    assert classified["counts"]["fallback"] == 1
    assert classified["items"][0]["status"] == preview_service.ITEM_STATUS_FAILED
    assert classified["items"][0]["validation_type"] == glossary.VALIDATION_TYPE_LEXICAL_REQUIRED
    assert preview_service.apply_preview(created["id"], "owner-fallback") == 1


def test_classification_job_records_one_safe_aggregated_alert_for_preview_fallbacks(
    app, tmp_path, monkeypatch
):
    library = glossary.get_or_create_default_department_glossary()
    job_id = uuid4().hex
    job_store.create_job(
        job_id=job_id,
        job_type="glossary_classification",
        stage="running",
        status="running",
        payload={},
    )

    def fail_classifier(**_kwargs):
        raise RuntimeError("raw provider response: secret-token")

    calls = []
    monkeypatch.setattr(preview_service.glossary_classifier, "classify_single_entry", fail_classifier)
    monkeypatch.setattr(
        job_handlers.audit_service,
        "record_system_error",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    created = preview_service.create_preview(
        library_id=library.library_id,
        owner_work_id="owner-alert",
        job_id=job_id,
        items=[{"cn": "詞彙甲", "en": "Term A"}, {"cn": "詞彙乙", "en": "Term B"}],
    )
    context = job_handlers.JobContext(
        job_id=job_id,
        record=SimpleNamespace(cancel_requested=False, status="running"),
        job_dir=tmp_path,
        payload={"preview_id": created["id"]},
    )

    job_handlers.GlossaryClassificationJobHandler().handle(context)

    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == (
        "glossary.classification",
        "Glossary classification retries exhausted; lexical fallback applied.",
    )
    assert kwargs["job_id"] == job_id
    assert kwargs["detail"] == {
        "stage": "glossary_classification",
        "external_service": "openai",
        "failure_kind": "provider_unavailable",
        "translation_provider": "cloud",
        "deployment": state.WORD_TRANSLATE_MODEL,
        "preview_id": created["id"],
        "library_id": library.library_id,
        "fallback_count": 2,
    }
    assert "secret-token" not in str(kwargs)


def test_classification_alert_payload_keeps_only_safe_aggregate_metadata():
    payload = alerts.build_teams_alert_payload(
        {"APP_ENV": "testing"},
        source="glossary.classification",
        message="Glossary classification retries exhausted; lexical fallback applied.",
        detail={
            "preview_id": "preview-123",
            "library_id": 7,
            "fallback_count": 2,
            "failure_kind": "classifier_retry_exhausted",
            "raw_response": "secret-token",
            "prompt": "do not expose",
        },
        now_ts=0,
    )

    assert payload["preview_id"] == "preview-123"
    assert payload["library_id"] == "7"
    assert payload["fallback_count"] == "2"
    assert payload["failure_kind"] == "provider_unavailable"
    assert "raw_response" not in payload
    assert "prompt" not in payload
