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
