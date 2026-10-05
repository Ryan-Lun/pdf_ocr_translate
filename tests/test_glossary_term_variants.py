from app.services import glossary


def test_sql_approved_variants_are_scoped_and_used_for_lexical_validation(app):
    library = glossary.get_or_create_department_glossary_library(
        code="variant-test", name="Variant Test", department_code="VT"
    )
    entry_id = glossary.upsert_department_glossary_entry(
        library_id=library.library_id,
        source_lang="zh",
        target_lang="en",
        source_term="記錄",
        target_term="record",
        validation_type=glossary.VALIDATION_TYPE_LEXICAL_REQUIRED,
    )
    glossary.upsert_department_glossary_term_variant(
        entry_id=entry_id,
        library_id=library.library_id,
        approved_variant="records",
        reviewed_by_work_id="reviewer",
    )

    entries = glossary.list_department_glossary_entries(library.library_id, active_only=True)
    assert entries[0].approved_variants == ("records",)
    application = glossary.apply_required_glossary_terms(
        "記錄", entries, source_lang="zh", target_lang="en"
    )
    accepted = glossary.evaluate_glossary_validation("The records were updated.", application)
    rejected = glossary.evaluate_glossary_validation("The recorded data was updated.", application)
    assert accepted.soft_misses == ()
    assert rejected.soft_misses[0].target == "record"


def test_strict_glossary_terms_reject_variant_storage(app):
    library = glossary.get_or_create_department_glossary_library(
        code="strict-variant-test", name="Strict Variant Test", department_code="SVT"
    )
    entry_id = glossary.upsert_department_glossary_entry(
        library_id=library.library_id,
        source_lang="zh",
        target_lang="en",
        source_term="型號",
        target_term="Model No.",
        validation_type=glossary.VALIDATION_TYPE_STRICT_REQUIRED,
    )
    try:
        glossary.upsert_department_glossary_term_variant(
            entry_id=entry_id,
            library_id=library.library_id,
            approved_variant="Model Nos.",
            reviewed_by_work_id="reviewer",
        )
    except ValueError as exc:
        assert "lexical_required" in str(exc)
    else:
        raise AssertionError("strict_required terms must not accept variants")
