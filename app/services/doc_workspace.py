from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from pathlib import Path

from werkzeug.utils import secure_filename

from . import audit_service, diagnostics, docx_export, external_failures, glossary, jobs, markdown_translate, pp_structure, state

logger = logging.getLogger(__name__)


class DocWorkspaceCancelled(Exception):
    pass


def doc_status_path(job_dir: Path) -> Path:
    return job_dir / state.DOC_STATUS_NAME


def write_doc_status(job_dir: Path, status: str, **meta: object) -> None:
    payload = {"status": status, "updated_at": time.time(), **meta}
    doc_status_path(job_dir).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    jobs.notify_jobs_update()


def load_doc_status(job_dir: Path) -> dict | None:
    path = doc_status_path(job_dir)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _raise_if_cancel_requested(job_id: str) -> None:
    record = jobs.job_store.get_job(job_id)
    if record is not None and record.cancel_requested:
        raise DocWorkspaceCancelled("Document workspace cancelled.")


def run_doc_workspace_job(
    job_id: str,
    job_dir: Path,
    pdf_path: Path,
    source_lang: str,
    target_lang: str,
    system_prompt: str = "",
) -> None:
    structure_dir = job_dir / "structure"
    translated_dir = job_dir / "translated"
    output_dir = job_dir / "output"
    try:
        _raise_if_cancel_requested(job_id)
        jobs.set_job_state(
            job_dir,
            status="running",
            stage="extract",
            extra_meta={"last_warning": ""},
        )
        write_doc_status(job_dir, "structure_running", target_lang=target_lang)

        def record_warning(message: str) -> None:
            jobs.record_job_warning(
                job_dir,
                stage="translate" if "翻譯" in message else "extract",
                message=message,
            )

        markdown_path, _ = pp_structure.extract_pdf_to_markdown(
            pdf_path,
            structure_dir,
            warning_callback=record_warning,
        )
        jobs.job_store.register_artifact(job_id, "structure_md", "structure/doc.md")

        _raise_if_cancel_requested(job_id)
        write_doc_status(job_dir, "structure_completed", markdown_path=str(markdown_path.name))

        jobs.set_job_state(job_dir, status="running", stage="html")
        write_doc_status(job_dir, "html_running")
        structure_html_path = structure_dir / "doc.html"
        docx_export.export_markdown_to_html(markdown_path, structure_html_path)
        jobs.job_store.register_artifact(job_id, "structure_html", "structure/doc.html")

        _raise_if_cancel_requested(job_id)
        jobs.set_job_state(
            job_dir,
            status="running",
            stage="translate",
            extra_meta={"translate_started_at": time.time(), "last_warning": ""},
        )
        write_doc_status(job_dir, "translate_running", target_lang=target_lang)
        translated_html_path = translated_dir / "doc.translated.html"
        source_images_dir = structure_dir / "images"
        translated_images_dir = translated_dir / "images"
        if source_images_dir.exists():
            shutil.copytree(source_images_dir, translated_images_dir, dirs_exist_ok=True)

        selected_library_id = glossary.selected_department_glossary_library_id_from_mappings(
            jobs.load_job_meta(job_dir),
            jobs.job_store.deserialize_payload(jobs.job_store.get_job(job_id)),
        )
        markdown_translate.translate_html_file(
            structure_html_path,
            translated_html_path,
            source_lang=source_lang,
            target_lang=target_lang,
            system_prompt=system_prompt,
            debug_job_dir=job_dir,
            warning_callback=record_warning,
            department_glossary_library_id=selected_library_id,
        )
        _, glossary_context = glossary.load_execution_department_glossary(
            selected_library_id,
            source_lang=source_lang,
            target_lang=target_lang,
        )
        glossary_context_meta = glossary.add_department_glossary_context_to_config({}, glossary_context)
        jobs.set_job_state(
            job_dir,
            status="running",
            stage="translate",
            extra_meta=glossary_context_meta,
        )
        jobs.job_store.register_artifact(job_id, "translated_html", "translated/doc.translated.html")

        _raise_if_cancel_requested(job_id)
        write_doc_status(
            job_dir,
            "translate_completed",
            html_path=str(translated_html_path.name),
        )

        jobs.set_job_state(
            job_dir,
            status="running",
            stage="docx",
            extra_meta={"translate_completed_at": time.time()},
        )
        write_doc_status(job_dir, "docx_running", html_path=str(translated_html_path.name))
        docx_path = output_dir / "output.docx"
        docx_export.export_html_to_docx(translated_html_path, docx_path)
        jobs.job_store.register_artifact(job_id, "docx", "output/output.docx")

        _raise_if_cancel_requested(job_id)
        now_ts = time.time()
        jobs.set_job_state(
            job_dir,
            status="completed",
            stage="completed",
            progress=100.0,
            completed_at=now_ts,
        )
        write_doc_status(
            job_dir,
            "completed",
            html_path=str(translated_html_path.name),
            docx_path=str(docx_path.name),
        )
    except DocWorkspaceCancelled:
        now_ts = time.time()
        jobs.set_job_state(
            job_dir,
            status="cancelled",
            stage="cancelled",
            completed_at=now_ts,
        )
        write_doc_status(job_dir, "cancelled")
    except Exception as exc:
        diagnostics.log_exception(logger, logging.ERROR, "document_workspace_failed", exc, component="doc_workspace", stage="structure", job_id=job_id)
        audit_service.record_system_error(
            "doc_workspace",
            "Document workspace failed",
            exc=exc,
            job_id=job_id,
            detail={
                "stage": "structure",
                "failure_kind": external_failures.classify_failure_kind(exc),
            },
        )
        jobs.fail_job(
            job_dir,
            stage="failed",
            error_message=external_failures.user_job_failure_message(job_id, exc=exc),
        )
        write_doc_status(job_dir, "failed", error=external_failures.user_job_failure_message(job_id, exc=exc))


def enqueue_doc_job_from_upload(
    source_pdf: Path,
    display_name: str,
    source_lang: str,
    target_lang: str,
    creator_name: str = "",
    owner_work_id: str = "",
    system_prompt: str | None = None,
    department_glossary_context: dict[str, object] | None = None,
) -> str:
    job_id = uuid.uuid4().hex
    job_dir = jobs.job_dir(job_id, job_root=jobs.job_root_for_type("doc_workspace"))
    job_dir.mkdir(parents=True, exist_ok=True)
    now_ts = time.time()
    custom_system_prompt = str(system_prompt or "").strip()
    owner = str(owner_work_id or "").strip()
    department_glossary_config = glossary.add_department_glossary_context_to_config(
        {},
        department_glossary_context or {},
    )
    meta = {
        "job_name": display_name,
        "job_type": "doc_workspace",
        "processing_started_at": now_ts,
        "doc_stage": "uploaded",
        "source_lang": source_lang,
        "target_lang": target_lang,
        "system_prompt": custom_system_prompt,
        "creator_name": creator_name,
        "owner_work_id": owner,
        **department_glossary_config,
    }
    payload = {
        "source_lang": source_lang,
        "target_lang": target_lang,
        "system_prompt": custom_system_prompt,
        "creator_name": creator_name,
        "owner_work_id": owner,
        **department_glossary_config,
    }
    jobs.create_job_state(
        job_dir,
        job_type="doc_workspace",
        stage="queued",
        job_name=display_name,
        owner_work_id=owner or None,
        target_lang=target_lang,
        payload=payload,
        meta=meta,
        started_at=now_ts,
    )

    pdf_path = job_dir / "source.pdf"
    if source_pdf.exists():
        shutil.copy2(source_pdf, pdf_path)
        jobs.job_store.register_artifact(job_id, "source_pdf", "source.pdf")
    else:
        raise FileNotFoundError(f"Missing PDF: {source_pdf}")

    write_doc_status(job_dir, "uploaded", source_lang=source_lang, target_lang=target_lang)
    jobs.notify_jobs_update()
    return job_id
