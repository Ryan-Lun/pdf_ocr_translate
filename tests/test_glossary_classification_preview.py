from pytest import raises

from app.services import glossary, glossary_classification_preview as preview_service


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
