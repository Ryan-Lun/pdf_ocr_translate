from datetime import timedelta

from app.services import glossary, glossary_classification_preview as preview_service


def test_typed_glossary_validation_keeps_strict_lexical_and_reference_boundaries():
    entries = [
        ("型號", "Model No.", "strict_required"),
        ("紀錄", "record", "lexical_required"),
        ("注意事項", "Precaution", "reference_only"),
    ]
    application = glossary.apply_required_glossary_terms(
        "型號、紀錄與注意事項", entries, source_lang="zh", target_lang="en"
    )

    assert [term.target for term in application.required_terms] == ["Model No."]
    assert [term.target for term in application.lexical_terms] == ["record"]
    assert [term.target for term in application.reference_terms] == ["Precaution"]

    outcome = glossary.evaluate_glossary_validation(
        "The record was updated.", application
    )

    assert outcome.strict_missing == ("Model No.",)
    assert outcome.soft_misses == ()
    assert [term.target for term in outcome.reference_only_hits] == ["Precaution"]


def test_department_glossary_entries_remain_scoped_to_the_selected_library(app):
    first = glossary.get_or_create_department_glossary_library(
        code="scope-first", name="First", department_code="F"
    )
    second = glossary.get_or_create_department_glossary_library(
        code="scope-second", name="Second", department_code="S"
    )
    glossary.upsert_department_glossary_entry(
        library_id=first.library_id,
        source_lang="zh",
        target_lang="en",
        source_term="外觀",
        target_term="Appearance",
    )
    glossary.upsert_department_glossary_entry(
        library_id=second.library_id,
        source_lang="zh",
        target_lang="en",
        source_term="外觀",
        target_term="Exterior",
    )

    assert glossary.load_department_glossary_pairs(first.library_id) == [("外觀", "Appearance")]
    assert glossary.load_department_glossary_pairs(second.library_id) == [("外觀", "Exterior")]


def test_expired_preview_is_failed_and_no_longer_blocks_a_new_preview(app, monkeypatch):
    library = glossary.get_or_create_default_department_glossary()
    created = preview_service.create_preview(
        library_id=library.library_id,
        owner_work_id="owner-expiry",
        items=[{"cn": "過期詞", "en": "Expired Term"}],
    )
    future = preview_service._now() + preview_service.PREVIEW_TTL + timedelta(seconds=1)
    monkeypatch.setattr(preview_service, "_now", lambda: future)

    expired = preview_service.get_preview(created["id"], "owner-expiry")
    replacement = preview_service.create_preview(
        library_id=library.library_id,
        owner_work_id="owner-expiry",
        items=[{"cn": "新詞", "en": "Replacement Term"}],
    )

    assert expired["status"] == preview_service.PREVIEW_STATUS_FAILED
    assert replacement["id"] != created["id"]
