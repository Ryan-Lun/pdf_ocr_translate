from __future__ import annotations

import json
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import delete, select

from . import diagnostics, glossary, glossary_classifier, job_store

PREVIEW_STATUS_QUEUED = "queued"
PREVIEW_STATUS_RUNNING = "running"
PREVIEW_STATUS_COMPLETED = "completed"
PREVIEW_STATUS_FAILED = "failed"
PREVIEW_STATUS_APPLIED = "applied"
PREVIEW_STATUS_DISCARDED = "discarded"
ITEM_STATUS_PENDING = "pending"
ITEM_STATUS_CLASSIFIED = "classified"
ITEM_STATUS_MANUAL = "manual"
ITEM_STATUS_INVALID = "invalid"
ITEM_STATUS_DUPLICATE = "duplicate"
ITEM_STATUS_FAILED = "failed"
BATCH_SIZE = 50
PREVIEW_TTL = timedelta(hours=24)


def _now():
    return job_store.utcnow()


def _clean(value: object) -> str:
    return " ".join(str(value or "").split()).strip()


VARIANT_KINDS = frozenset({"inflection", "derivation"})


def _json_list(value: object) -> list[object]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return []
    return list(value) if isinstance(value, (list, tuple)) else []


def _variant_list(value: object) -> list[str]:
    variants, seen = [], set()
    for raw in _json_list(value):
        term = _clean(raw.get("term") if isinstance(raw, dict) else raw)
        key = term.casefold()
        if term and key not in seen and len(term) <= 500:
            variants.append(term)
            seen.add(key)
    return variants[:12]


def _suggested_variant_list(value: object) -> list[dict[str, str]]:
    variants, seen = [], set()
    for raw in _json_list(value):
        if isinstance(raw, dict):
            term = _clean(raw.get("term"))
            kind = _clean(raw.get("kind")).lower()
        else:
            term, kind = _clean(raw), "inflection"
        key = term.casefold()
        if term and key not in seen and len(term) <= 500 and kind in VARIANT_KINDS:
            variants.append({"term": term, "kind": kind})
            seen.add(key)
    return variants[:12]


def _variants_json(value: object) -> str | None:
    variants = _variant_list(value)
    return json.dumps(variants, ensure_ascii=False) if variants else None


def _suggested_variants_json(value: object) -> str | None:
    variants = _suggested_variant_list(value)
    return json.dumps(variants, ensure_ascii=False) if variants else None


def _stored_variants(value: object) -> list[str]:
    return _variant_list(value)


def _stored_suggested_variants(value: object) -> list[dict[str, str]]:
    return _suggested_variant_list(value)


def _item_payload(item):
    return {
        "id": item.item_id, "row_number": item.row_number,
        "source_term": item.source_term, "target_term": item.target_term,
        "strict_required": bool(item.strict_required), "status": item.status,
        "validation_type": item.validation_type,
        "suggested_validation_type": item.suggested_validation_type,
        "classification_source": item.classification_source,
        "classification_status": item.classification_status,
        "classification_reason": item.classification_reason,
        "classifier_model": item.classifier_model,
        "suggested_variants": _stored_suggested_variants(item.suggested_variants_json),
        "approved_variants": _stored_variants(item.approved_variants_json),
        "reviewed_validation_type": item.reviewed_validation_type,
        "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else None,
        "error_message": item.error_message,
    }


def _preview_payload(preview, items):
    counts = {
        "total": preview.total_count,
        "completed": preview.completed_count,
        "manual_strict": sum(1 for item in items if item.status == ITEM_STATUS_MANUAL),
        "ai_lexical": sum(1 for item in items if item.validation_type == glossary.VALIDATION_TYPE_LEXICAL_REQUIRED and item.classification_source == glossary_classifier.CLASSIFICATION_SOURCE_AI),
        "ai_reference_only": sum(1 for item in items if item.validation_type == glossary.VALIDATION_TYPE_REFERENCE_ONLY),
        "fallback": sum(1 for item in items if item.classification_source == glossary_classifier.CLASSIFICATION_SOURCE_FALLBACK),
        "invalid": sum(1 for item in items if item.status == ITEM_STATUS_INVALID),
        "duplicate": sum(1 for item in items if item.status == ITEM_STATUS_DUPLICATE),
    }
    return {
        "id": preview.preview_id, "library_id": preview.library_id,
        "owner_work_id": preview.owner_work_id, "job_id": preview.job_id,
        "status": preview.status, "total_count": preview.total_count,
        "completed_count": preview.completed_count,
        "expires_at": preview.expires_at.isoformat(), "counts": counts,
        "items": [_item_payload(item) for item in items],
    }


def _get_preview(session, preview_id: str, owner_work_id: str, include_all: bool = False):
    preview = session.get(job_store.GlossaryClassificationPreviewRecord, preview_id)
    if preview is None or (not include_all and preview.owner_work_id != owner_work_id):
        raise ValueError("Classification preview not found.")
    if preview.expires_at < _now() and preview.status not in {
        PREVIEW_STATUS_APPLIED,
        PREVIEW_STATUS_FAILED,
        PREVIEW_STATUS_DISCARDED,
    }:
        preview.status = PREVIEW_STATUS_FAILED
        preview.updated_at = _now()
    return preview


def get_preview(preview_id: str, owner_work_id: str, *, include_all: bool = False):
    with job_store.session_scope() as session:
        preview = _get_preview(session, preview_id, owner_work_id, include_all)
        items = list(session.scalars(select(job_store.GlossaryClassificationPreviewItemRecord).where(job_store.GlossaryClassificationPreviewItemRecord.preview_id == preview_id).order_by(job_store.GlossaryClassificationPreviewItemRecord.row_number)).all())
        return _preview_payload(preview, items)


def create_preview(*, library_id: int, owner_work_id: str, items: list[dict[str, object]], job_id: str | None = None):
    now = _now()
    preview_id = uuid4().hex
    normalized, seen = [], set()
    for row_number, raw in enumerate(items, start=1):
        raw = raw if isinstance(raw, dict) else {}
        source, target = _clean(raw.get("source_term") or raw.get("cn")), _clean(raw.get("target_term") or raw.get("en"))
        marker = raw.get("strict_required")
        strict = marker is True or str(marker).strip().lower() in {"1", "true", "yes", "on"}
        legacy_type = _clean(raw.get("validation_type"))
        if legacy_type == glossary.VALIDATION_TYPE_REFERENCE_ONLY:
            legacy_type = glossary.VALIDATION_TYPE_LEXICAL_REQUIRED
        status, error = (ITEM_STATUS_MANUAL if strict else ITEM_STATUS_PENDING), None
        validation_type = glossary.VALIDATION_TYPE_STRICT_REQUIRED if strict else None
        source_kind = glossary_classifier.CLASSIFICATION_SOURCE_MANUAL if strict else None
        classification_status = glossary_classifier.CLASSIFICATION_STATUS_MANUAL if strict else None
        if not source or not target:
            status, error = ITEM_STATUS_INVALID, "source_term and target_term are required."
        elif source in seen:
            status, error = ITEM_STATUS_DUPLICATE, "Duplicate source_term in upload."
        elif legacy_type and legacy_type not in glossary.VALIDATION_TYPES:
            status, error = ITEM_STATUS_INVALID, "Unsupported validation_type."
        elif legacy_type and strict != (legacy_type == glossary.VALIDATION_TYPE_STRICT_REQUIRED):
            status, error = ITEM_STATUS_INVALID, "strict_required conflicts with validation_type."
        elif legacy_type:
            strict = legacy_type == glossary.VALIDATION_TYPE_STRICT_REQUIRED
            validation_type = legacy_type
            source_kind = glossary_classifier.CLASSIFICATION_SOURCE_MANUAL
            classification_status = glossary_classifier.CLASSIFICATION_STATUS_MANUAL
            status = ITEM_STATUS_MANUAL
        else:
            seen.add(source)
        if source and source not in seen:
            seen.add(source)
        normalized.append({
            "item_id": f"item_{row_number:06d}", "row_number": row_number,
            "source_term": source or None, "target_term": target or None,
            "strict_required": strict, "status": status,
            "validation_type": validation_type,
            "classification_source": source_kind,
            "classification_status": classification_status,
            "error_message": error,
            "suggested_variants_json": None,
            "approved_variants_json": None,
        })
    with job_store.session_scope() as session:
        active = session.scalars(select(job_store.GlossaryClassificationPreviewRecord).where(
            job_store.GlossaryClassificationPreviewRecord.library_id == int(library_id),
            job_store.GlossaryClassificationPreviewRecord.status.in_([
                PREVIEW_STATUS_QUEUED,
                PREVIEW_STATUS_RUNNING,
                PREVIEW_STATUS_COMPLETED,
            ]),
            job_store.GlossaryClassificationPreviewRecord.expires_at > now,
        )).first()
        if active is not None:
            raise ValueError("An active classification preview already exists for this library.")
        preview = job_store.GlossaryClassificationPreviewRecord(
            preview_id=preview_id, library_id=int(library_id), owner_work_id=owner_work_id,
            job_id=job_id, status=PREVIEW_STATUS_QUEUED, total_count=len(normalized),
            completed_count=sum(1 for row in normalized if row["status"] in {ITEM_STATUS_MANUAL, ITEM_STATUS_INVALID, ITEM_STATUS_DUPLICATE}),
            expires_at=now + PREVIEW_TTL, created_at=now, updated_at=now,
        )
        session.add(preview)
        for row in normalized:
            session.add(job_store.GlossaryClassificationPreviewItemRecord(preview_id=preview_id, created_at=now, updated_at=now, **row))
        session.flush()
        items_in_db = list(session.scalars(select(job_store.GlossaryClassificationPreviewItemRecord).where(job_store.GlossaryClassificationPreviewItemRecord.preview_id == preview_id).order_by(job_store.GlossaryClassificationPreviewItemRecord.row_number)).all())
        return _preview_payload(preview, items_in_db)


def classify_preview(preview_id: str, *, library_name: str, department_code: str) -> None:
    with job_store.session_scope() as session:
        preview = session.get(job_store.GlossaryClassificationPreviewRecord, preview_id)
        if preview is None:
            raise ValueError("Classification preview not found.")
        if preview.status in {PREVIEW_STATUS_DISCARDED, PREVIEW_STATUS_APPLIED}:
            return
        preview.status, preview.updated_at = PREVIEW_STATUS_RUNNING, _now()
    while True:
        with job_store.session_scope() as session:
            preview = session.get(job_store.GlossaryClassificationPreviewRecord, preview_id)
            if preview is None:
                return
            if preview.status in {PREVIEW_STATUS_DISCARDED, PREVIEW_STATUS_APPLIED}:
                return
            items = list(session.scalars(select(job_store.GlossaryClassificationPreviewItemRecord).where(job_store.GlossaryClassificationPreviewItemRecord.preview_id == preview_id, job_store.GlossaryClassificationPreviewItemRecord.status == ITEM_STATUS_PENDING).order_by(job_store.GlossaryClassificationPreviewItemRecord.row_number).limit(BATCH_SIZE)).all())
            if not items:
                preview.status, preview.completed_count, preview.updated_at = PREVIEW_STATUS_COMPLETED, preview.total_count, _now()
                return
            for item in items:
                try:
                    result = glossary_classifier.classify_single_entry(source_term=item.source_term or "", target_term=item.target_term or "", source_lang="zh", target_lang="en", library_name=library_name, department_code=department_code)
                    item.validation_type, item.suggested_validation_type = result["validation_type"], result.get("suggested_validation_type")
                    item.classification_source, item.classification_status = result.get("classification_source"), result.get("classification_status")
                    item.classification_reason, item.classifier_model = result.get("classification_reason"), result.get("classifier_model")
                    item.suggested_variants_json = _suggested_variants_json(result.get("suggested_variants"))
                    item.approved_variants_json = None
                    item.status = ITEM_STATUS_CLASSIFIED
                except Exception as exc:
                    item.validation_type = glossary.VALIDATION_TYPE_LEXICAL_REQUIRED
                    item.classification_source, item.classification_status = glossary_classifier.CLASSIFICATION_SOURCE_FALLBACK, glossary_classifier.CLASSIFICATION_STATUS_FAILED
                    item.classification_reason, item.status, item.error_message = "Classification failed; lexical-required fallback applied.", ITEM_STATUS_FAILED, diagnostics.sanitize_message(exc, maximum_length=500)
                item.updated_at = _now()
                preview.completed_count += 1
            preview.updated_at = _now()


def review_item(
    preview_id: str,
    item_id: str,
    owner_work_id: str,
    validation_type: str,
    *,
    confirm_strict_downgrade: bool = False,
    approved_variants: list[str] | None = None,
    include_all: bool = False,
):
    if validation_type not in glossary.VALIDATION_TYPES:
        raise ValueError("Unsupported validation_type.")
    with job_store.session_scope() as session:
        preview = _get_preview(session, preview_id, owner_work_id, include_all)
        if preview.status != PREVIEW_STATUS_COMPLETED:
            raise ValueError("Classification preview must be completed before review.")
        item = session.scalars(select(job_store.GlossaryClassificationPreviewItemRecord).where(job_store.GlossaryClassificationPreviewItemRecord.preview_id == preview_id, job_store.GlossaryClassificationPreviewItemRecord.item_id == item_id)).first()
        if item is None:
            raise ValueError("Classification preview item not found.")
        if item.status in {ITEM_STATUS_INVALID, ITEM_STATUS_DUPLICATE}:
            raise ValueError("Invalid or duplicate preview items cannot be reviewed.")
        if item.strict_required and validation_type != glossary.VALIDATION_TYPE_STRICT_REQUIRED and not confirm_strict_downgrade:
            raise ValueError("Explicit confirmation is required to downgrade strict_required.")
        if approved_variants is not None:
            suggested = {variant["term"].casefold(): variant["term"] for variant in _stored_suggested_variants(item.suggested_variants_json)}
            selected = _variant_list(approved_variants)
            if any(variant.casefold() not in suggested for variant in selected):
                raise ValueError("Approved variants must come from the AI suggestions.")
            item.approved_variants_json = _variants_json(selected)
        before = _item_payload(item)
        now = _now()
        item.reviewed_validation_type, item.reviewed_at, item.updated_at = validation_type, now, now
        item.status = ITEM_STATUS_MANUAL
        item.classification_source = glossary_classifier.CLASSIFICATION_SOURCE_MANUAL
        item.classification_status = glossary_classifier.CLASSIFICATION_STATUS_MANUAL
        glossary._record_glossary_audit_event(
            session, action="classification_preview_review",
            target_type="classification_preview_item", target_id=item.id,
            before=before, after=_item_payload(item), actor_work_id=owner_work_id, created_at=now,
        )
        return _item_payload(item)


def apply_preview(preview_id: str, owner_work_id: str, *, include_all: bool = False) -> int:
    with job_store.session_scope() as session:
        preview = _get_preview(session, preview_id, owner_work_id, include_all)
        if preview.status != PREVIEW_STATUS_COMPLETED:
            raise ValueError("Classification preview is not ready to apply.")
        glossary.resolve_selected_department_glossary(preview.library_id, require_active=True)
        items = list(session.scalars(select(job_store.GlossaryClassificationPreviewItemRecord).where(job_store.GlossaryClassificationPreviewItemRecord.preview_id == preview_id).order_by(job_store.GlossaryClassificationPreviewItemRecord.row_number)).all())
        if any(item.status == ITEM_STATUS_PENDING for item in items):
            raise ValueError("Classification preview still has pending items.")
        applied = 0
        for item in items:
            if item.status in {ITEM_STATUS_INVALID, ITEM_STATUS_DUPLICATE} or not item.source_term or not item.target_term:
                continue
            validation_type = item.reviewed_validation_type or item.validation_type
            if validation_type not in glossary.VALIDATION_TYPES:
                raise ValueError(f"Invalid validation_type for preview item {item.item_id}.")
            if item.strict_required and validation_type != glossary.VALIDATION_TYPE_STRICT_REQUIRED and item.reviewed_validation_type != validation_type:
                raise ValueError(f"Explicit confirmation is required to downgrade {item.item_id}.")
            before = _item_payload(item)
            entry_id = glossary.upsert_department_glossary_entry(library_id=preview.library_id, source_lang="zh", target_lang="en", source_term=item.source_term, target_term=item.target_term, validation_type=validation_type)
            source = glossary_classifier.CLASSIFICATION_SOURCE_MANUAL if item.reviewed_validation_type else item.classification_source or glossary_classifier.CLASSIFICATION_SOURCE_LEGACY
            status = glossary_classifier.CLASSIFICATION_STATUS_MANUAL if item.reviewed_validation_type else item.classification_status or glossary_classifier.CLASSIFICATION_STATUS_NOT_CLASSIFIED
            glossary.set_department_glossary_entry_classification(entry_id, library_id=preview.library_id, validation_type=validation_type, classification_source=source, classification_status=status, suggested_validation_type=item.suggested_validation_type, classification_reason=item.classification_reason, classifier_model=item.classifier_model)
            if validation_type == glossary.VALIDATION_TYPE_LEXICAL_REQUIRED:
                for variant in _stored_variants(item.approved_variants_json):
                    glossary.upsert_department_glossary_term_variant(
                        entry_id=entry_id, library_id=preview.library_id,
                        approved_variant=variant, status="approved",
                        reviewed_by_work_id=owner_work_id,
                    )
            glossary._record_glossary_audit_event(
                session, action="classification_preview_apply",
                target_type="classification_preview_item", target_id=item.id,
                before=before,
                after={**before, "applied_validation_type": validation_type, "entry_id": entry_id},
                actor_work_id=owner_work_id,
            )
            applied += 1
        preview.status, preview.updated_at = PREVIEW_STATUS_APPLIED, _now()
        glossary._record_glossary_audit_event(
            session, action="classification_preview_apply",
            target_type="classification_preview", target_id=preview.library_id,
            before={"preview_id": preview.preview_id, "status": PREVIEW_STATUS_COMPLETED},
            after={"preview_id": preview.preview_id, "status": PREVIEW_STATUS_APPLIED, "applied": applied},
            actor_work_id=owner_work_id,
        )
        return applied


def discard_preview(preview_id: str, owner_work_id: str, *, include_all: bool = False) -> None:
    job_id = None
    with job_store.session_scope() as session:
        preview = _get_preview(session, preview_id, owner_work_id, include_all)
        if preview.status == PREVIEW_STATUS_APPLIED:
            raise ValueError("Classification preview is already applied.")
        job_id = preview.job_id
        session.execute(
            delete(job_store.GlossaryClassificationPreviewItemRecord).where(
                job_store.GlossaryClassificationPreviewItemRecord.preview_id == preview_id
            )
        )
        session.delete(preview)
    if job_id:
        job_store.request_cancel(job_id)
