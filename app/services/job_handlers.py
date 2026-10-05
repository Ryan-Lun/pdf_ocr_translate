from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from . import (
    audit_service,
    batch,
    doc_workspace,
    external_failures,
    glossary,
    glossary_classification_preview,
    job_store,
    jobs,
    pipeline,
    realtime_translate,
    state,
    translation_providers,
    word_translate,
)


class JobRecordView(Protocol):
    job_type: str
    status: str
    stage: str | None
    target_lang: str | None
    cancel_requested: bool


@dataclass(frozen=True)
class JobContext:
    job_id: str
    record: JobRecordView
    job_dir: Path
    payload: dict[str, Any]


class JobHandler(Protocol):
    job_type: str

    def handle(self, context: JobContext) -> None:
        ...


def start_cancel_monitor(job_id: str, cancel_event: threading.Event) -> threading.Thread:
    from . import job_store

    def _watch() -> None:
        while not cancel_event.is_set():
            record = job_store.get_job(job_id)
            if record is None or record.cancel_requested:
                cancel_event.set()
                return
            time.sleep(1)

    thread = threading.Thread(target=_watch, daemon=True)
    thread.start()
    return thread


class OcrOverlayJobHandler:
    job_type = "ocr_overlay"

    def handle(self, context: JobContext) -> None:
        payload = context.payload
        if bool(payload.get("resume_translate_only")) or str(context.record.stage or "").lower() == "translate":
            config = jobs.load_batch_config(context.job_dir) or {}
            translate_mode = jobs.normalize_translate_mode(
                config.get("translate_mode")
                or payload.get("translate_mode")
                or (jobs.load_job_meta(context.job_dir) or {}).get("translate_mode")
            )
            if translate_mode == "realtime":
                realtime_translate.run_realtime_translate_job(context.job_id, context.job_dir, config)
            else:
                batch.run_batch_translate_job(context.job_id, context.job_dir, config)
            return

        cancel_event = threading.Event()
        start_cancel_monitor(context.job_id, cancel_event)
        pipeline.run_ocr_pipeline_job(
            job_id=context.job_id,
            job_dir=context.job_dir,
            pdf_path=context.job_dir / f"{context.job_id}.pdf",
            dpi=int(payload.get("dpi") or 200),
            start_page=int(payload.get("start_page") or 1),
            end_page=payload.get("end_page"),
            page_numbers=list(payload.get("page_numbers") or []),
            translate_source_lang=str(payload.get("translate_source_lang") or "auto"),
            translate_target_lang=str(payload.get("translate_target_lang") or "en"),
            translate_model=str(payload.get("translate_model") or state.AZURE_BATCH_MODEL),
            translate_mode=str(payload.get("translate_mode") or "batch"),
            keep_lang=str(payload.get("keep_lang") or "all"),
            enable_translate=bool(payload.get("enable_translate")),
            document_mode=str(payload.get("document_mode") or "form"),
            cancel_event=cancel_event,
        )


class DocWorkspaceJobHandler:
    job_type = "doc_workspace"

    def handle(self, context: JobContext) -> None:
        payload = context.payload
        doc_workspace.run_doc_workspace_job(
            job_id=context.job_id,
            job_dir=context.job_dir,
            pdf_path=context.job_dir / "source.pdf",
            source_lang=str(payload.get("source_lang") or "auto"),
            target_lang=str(payload.get("target_lang") or context.record.target_lang or "en"),
            system_prompt=str(payload.get("system_prompt") or ""),
        )


class WordTranslateJobHandler:
    job_type = "word_translate"

    def handle(self, context: JobContext) -> None:
        payload = context.payload
        try:
            translation_provider = (
                translation_providers.normalize_translation_provider(
                    payload.get("translation_provider")
                )
            )
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        provider_options: dict[str, Any] = {}
        if (
            translation_provider
            == translation_providers.LOCAL_TRANSLATION_PROVIDER
        ):
            translation_model = str(
                payload.get("translation_model") or state.LOCAL_WORD_MODEL
            ).strip()
            post_edit_model = translation_model
            provider_options = {
                "local_model_base_url": state.LOCAL_WORD_BASE_URL,
                "local_model_api_key": state.LOCAL_WORD_API_KEY,
                "stage_2_enabled": state.LOCAL_WORD_STAGE_2_ENABLED,
                "request_extra_body": translation_providers.local_word_request_extra_body(
                    enable_thinking=state.LOCAL_WORD_ENABLE_THINKING,
                ),
                "request_concurrency_limit": state.LOCAL_WORD_REQUEST_CONCURRENCY,
                "requests_per_minute": state.LOCAL_WORD_REQUESTS_PER_MINUTE,
                "header_footer_layout_mode": word_translate.WORD_LAYOUT_BILINGUAL_BELOW,
                "header_footer_exclude_patterns": (
                    translation_providers.LOCAL_WORD_HEADER_FOOTER_EXCLUDE_PATTERNS
                ),
                "header_footer_font_size_pt": (
                    translation_providers.LOCAL_WORD_HEADER_FOOTER_FONT_SIZE_PT
                ),
                "excluded_table_indices": (
                    translation_providers.LOCAL_WORD_EXCLUDED_TABLE_INDICES
                ),
                "header_footer_fixed_terms": (
                    translation_providers.LOCAL_WORD_HEADER_FOOTER_FIXED_TERMS
                ),
            }
        else:
            translation_model = str(
                payload.get("translation_model") or state.WORD_TRANSLATE_MODEL
            ).strip()
            post_edit_model = state.TRANSLATION_POST_EDIT_MODEL
        source_name = str((jobs.load_job_meta(context.job_dir) or {}).get("source_filename") or "source.docx")
        source_path = context.job_dir / source_name
        processing_source_path = (
            source_path
            if source_path.suffix.lower() == ".docx"
            else context.job_dir / f"{source_path.stem}.converted.docx"
        )
        word_translate.run_word_translate_job(
            job_id=context.job_id,
            job_dir=context.job_dir,
            source_path=source_path,
            processing_source_path=processing_source_path,
            output_path=context.job_dir / "output" / "output.docx",
            source_lang=str(payload.get("source_lang") or "auto"),
            target_lang=str(payload.get("target_lang") or context.record.target_lang or "en"),
            retain_terms=list(payload.get("retain_terms") or []),
            system_prompt=str(payload.get("system_prompt") or ""),
            layout_mode=word_translate.normalize_word_layout_mode(payload.get("layout_mode")),
            translate_tables=word_translate.normalize_translate_tables(payload.get("translate_tables")),
            translation_model=translation_model,
            post_edit_model=post_edit_model,
            **provider_options,
        )


class GlossaryClassificationJobHandler:
    job_type = "glossary_classification"

    def handle(self, context: JobContext) -> None:
        preview_id = str(context.payload.get("preview_id") or "").strip()
        if not preview_id:
            raise RuntimeError("Missing glossary classification preview id.")
        try:
            preview = glossary_classification_preview.get_preview(preview_id, "", include_all=True)
        except ValueError:
            record = job_store.get_job(context.job_id)
            if record is not None and (record.cancel_requested or record.status in {"cancelled", "cancel_requested"}):
                return
            raise
        library = glossary.resolve_selected_department_glossary(
            int(preview["library_id"]), require_active=False
        )
        glossary_classification_preview.classify_preview(
            preview_id,
            library_name=library.name,
            department_code=library.department_code,
        )
        try:
            latest = glossary_classification_preview.get_preview(preview_id, "", include_all=True)
        except ValueError:
            record = job_store.get_job(context.job_id)
            if record is not None and (record.cancel_requested or record.status in {"cancelled", "cancel_requested"}):
                job_store.update_job(context.job_id, status="cancelled", stage="discarded", progress=1.0, completed_at=job_store.utcnow())
                return
            raise
        if latest["status"] == glossary_classification_preview.PREVIEW_STATUS_DISCARDED:
            job_store.update_job(
                context.job_id,
                status="cancelled",
                stage="discarded",
                progress=1.0,
                completed_at=job_store.utcnow(),
            )
            return
        fallback_count = int(latest["counts"].get("fallback") or 0)
        if fallback_count:
            audit_service.record_system_error(
                "glossary.classification",
                "Glossary classification retries exhausted; lexical fallback applied.",
                detail={
                    **external_failures.external_service_failure_detail(
                        stage="glossary_classification",
                        external_service="openai",
                        translation_provider="cloud",
                        deployment=state.WORD_TRANSLATE_MODEL,
                        failure_kind="provider_unavailable",
                    ),
                    "preview_id": preview_id,
                    "library_id": latest["library_id"],
                    "fallback_count": fallback_count,
                },
                job_id=context.job_id,
            )
        job_store.update_job(
            context.job_id,
            status="completed",
            stage="completed",
            progress=1.0,
            completed_at=job_store.utcnow(),
        )


class JobHandlerRegistry:
    def __init__(self, handlers: list[JobHandler], aliases: dict[str, str] | None = None) -> None:
        self._handlers = {handler.job_type: handler for handler in handlers}
        for alias, target in (aliases or {}).items():
            if target in self._handlers:
                self._handlers[alias] = self._handlers[target]

    def resolve(self, job_type: str | None) -> JobHandler | None:
        return self._handlers.get(str(job_type or "").strip())


def default_job_handler_registry() -> JobHandlerRegistry:
    return JobHandlerRegistry(
        [
            OcrOverlayJobHandler(),
            DocWorkspaceJobHandler(),
            WordTranslateJobHandler(),
            GlossaryClassificationJobHandler(),
        ],
        aliases={"template_source": "ocr_overlay"},
    )
