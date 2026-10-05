from __future__ import annotations

from pathlib import Path

from flask import Blueprint, abort, request, send_file, send_from_directory
from flask_login import current_user
from werkzeug.security import safe_join

from ...services import authz_service, document_templates, jobs

jobs_bp = Blueprint(
    "jobs",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/jobs",
    url_prefix="",
)


@jobs_bp.route("/jobs/<job_id>/<path:filename>", methods=["GET"], endpoint="job_file")
def job_file(job_id: str, filename: str):
    if not jobs.safe_job_id(job_id):
        abort(404)
    job_dir = jobs.job_dir(job_id)
    if not job_dir.exists():
        abort(404)
    is_template_source = (
        document_templates.get_document_template_by_job(job_id, include_all=True)
        is not None
    )
    if is_template_source:
        if not authz_service.can_access_template_source_artifact(
            current_user, job_id, filename
        ):
            abort(403)
    elif not authz_service.can_access_job(current_user, job_id):
        abort(403)
    safe_path = safe_join(job_dir, filename)
    if safe_path is None:
        abort(404)
    file_path = Path(safe_path)
    if not file_path.exists() or not file_path.is_file():
        abort(404)
    download_flag = str(request.args.get("download", "")).lower()
    record = jobs.job_store.get_job(job_id)
    if (
        download_flag in {"1", "true", "yes"}
        and record is not None
        and record.status == "awaiting_merge_review"
        and filename in {"edited.pdf", "overlay_debug.pdf"}
    ):
        abort(409, description="此任務尚待人工合併確認，暫不可下載 PDF。")
    if download_flag in {"1", "true", "yes"}:
        job_name = jobs.get_job_name(job_dir)
        if filename == "edited.pdf":
            download_name = jobs.build_download_name(job_id, job_name)
        elif filename == "structure/doc.md":
            download_name = jobs.build_doc_markdown_name(job_id, job_name, translated=False)
        elif filename == "translated/doc.translated.md":
            download_name = jobs.build_doc_markdown_name(job_id, job_name, translated=True)
        elif filename == "output/output.docx":
            download_name = jobs.build_docx_name(job_id, job_name)
        else:
            download_name = filename
        return send_file(file_path, as_attachment=True, download_name=download_name)
    return send_from_directory(job_dir, filename)
