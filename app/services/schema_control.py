from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import inspect

from . import auth_store, job_store

SCHEMA_GROUPS: dict[str, tuple[str, ...]] = {
    "jobs": ("jobs", "job_artifacts", "job_events", "editor_presence", "document_templates"),
    "logs": ("audit_logs", "system_error_logs"),
    "translation_memory": ("translation_memory_entries",),
    "department_glossary": ("department_glossary_libraries", "department_glossary_entries", "department_glossary_term_variants", "glossary_audit_events"),
    "auth": ("users", "roles", "user_roles"),
    "glossary_classification": ("glossary_classification_previews", "glossary_classification_preview_items"),
}

REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "jobs": (
        "job_id",
        "job_type",
        "status",
        "stage",
        "progress",
        "job_name",
        "owner_work_id",
        "target_lang",
        "document_mode",
        "payload_json",
        "error_message",
        "cancel_requested",
        "retry_count",
        "worker_id",
        "started_at",
        "completed_at",
        "created_at",
        "updated_at",
    ),
    "job_artifacts": ("id", "job_id", "artifact_type", "file_path", "created_at"),
    "job_events": ("id", "job_id", "event_type", "stage", "message", "created_at"),
    "editor_presence": (
        "job_id",
        "work_id",
        "display_name",
        "remote_addr",
        "user_agent",
        "created_at",
        "last_seen_at",
    ),
    "audit_logs": ("id", "created_at", "action", "work_id", "detail_json", "job_id", "request_path", "remote_addr"),
    "system_error_logs": ("id", "created_at", "level", "component", "message", "error_type", "detail_json", "job_id", "request_path", "remote_addr"),
    "document_templates": (
        "template_id",
        "name",
        "display_name",
        "owner_work_id",
        "source_job_id",
        "status",
        "payload_json",
        "created_at",
        "updated_at",
    ),
    "translation_memory_entries": (
        "id",
        "source_text",
        "source_normalized",
        "source_hash",
        "target_text",
        "source_lang",
        "target_lang",
        "document_mode",
        "status",
        "source",
        "source_job_id",
        "source_metadata_json",
        "notes",
        "exact_reuse_count",
        "reference_count",
        "created_at",
        "updated_at",
        "last_used_at",
        "last_referenced_at",
    ),
    "department_glossary_libraries": (
        "id",
        "code",
        "name",
        "department_code",
        "is_default",
        "is_active",
        "created_at",
        "updated_at",
    ),
    "department_glossary_entries": (
        "id",
        "library_id",
        "source_lang",
        "target_lang",
        "source_term",
        "target_term",
        "validation_type",
        "status",
        "classification_source",
        "classification_status",
        "suggested_validation_type",
        "classification_reason",
        "classifier_model",
        "classified_at",
        "priority",
        "notes",
        "created_by_work_id",
        "updated_by_work_id",
        "created_at",
        "updated_at",
    ),
    "glossary_classification_previews": (
        "preview_id", "library_id", "owner_work_id", "job_id", "status",
        "total_count", "completed_count", "expires_at", "created_at", "updated_at",
    ),
    "glossary_classification_preview_items": (
        "id", "preview_id", "item_id", "row_number", "source_term", "target_term",
        "strict_required", "status", "validation_type", "suggested_validation_type",
        "classification_source", "classification_status", "classification_reason",
        "classifier_model", "suggested_variants_json", "approved_variants_json",
                "classifier_model", "reviewed_validation_type", "reviewed_at", "error_message",
        "created_at", "updated_at",
    ),
    "department_glossary_term_variants": (
        "id", "entry_id", "library_id", "source_lang", "target_lang",
        "approved_variant", "status", "reviewed_by_work_id", "reviewed_at",
        "created_at", "updated_at",
    ),
    "glossary_audit_events": (
        "id",
        "created_at",
        "actor_work_id",
        "action",
        "target_type",
        "target_id",
        "before_json",
        "after_json",
    ),
    "users": ("id", "work_id", "display_name", "email", "is_active", "created_at", "last_login_at"),
    "roles": ("id", "name"),
    "user_roles": ("user_id", "role_id"),
}


def auto_schema_management_enabled(app) -> bool:
    return bool(app.config.get("AUTO_SCHEMA_MANAGEMENT", True))


def _engine():
    engine = getattr(job_store, "_engine", None)
    if engine is None:
        raise RuntimeError("Database engine not initialized.")
    return engine


def existing_tables() -> set[str]:
    engine = _engine()
    inspector = inspect(engine)
    return {name.lower() for name in inspector.get_table_names(schema=job_store.inspection_schema(engine))}


def tables_exist(*table_names: str) -> bool:
    tables = existing_tables()
    return all(table.lower() in tables for table in table_names)


def required_schema_groups(app) -> dict[str, tuple[str, ...]]:
    groups = {
        "jobs": SCHEMA_GROUPS["jobs"],
        "logs": SCHEMA_GROUPS["logs"],
        "translation_memory": SCHEMA_GROUPS["translation_memory"],
        "department_glossary": SCHEMA_GROUPS["department_glossary"],
        "glossary_classification": SCHEMA_GROUPS["glossary_classification"],
    }
    if app.config.get("AUTH_ENABLED", False):
        groups["auth"] = SCHEMA_GROUPS["auth"]
    return groups


def missing_schema_groups(app, table_groups: Mapping[str, tuple[str, ...]] | None = None) -> dict[str, list[str]]:
    groups = dict(table_groups or required_schema_groups(app))
    tables = existing_tables()
    missing: dict[str, list[str]] = {}
    for group_name, required_tables in groups.items():
        absent = [table for table in required_tables if table.lower() not in tables]
        if absent:
            missing[group_name] = absent
    return missing


def missing_columns(table_groups: Mapping[str, tuple[str, ...]] | None = None) -> dict[str, list[str]]:
    groups = dict(table_groups or SCHEMA_GROUPS)
    engine = _engine()
    inspector = inspect(engine)
    schema = job_store.inspection_schema(engine)
    tables = existing_tables()
    missing: dict[str, list[str]] = {}
    for required_tables in groups.values():
        for table in required_tables:
            if table.lower() not in tables:
                continue
            existing = {col["name"].lower() for col in inspector.get_columns(table, schema=schema)}
            absent = [column for column in REQUIRED_COLUMNS.get(table, ()) if column.lower() not in existing]
            if absent:
                missing[table] = absent
    return missing


def ensure_auto_schema(app) -> None:
    if not auto_schema_management_enabled(app):
        return
    engine = _engine()
    job_store.ensure_database_schema(engine)
    job_store.Base.metadata.create_all(bind=engine, checkfirst=True)
    auth_store.ensure_auth_schema()
