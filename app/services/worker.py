from __future__ import annotations

import logging
import time

from . import audit_service, batch, diagnostics, external_failures, job_handlers, job_store, jobs, state

logger = logging.getLogger(__name__)


JOB_HANDLER_REGISTRY = job_handlers.default_job_handler_registry()


def _worker_error_detail() -> dict[str, str]:
    return {"stage": "worker", "failure_kind": "worker_failure"}


def _record_worker_system_error(
    component: str,
    message: str,
    *,
    exc: Exception | None = None,
    job_id: str | None = None,
) -> None:
    try:
        audit_service.record_system_error(
            component,
            message,
            exc=exc,
            job_id=job_id,
            detail=_worker_error_detail(),
        )
    except Exception:
        diagnostics.log_exception(logger, logging.ERROR, "worker_system_error_record_failed", Exception("Failed to record worker system error"), component="worker.audit", stage="record", failed_component=component)


def process_job(job_id: str) -> None:
    record = job_store.get_job(job_id)
    if record is None:
        raise RuntimeError(f"Job not found: {job_id}")

    job_dir = jobs.job_dir(job_id)
    payload = job_store.deserialize_payload(record)
    logger.info("Worker processing job_id=%s job_type=%s", job_id, record.job_type)
    if record.cancel_requested:
        jobs.set_job_state(job_dir, status="cancelled", stage="cancelled", completed_at=time.time())
        return

    handler = JOB_HANDLER_REGISTRY.resolve(record.job_type)
    if handler is None:
        jobs.fail_job(job_dir, error_message=external_failures.user_job_failure_message(job_id))
        _record_worker_system_error(
            "worker.job",
            "Unsupported worker job type",
            job_id=job_id,
        )
        return

    handler.handle(
        job_handlers.JobContext(
            job_id=job_id,
            record=record,
            job_dir=job_dir,
            payload=payload,
        )
    )


def run_worker_loop(worker_id: str | None = None, poll_seconds: float | None = None) -> None:
    worker_name = worker_id or state.WORKER_ID
    delay = poll_seconds if poll_seconds is not None else state.WORKER_POLL_SECONDS
    concurrency_limits = {
        "ocr_overlay": state.WORKER_OCR_MAX_RUNNING,
        "pdf_translate": state.WORKER_PDF_TRANSLATE_MAX_RUNNING,
        "doc_workspace": state.WORKER_DOC_MAX_RUNNING,
        "word_translate": state.WORKER_WORD_MAX_RUNNING,
        "glossary_classification": 1,
    }
    logger.info("Worker loop started worker_id=%s poll_seconds=%s", worker_name, delay)
    while True:
        record = None
        processed_active_batch = False
        loop_step_failed = False
        try:
            try:
                recovered_job_ids = job_store.recover_orphaned_active_jobs()
            except Exception as exc:
                loop_step_failed = True
                diagnostics.log_exception(logger, logging.ERROR, "worker_orphan_recovery_failed", exc, component="worker.loop", stage="recovery", worker_id=worker_name)
                _record_worker_system_error(
                    "worker.loop",
                    "Worker orphan recovery failure",
                    exc=exc,
                )
            else:
                if recovered_job_ids:
                    logger.warning(
                        "Recovered orphaned active jobs count=%s job_ids=%s",
                        len(recovered_job_ids),
                        ",".join(recovered_job_ids),
                    )

            if not loop_step_failed:
                try:
                    record = job_store.claim_next_job(
                        worker_name,
                        concurrency_limits=concurrency_limits,
                    )
                except Exception as exc:
                    loop_step_failed = True
                    diagnostics.log_exception(logger, logging.ERROR, "worker_job_claim_failed", exc, component="worker.loop", stage="claim", worker_id=worker_name)
                    _record_worker_system_error(
                        "worker.loop",
                        "Worker job claim failure",
                        exc=exc,
                    )

            if not loop_step_failed:
                try:
                    if record is not None:
                        process_job(record.job_id)
                    processed_active_batch = batch.poll_active_batch_jobs(limit=1) > 0
                except Exception as exc:
                    job_id = record.job_id if record is not None else None
                    diagnostics.log_exception(logger, logging.ERROR, "worker_loop_failed", exc, component="worker.loop", stage="process", job_id=job_id)
                    _record_worker_system_error(
                        "worker.loop",
                        "Worker loop failure",
                        exc=exc,
                        job_id=job_id,
                    )
                    if job_id:
                        jobs.fail_job(
                            jobs.job_dir(job_id),
                            error_message=external_failures.user_job_failure_message(job_id, exc=exc),
                        )
        finally:
            jobs.notify_jobs_update()
        if record is None and not processed_active_batch:
            time.sleep(delay)
