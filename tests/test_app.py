from __future__ import annotations

import io
import json
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest

from app.services import (
    auth_store,
    authz_service,
    batch,
    doc_workspace,
    document_templates,
    glossary,
    job_store,
    jobs,
    pipeline,
    state,
    translation_memory,
    word_translate,
)


def _clear_department_glossary() -> None:
    with job_store.session_scope() as session:
        session.query(job_store.DepartmentGlossaryEntryRecord).delete()
        session.query(job_store.DepartmentGlossaryLibraryRecord).delete()


def _create_department_glossary_library(
    *,
    code: str = "reg-doc",
    name: str = "法規文管部",
    department_code: str = "DOC",
    is_active: bool = True,
    entries: list[tuple[str, str]] | None = None,
) -> glossary.DepartmentGlossaryLibrary:
    library = glossary.get_or_create_department_glossary_library(
        code=code,
        name=name,
        department_code=department_code,
        is_active=is_active,
    )
    for source_term, target_term in entries or []:
        glossary.upsert_department_glossary_entry(
            library_id=library.library_id,
            source_lang="zh",
            target_lang="en",
            source_term=source_term,
            target_term=target_term,
        )
    return library


def test_index_ok(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.content_type


def test_overlay_templates_page_ok(client):
    resp = client.get("/workspace/pdf-overlay/templates")
    assert resp.status_code == 200
    assert "text/html" in resp.content_type


def test_upload_workspaces_show_blank_active_department_glossary_selector(client):
    _clear_department_glossary()
    active = _create_department_glossary_library(
        code="qa",
        name="品保部",
        department_code="QA",
    )
    inactive = _create_department_glossary_library(
        code="inactive",
        name="停用部門",
        department_code="OFF",
        is_active=False,
    )

    for path in ("/workspace/pdf-overlay", "/workspace/pdf-doc", "/workspace/word"):
        resp = client.get(path)
        html = resp.get_data(as_text=True)
        assert resp.status_code == 200
        assert 'name="department_glossary_library_id"' in html
        assert '<option value="" selected>請選擇部門詞彙庫</option>' in html
        assert f'<option value="{active.library_id}">品保部 (QA)</option>' in html
        assert f'<option value="{inactive.library_id}">停用部門 (OFF)</option>' not in html


def test_word_workspace_defaults_to_cloud_provider_and_hides_disabled_local(app, client):
    app.config["LOCAL_WORD_PROVIDER_ENABLED"] = False

    resp = client.get("/workspace/word")
    html = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert 'name="translation_provider"' in html
    assert '<option value="cloud" selected>雲端模型</option>' in html
    assert "地端模型（品質文件專用）" not in html


def test_word_workspace_shows_local_provider_only_when_enabled(app, client):
    app.config["LOCAL_WORD_PROVIDER_ENABLED"] = True

    resp = client.get("/workspace/word")
    html = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert '<option value="local">地端模型（品質文件專用）</option>' in html


    assert 'id="wordTranslationProvider"' in html
    assert 'id="wordLayoutMode"' in html
    assert 'id="wordTranslateTables"' in html
    assert "syncLocalProviderControls" in html
    assert "job.recent_warnings" in html

def test_upload_workspaces_reject_missing_department_glossary_selection(client, tmp_path, monkeypatch):
    _clear_department_glossary()
    _create_department_glossary_library()
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._enforce_submit_quota", lambda creator_name: None)

    cases = [
        ("/upload", "pdf", "sample.pdf", b"%PDF-1.4"),
        ("/upload-doc-workspace", "pdf", "source.pdf", b"%PDF-1.4"),
        ("/upload-word-workspace", "docx", "source.docx", b"docx"),
    ]
    for url, field_name, filename, content in cases:
        resp = client.post(
            url,
            data={field_name: (io.BytesIO(content), filename)},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 400
        assert "請選擇部門詞彙庫" in resp.get_data(as_text=True)


def test_upload_workspaces_pass_selected_department_glossary_metadata(client, tmp_path, monkeypatch):
    _clear_department_glossary()
    library = _create_department_glossary_library(
        code="qa",
        name="品保部",
        department_code="QA",
        entries=[("外觀", "Appearance")],
    )
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._enforce_submit_quota", lambda creator_name: None)
    captured: dict[str, dict[str, object]] = {}

    def fake_pdf_enqueue(*args, **kwargs):
        captured["pdf"] = kwargs.get("department_glossary_context")
        return "a" * 32

    def fake_doc_enqueue(*args, **kwargs):
        captured["doc"] = kwargs.get("department_glossary_context")
        return "b" * 32

    def fake_word_enqueue(*args, **kwargs):
        captured["word"] = kwargs.get("department_glossary_context")
        return "c" * 32

    monkeypatch.setattr("app.blueprints.main.routes.pipeline.enqueue_job_from_upload", fake_pdf_enqueue)
    monkeypatch.setattr("app.blueprints.main.routes.doc_workspace.enqueue_doc_job_from_upload", fake_doc_enqueue)
    monkeypatch.setattr("app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload", fake_word_enqueue)

    form_value = str(library.library_id)
    for key, url, field_name, filename, content in [
        ("pdf", "/upload", "pdf", "sample.pdf", b"%PDF-1.4"),
        ("doc", "/upload-doc-workspace", "pdf", "source.pdf", b"%PDF-1.4"),
        ("word", "/upload-word-workspace", "docx", "source.docx", b"docx"),
    ]:
        resp = client.post(
            url,
            data={
                "department_glossary_library_id": form_value,
                field_name: (io.BytesIO(content), filename),
            },
            content_type="multipart/form-data",
        )
        assert resp.status_code == 302
        assert captured[key] == {
            "source": "sql",
            "library_id": library.library_id,
            "library_code": "qa",
            "library_name": "品保部",
            "department_code": "QA",
            "entry_count": 1,
        }


def test_enqueue_user_facing_jobs_persist_department_glossary_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "PDF_OVERLAY_JOB_ROOT", tmp_path / "pdf_overlay")
    monkeypatch.setattr(state, "DOC_WORKSPACE_JOB_ROOT", tmp_path / "pdf_rebuild")
    monkeypatch.setattr(state, "WORD_TRANSLATE_JOB_ROOT", tmp_path / "word_overlay")
    monkeypatch.setattr("app.services.pipeline.jobs.job_store.register_artifact", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.pipeline.jobs.notify_jobs_update", lambda: None)
    monkeypatch.setattr("app.services.doc_workspace.jobs.job_store.register_artifact", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.doc_workspace.jobs.notify_jobs_update", lambda: None)
    monkeypatch.setattr("app.services.word_translate.jobs.job_store.register_artifact", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.word_translate.jobs.notify_jobs_update", lambda: None)

    selected_context = {
        "source": "sql",
        "library_id": 10,
        "library_code": "qa",
        "library_name": "品保部",
        "department_code": "QA",
        "entry_count": 3,
    }
    expected = {
        "department_glossary_source": "sql",
        "department_glossary_library_id": 10,
        "department_glossary_library_code": "qa",
        "department_glossary_library_name": "品保部",
        "department_glossary_department_code": "QA",
        "department_glossary_entry_count": 3,
    }

    source_pdf = tmp_path / "source.pdf"
    source_pdf.write_bytes(b"%PDF-1.4")
    source_docx = tmp_path / "source.docx"
    source_docx.write_bytes(b"docx")

    job_cases = [
        (
            pipeline.enqueue_job_from_upload(
                source_pdf,
                "sample",
                200,
                1,
                None,
                "auto",
                "en",
                "batch-model",
                "batch",
                "all",
                True,
                "form",
                department_glossary_context=selected_context,
            ),
            state.JOB_ROOT,
        ),
        (
            doc_workspace.enqueue_doc_job_from_upload(
                source_pdf,
                "sample",
                "auto",
                "en",
                department_glossary_context=selected_context,
            ),
            jobs.job_root_for_type("doc_workspace"),
        ),
        (
            word_translate.enqueue_word_job_from_upload(
                source_docx,
                "sample",
                "auto",
                "en",
                department_glossary_context=selected_context,
            ),
            jobs.job_root_for_type("word_translate"),
        ),
    ]

    for job_id, root in job_cases:
        meta = jobs.load_job_meta(root / job_id) or {}
        payload = job_store.deserialize_payload(job_store.get_job(job_id))
        for key, value in expected.items():
            assert meta[key] == value
            assert payload[key] == value


def test_job_roots_are_separated_by_feature(tmp_path, monkeypatch):
    legacy_root = tmp_path / "jobs"
    monkeypatch.setattr(state, "DEFAULT_JOB_ROOT", legacy_root)
    monkeypatch.setattr(state, "JOB_ROOT", legacy_root)
    monkeypatch.setattr(state, "PDF_OVERLAY_JOB_ROOT", tmp_path / "pdf_overlay")
    monkeypatch.setattr(state, "DOC_WORKSPACE_JOB_ROOT", tmp_path / "pdf_rebuild")
    monkeypatch.setattr(state, "WORD_TRANSLATE_JOB_ROOT", tmp_path / "word_overlay")
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates")

    assert jobs.job_root_for_type("ocr_overlay") == tmp_path / "pdf_overlay"
    assert jobs.job_root_for_type("doc_workspace") == tmp_path / "pdf_rebuild"
    assert jobs.job_root_for_type("word_translate") == tmp_path / "word_overlay"


def test_job_root_for_type_respects_custom_legacy_root(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "DEFAULT_JOB_ROOT", tmp_path / "default")
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "custom")

    assert jobs.job_root_for_type("ocr_overlay") == tmp_path / "custom"
    assert jobs.job_root_for_type("doc_workspace") == tmp_path / "custom"
    assert jobs.job_root_for_type("word_translate") == tmp_path / "custom"


def test_iter_job_dirs_includes_feature_and_legacy_roots(tmp_path, monkeypatch):
    legacy_root = tmp_path / "jobs"
    pdf_root = tmp_path / "pdf_overlay"
    monkeypatch.setattr(state, "DEFAULT_JOB_ROOT", legacy_root)
    monkeypatch.setattr(state, "JOB_ROOT", legacy_root)
    monkeypatch.setattr(state, "PDF_OVERLAY_JOB_ROOT", pdf_root)
    monkeypatch.setattr(state, "DOC_WORKSPACE_JOB_ROOT", tmp_path / "pdf_rebuild")
    monkeypatch.setattr(state, "WORD_TRANSLATE_JOB_ROOT", tmp_path / "word_overlay")
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates")

    new_job_id = "a" * 32
    old_job_id = "b" * 32
    for root, job_id in ((pdf_root, new_job_id), (legacy_root, old_job_id)):
        job_dir = root / job_id
        job_dir.mkdir(parents=True)
        jobs.write_job_meta(job_dir, {"job_type": "ocr_overlay"})

    assert [job_dir.name for job_dir in jobs.iter_job_dirs("ocr_overlay")] == [
        new_job_id,
        old_job_id,
    ]


def test_upload_template_source_creates_draft(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates" / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    captured: list[dict[str, object]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
        job_root=None,
        job_type="ocr_overlay",
    ):
        captured.append(
            {
                "display_name": display_name,
                "enable_translate": enable_translate,
                "document_mode": document_mode,
                "start_page": start_page,
                "end_page": end_page,
                "job_root": job_root,
                "job_type": job_type,
            }
        )
        return "9" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-template-source",
        data={"pdf": (io.BytesIO(b"%PDF-1.4"), "template-source.pdf"), "page": "3"},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "display_name": "template-source",
            "enable_translate": False,
            "document_mode": "scanned",
            "start_page": 3,
            "end_page": 3,
            "job_root": tmp_path / "templates" / "jobs",
            "job_type": "template_source",
        }
    ]
    templates = client.get("/api/document-templates").get_json()["templates"]
    assert len(templates) == 1
    assert templates[0]["status"] == "draft"
    assert templates[0]["source_job_id"] == "9" * 32


def test_api_jobs_excludes_template_source_jobs(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates" / "jobs")
    job_id = "4" * 32
    job_dir = tmp_path / "templates" / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "template-source",
            "job_type": "template_source",
            "document_mode": "scanned",
        },
    )
    class Record:
        def __init__(self, current_job_type):
            now = job_store.utcnow()
            self.job_id = job_id
            self.job_type = current_job_type
            self.status = "queued"
            self.stage = "queued"
            self.progress = 0.0
            self.job_name = "template-source"
            self.owner_work_id = None
            self.target_lang = None
            self.document_mode = "scanned"
            self.payload_json = json.dumps({"creator_name": "tester"})
            self.started_at = now
            self.completed_at = None
            self.created_at = now
            self.updated_at = now

    monkeypatch.setattr(
        jobs.job_store,
        "list_jobs",
        lambda job_type=None: [Record(job_type)] if job_type == "template_source" else [],
    )

    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    assert resp.get_json()["jobs"] == []

    template_resp = client.get("/api/template-jobs")
    assert template_resp.status_code == 200
    assert len(template_resp.get_json()["jobs"]) == 1


def test_template_editor_page_ok(client, tmp_path, monkeypatch):
    job_id = "1" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    with client.application.app_context():
        document_templates.create_template_draft(
            source_job_id=job_id,
            display_name="template-source",
            owner_work_id="owner-a",
        )

    resp = client.get(f"/workspace/pdf-overlay/templates/{job_id}")
    assert resp.status_code == 200
    assert "text/html" in resp.content_type
    body = resp.get_data(as_text=True)
    assert 'data-template-name="template-source"' in body
    assert 'data-template-display-name="template-source"' in body
    assert 'id="saveBtn"' not in body
    assert "batchRestoreBtn" not in body
    assert "sidebarConsistencySection" not in body
    assert "glossaryPromptBtn" not in body
    assert "batchTranslateBtn" not in body
    assert "contextRetranslateBtn" not in body
    assert "translateSelectedBoxesBtn" in body


def test_template_editor_page_allows_global_template_source(client, tmp_path, monkeypatch):
    job_id = "2" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr("app.blueprints.main.routes.authz_service.can_access_job", lambda user, target_job_id: False)

    with client.application.app_context():
        document_templates.save_document_template(
            {
                "name": "全域可編輯模板",
                "source_job_id": job_id,
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Template Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="owner-a",
        )

    resp = client.get(f"/workspace/pdf-overlay/templates/{job_id}")

    assert resp.status_code == 200
    assert "template-editor-page" in resp.get_data(as_text=True)


def test_editor_page_shows_template_entry(client, tmp_path, monkeypatch):
    job_id = "3" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    resp = client.get(f"/job/{job_id}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "templateManagerBtn" in body
    assert "templateManagerModal" in body
    assert "sidebarConsistencySection" not in body
    assert "mergeNoticeList" not in body


def test_apply_document_template_to_job(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "2" * 32
    job_dir = tmp_path / "jobs" / job_id
    ocr_dir = job_dir / "ocr_json"
    ocr_dir.mkdir(parents=True)

    (ocr_dir / "page_0001_res_with_pdf_coords.json").write_text(
        json.dumps(
            {
                "page_index_0based": 0,
                "input_path": "page1.png",
                "coord_transform": {"image_size_px": [1000, 2000]},
                "rec_polys": [[[10, 20], [110, 20], [110, 60], [10, 60]]],
                "rec_texts": ["原始框"],
                "edit_texts": ["原始框"],
                "rec_scores": [0.99],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    client.post(
        "/api/document-templates",
        json={
            "name": "表單模板",
            "pages": [
                {
                    "page_index_0based": 0,
                    "boxes": [
                        {
                            "x_ratio": 0.2,
                            "y_ratio": 0.3,
                            "w_ratio": 0.2,
                            "h_ratio": 0.05,
                            "text": "Template Text",
                            "font_size": 18,
                            "color": "#123456",
                            "text_align": "center",
                            "rotation": 0,
                            "no_clip": False,
                        }
                    ],
                }
            ],
        },
    )
    template_id = client.get("/api/document-templates").get_json()["templates"][0]["id"]

    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(
        f"/api/document-templates/{template_id}/apply",
        json={"job_id": job_id},
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["ok"] is True
    assert payload["created_count"] == 1

    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    boxes = saved["pages"][0]["boxes"]
    assert len(boxes) == 2
    assert boxes[1]["text"] == "Template Text"
    assert boxes[1]["bbox"] == {"x": 200.0, "y": 600.0, "w": 200.0, "h": 100.0}


def test_upload_missing_pdf(client):
    resp = client.post("/upload", data={})
    assert resp.status_code == 400


def test_upload_pdf_overlay_accepts_explicit_page_numbers(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, object]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
        **kwargs,
    ):
        captured.append(
            {
                "display_name": display_name,
                "start_page": start_page,
                "end_page": end_page,
                "page_numbers": kwargs.get("page_numbers"),
            }
        )
        return "e" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload",
        data={
            "translate": "on",
            "source_lang": "auto",
            "target_lang": "en",
            "document_mode": "form",
            "start": "2",
            "end": "9",
            "pages": "1,3,5-7,3",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "display_name": "sample",
            "start_page": 2,
            "end_page": 9,
            "page_numbers": [1, 3, 5, 6, 7],
        }
    ]


def test_upload_pdf_overlay_uses_defaults_for_blank_page_fields(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, object]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
        **kwargs,
    ):
        captured.append({"start_page": start_page, "end_page": end_page})
        return "e" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload",
        data={
            "start": "",
            "end": "",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [{"start_page": 1, "end_page": None}]


def test_upload_pdf_overlay_rejects_non_numeric_page_selection(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")

    resp = client.post(
        "/upload",
        data={
            "pages": "1,a",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 400


def test_upload_pdf_overlay_accepts_realtime_mode(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
    ):
        captured.append(
            {
                "display_name": display_name,
                "translate_source_lang": translate_source_lang,
                "translate_target_lang": translate_target_lang,
                "translate_model": translate_model,
                "translate_mode": translate_mode,
                "keep_lang": keep_lang,
                "enable_translate": str(enable_translate),
                "document_mode": document_mode,
            }
        )
        return "a" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload",
        data={
            "translate": "on",
            "translate_mode": "realtime",
            "source_lang": "auto",
            "target_lang": "en",
            "model": "quick-model",
            "document_mode": "general",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "display_name": "sample",
            "translate_source_lang": "auto",
            "translate_target_lang": "en",
            "translate_model": "quick-model",
            "translate_mode": "realtime",
            "keep_lang": "all",
            "enable_translate": "True",
            "document_mode": "general",
        }
    ]


def test_upload_pdf_overlay_accepts_general_force_translate_mode(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
    ):
        captured.append(
            {
                "display_name": display_name,
                "source_lang": translate_source_lang,
                "document_mode": document_mode,
            }
        )
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload",
        data={
            "translate": "on",
            "translate_mode": "batch",
            "source_lang": "auto",
            "target_lang": "en",
            "model": "batch-model",
            "document_mode": "general_force",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "display_name": "sample",
            "source_lang": "auto",
            "document_mode": "general_force",
        }
    ]


def test_upload_pdf_overlay_only_other_mode_keeps_explicit_source_lang(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
    ):
        captured.append(
            {
                "display_name": display_name,
                "source_lang": translate_source_lang,
                "document_mode": document_mode,
            }
        )
        return "c" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload",
        data={
            "translate": "on",
            "translate_mode": "batch",
            "source_lang": "en",
            "target_lang": "zh",
            "model": "batch-model",
            "document_mode": "other",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "display_name": "sample",
            "source_lang": "en",
            "document_mode": "other",
        }
    ]


def test_upload_pdf_overlay_non_other_mode_forces_auto_source_lang(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_pdf,
        display_name,
        dpi,
        start_page,
        end_page,
        translate_source_lang,
        translate_target_lang,
        translate_model,
        translate_mode,
        keep_lang,
        enable_translate,
        document_mode,
        creator_name="",
    ):
        captured.append(
            {
                "display_name": display_name,
                "source_lang": translate_source_lang,
                "document_mode": document_mode,
            }
        )
        return "d" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.pipeline.enqueue_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload",
        data={
            "translate": "on",
            "translate_mode": "batch",
            "source_lang": "en",
            "target_lang": "zh",
            "model": "batch-model",
            "document_mode": "general",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "display_name": "sample",
            "source_lang": "auto",
            "document_mode": "general",
        }
    ]


def test_upload_rejects_when_submit_quota_exceeded(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(
        "app.blueprints.main.routes.submit_quota.check_and_record_submission",
        lambda creator_name, remote_addr: (False, 3, 12.0),
    )

    resp = client.post(
        "/upload",
        data={
            "translate": "on",
            "translate_mode": "realtime",
            "target_lang": "en",
            "model": "quick-model",
            "document_mode": "general",
            "creator_name": "alice",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "sample.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 429


def test_invalid_job_routes(client):
    resp = client.get("/job/not-a-valid-job")
    assert resp.status_code == 404

    resp = client.get("/api/job/not-a-valid-job")
    assert resp.status_code == 404

    resp = client.get("/jobs/not-a-valid-job/file.pdf")
    assert resp.status_code == 404


def test_api_jobs_returns_json(client):
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert isinstance(payload, dict)
    assert "jobs" in payload


def test_editor_presence_heartbeat_records_active_editor(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "5" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "editable",
            "job_type": "ocr_overlay",
            "document_mode": "form",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="ocr_overlay",
        stage="completed",
        status="completed",
        job_name="editable",
        payload={"creator_name": "alice"},
    )

    resp = client.post(f"/api/job/{job_id}/editor-presence")

    assert resp.status_code == 200
    payload = client.get("/api/jobs").get_json()
    assert payload["can_view_active_editors"] is False
    job = next(item for item in payload["jobs"] if item["job_id"] == job_id)
    assert job["active_editors"] == []

    presence_resp = client.get("/api/editor-presence")
    assert presence_resp.status_code == 403


def test_api_jobs_includes_active_editor_names(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "6" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "active-editor",
            "job_type": "ocr_overlay",
            "document_mode": "form",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="ocr_overlay",
        stage="completed",
        status="completed",
        job_name="active-editor",
        payload={"creator_name": "alice"},
    )
    job_store.upsert_editor_presence(
        job_id=job_id,
        work_id="NE025",
        display_name="Ryan Huang",
    )
    monkeypatch.setattr("app.blueprints.api.routes.authz_service.user_is_admin", lambda _user: True)

    payload = client.get("/api/jobs").get_json()
    job = next(item for item in payload["jobs"] if item["job_id"] == job_id)

    assert len(job["active_editors"]) == 1
    assert job["active_editors"][0]["work_id"] == "NE025"
    assert job["active_editors"][0]["display_name"] == "Ryan Huang"
    assert job["active_editors"][0]["seconds_ago"] >= 0

    presence_payload = client.get("/api/editor-presence").get_json()
    assert presence_payload["can_view_active_editors"] is True
    assert presence_payload["presence"][job_id][0]["work_id"] == "NE025"


def test_build_jobs_list_hides_active_editors_for_owner_scoped_view(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "7" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "owner-view",
            "job_type": "ocr_overlay",
            "document_mode": "form",
            "owner_work_id": "USER01",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="ocr_overlay",
        stage="completed",
        status="completed",
        job_name="owner-view",
        owner_work_id="USER01",
        payload={"creator_name": "user"},
    )
    job_store.upsert_editor_presence(
        job_id=job_id,
        work_id="ADMIN01",
        display_name="Admin User",
    )

    with app.test_request_context():
        owner_jobs = jobs.build_jobs_list(
            job_type="ocr_overlay",
            owner_work_id="USER01",
            include_all=False,
        )
        admin_jobs = jobs.build_jobs_list(
            job_type="ocr_overlay",
            include_all=True,
        )

    owner_job = next(item for item in owner_jobs if item["job_id"] == job_id)
    admin_job = next(item for item in admin_jobs if item["job_id"] == job_id)
    assert owner_job["active_editors"] == []
    assert admin_job["active_editors"][0]["work_id"] == "ADMIN01"


def test_build_jobs_list_includes_status_file_errors(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    overlay_id = "8" * 32
    overlay_dir = tmp_path / "jobs" / overlay_id
    overlay_dir.mkdir(parents=True)
    jobs.write_job_meta(
        overlay_dir,
        {
            "job_name": "overlay-failed",
            "job_type": "ocr_overlay",
            "document_mode": "form",
        },
    )
    jobs.write_batch_status(
        overlay_dir,
        "failed",
        error="PDF 原版面翻譯單段請求連續失敗 3 次，已中斷任務：Request timed out.",
    )
    job_store.delete_job(overlay_id)
    job_store.create_job(
        job_id=overlay_id,
        job_type="ocr_overlay",
        stage="translate",
        status="running",
        job_name="overlay-failed",
        payload={
            "last_warning": "第 2 次 PDF 原版面翻譯單段請求失敗：Request timed out.",
            "last_warning_at": 123.0,
        },
    )

    doc_id = "9" * 32
    doc_dir = tmp_path / "jobs" / doc_id
    doc_dir.mkdir(parents=True)
    jobs.write_job_meta(
        doc_dir,
        {
            "job_name": "doc-failed",
            "job_type": "doc_workspace",
        },
    )
    doc_workspace.write_doc_status(
        doc_dir,
        "failed",
        error="PDF 翻譯重建請求連續失敗 3 次，已中斷任務：Request timed out.",
    )
    job_store.delete_job(doc_id)
    job_store.create_job(
        job_id=doc_id,
        job_type="doc_workspace",
        stage="failed",
        status="running",
        job_name="doc-failed",
        payload={
            "last_warning": "第 2 次 PDF 翻譯重建請求失敗：Request timed out.",
            "last_warning_at": 456.0,
        },
    )

    with app.test_request_context():
        overlay_jobs = jobs.build_jobs_list(job_type="ocr_overlay", include_all=True)
        doc_jobs = jobs.build_jobs_list(job_type="doc_workspace", include_all=True)

    overlay_job = next(item for item in overlay_jobs if item["job_id"] == overlay_id)
    doc_job = next(item for item in doc_jobs if item["job_id"] == doc_id)
    assert overlay_job["error"].startswith("PDF 原版面翻譯單段請求連續失敗 3 次")
    assert doc_job["error"].startswith("PDF 翻譯重建請求連續失敗 3 次")
    assert overlay_job["last_warning"].startswith("第 2 次 PDF 原版面翻譯單段請求失敗")
    assert overlay_job["last_warning_at"] == 123.0
    assert doc_job["last_warning"].startswith("第 2 次 PDF 翻譯重建請求失敗")
    assert doc_job["last_warning_at"] == 456.0


def test_doc_workspace_jobs_include_structure_markdown_download(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "DOC_WORKSPACE_JOB_ROOT", tmp_path / "pdf_rebuild")
    job_id = "7" * 32
    job_dir = state.DOC_WORKSPACE_JOB_ROOT / job_id
    structure_dir = job_dir / "structure"
    structure_dir.mkdir(parents=True)
    (structure_dir / "doc.md").write_text("# OCR text\n\n人工髖關節", encoding="utf-8")
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "測試文件",
            "job_type": "doc_workspace",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="doc_workspace",
        stage="completed",
        status="completed",
        job_name="測試文件",
        payload={},
    )
    job_store.register_artifact(job_id, "structure_md", "structure/doc.md")

    with app.test_request_context():
        doc_jobs = jobs.build_jobs_list(job_type="doc_workspace", include_all=True)

    doc_job = next(item for item in doc_jobs if item["job_id"] == job_id)
    assert doc_job["structure_md_url"].endswith(f"/jobs/{job_id}/structure/doc.md")
    assert doc_job["structure_download_name"] == "測試文件_structure.md"


def test_fail_job_writes_single_status_source(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "a" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "failed-job",
            "job_type": "word_translate",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="word_translate",
        stage="translate",
        status="running",
        job_name="failed-job",
    )

    completed_at = jobs.fail_job(
        job_dir,
        stage="translate",
        error_message="Word 翻譯請求連續失敗 3 次，已中斷任務：Request timed out.",
        extra_meta={"translate_completed_at": 123.0},
    )

    record = job_store.get_job(job_id)
    meta = jobs.load_job_meta(job_dir)
    assert record is not None
    assert record.status == "failed"
    assert record.stage == "translate"
    assert record.error_message.startswith("Word 翻譯請求連續失敗 3 次")
    assert meta["error"].startswith("Word 翻譯請求連續失敗 3 次")
    assert meta["processing_completed_at"] == completed_at
    assert meta["failed_at"] == completed_at
    assert meta["translate_completed_at"] == 123.0


def test_ocr_retry_warning_is_visible_in_jobs_list(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "b" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "ocr-retry",
            "job_type": "ocr_overlay",
            "document_mode": "form",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="ocr_overlay",
        stage="ocr",
        status="running",
        job_name="ocr-retry",
    )

    def fake_run_pipeline(*args, **kwargs):
        kwargs["progress_cb"]("ocr", 1, 3, "第 1 次 OCR API 請求失敗：Request timed out.")
        kwargs["progress_cb"]("ocr", 1, 3, "第 2 次 OCR API 請求失敗：Request timed out.")
        raise RuntimeError("OCR API 請求連續失敗 3 次，已中斷任務：Request timed out.")

    monkeypatch.setattr(pipeline, "run_pipeline", fake_run_pipeline)

    pipeline.run_ocr_pipeline_job(
        job_id=job_id,
        job_dir=job_dir,
        pdf_path=tmp_path / "source.pdf",
        dpi=150,
        start_page=1,
        end_page=None,
        page_numbers=None,
        translate_source_lang="auto",
        enable_translate=False,
        translate_target_lang="en",
        translate_model="model",
        translate_mode="batch",
        keep_lang="all",
        document_mode="form",
        cancel_event=threading.Event(),
    )

    with app.test_request_context():
        payload = jobs.build_jobs_list(job_type="ocr_overlay", include_all=True)

    job = next(item for item in payload if item["job_id"] == job_id)
    assert job["job_status"] == "failed"
    assert job["last_warning"].startswith("第 2 次 OCR API 請求失敗")
    assert [warning["message"] for warning in job["recent_warnings"]] == [
        "第 1 次 OCR API 請求失敗：Request timed out.",
        "第 2 次 OCR API 請求失敗：Request timed out.",
    ]
    assert job["error"].startswith("OCR API 請求連續失敗 3 次")


def test_doc_workspace_structure_retry_warning_is_visible(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "c" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "doc-structure-retry",
            "job_type": "doc_workspace",
        },
    )
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="doc_workspace",
        stage="extract",
        status="running",
        job_name="doc-structure-retry",
    )

    def fake_extract_pdf_to_markdown(pdf_path, out_dir, dpi=150, warning_callback=None):
        assert warning_callback is not None
        warning_callback("第 1 次 PDF 重建結構 API 請求失敗：Request timed out.")
        warning_callback("第 2 次 PDF 重建結構 API 請求失敗：Request timed out.")
        raise RuntimeError("PDF 重建結構 API 請求連續失敗 3 次，已中斷任務：Request timed out.")

    monkeypatch.setattr(doc_workspace.pp_structure, "extract_pdf_to_markdown", fake_extract_pdf_to_markdown)

    doc_workspace.run_doc_workspace_job(
        job_id=job_id,
        job_dir=job_dir,
        pdf_path=tmp_path / "source.pdf",
        source_lang="auto",
        target_lang="en",
    )

    with app.test_request_context():
        payload = jobs.build_jobs_list(job_type="doc_workspace", include_all=True)

    job = next(item for item in payload if item["job_id"] == job_id)
    assert job["job_status"] == "failed"
    assert job["last_warning"].startswith("第 2 次 PDF 重建結構 API 請求失敗")
    assert [warning["message"] for warning in job["recent_warnings"]] == [
        "第 1 次 PDF 重建結構 API 請求失敗：Request timed out.",
        "第 2 次 PDF 重建結構 API 請求失敗：Request timed out.",
    ]
    assert job["error"].startswith("PDF 重建結構 API 請求連續失敗 3 次")


def test_completed_job_clears_warning_summary_but_keeps_recent_warning_events(app, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    job_id = "d" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    jobs.write_job_meta(job_dir, {"job_name": "completed-with-retry", "job_type": "ocr_overlay"})
    job_store.delete_job(job_id)
    job_store.create_job(
        job_id=job_id,
        job_type="ocr_overlay",
        stage="ocr",
        status="running",
        job_name="completed-with-retry",
    )

    jobs.record_job_warning(job_dir, stage="ocr", message="第 1 次 TABLE RECOGNTION V2 API 請求失敗：Request timed out.")
    jobs.set_job_state(job_dir, status="completed", stage="completed", completed_at=123.0)

    with app.test_request_context():
        payload = jobs.build_jobs_list(job_type="ocr_overlay", include_all=True)

    job = next(item for item in payload if item["job_id"] == job_id)
    assert job["job_status"] == "completed"
    assert job["last_warning"] is None
    assert job["recent_warnings"][0]["message"].startswith("第 1 次 TABLE RECOGNTION V2 API 請求失敗")


def test_user_is_admin_falls_back_to_local_role(app):
    auth_store.upsert_user_role_for_work_id(
        work_id="ADMIN02",
        role_name=auth_store.ROLE_ADMIN,
        display_name="Admin Two",
    )
    user = SimpleNamespace(work_id="ADMIN02", role_names=(auth_store.ROLE_EDITOR,), is_admin=False)

    with app.app_context():
        assert authz_service.user_is_admin(user) is True


def test_api_job_data_includes_unprocessed_pdf_pages(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr("app.blueprints.api.routes.authz_service.can_access_job", lambda user, job_id: True)
    job_id = "f" * 32
    job_dir = tmp_path / "jobs" / job_id
    ocr_dir = job_dir / "ocr_json"
    ocr_dir.mkdir(parents=True)

    doc = fitz.open()
    for _ in range(3):
        doc.new_page(width=200, height=300)
    doc.save((job_dir / f"{job_id}.pdf").as_posix())
    doc.close()

    (ocr_dir / "page_0002_res_with_pdf_coords.json").write_text(
        json.dumps(
            {
                "page_index_0based": 1,
                "input_path": "page2.png",
                "coord_transform": {"image_size_px": [1000, 1500]},
                "rec_polys": [[[10, 20], [110, 20], [110, 60], [10, 60]]],
                "rec_texts": ["translated page"],
                "edit_texts": ["translated page"],
                "rec_scores": [0.99],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (job_dir / "edits.json").write_text(
        json.dumps(
            {
                "pages": [
                    {
                        "page_index_0based": 2,
                        "boxes": [
                            {
                                "id": 300000,
                                "bbox": {"x": 20, "y": 30, "w": 80, "h": 40},
                                "text": "manual region translation",
                                "font_size": 25,
                                "color": "#0000ff",
                                "text_align": "left",
                                "rotation": 0,
                                "auto_generated": True,
                                "no_clip": True,
                            }
                        ],
                    }
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    resp = client.get(f"/api/job/{job_id}")

    assert resp.status_code == 200
    pages = resp.get_json()["pages"]
    assert [page["page_index_0based"] for page in pages] == [0, 1, 2]
    assert pages[0]["rec_polys"] == []
    assert pages[0]["image_url"]
    assert pages[1]["rec_texts"] == ["translated page"]
    assert pages[2]["rec_texts"] == ["manual region translation"]
    assert pages[2]["edit_texts"] == ["manual region translation"]
    assert pages[2]["box_ids"] == [300000]
    assert pages[2]["image_url"]
    assert (job_dir / "images" / "editor_page_0001.png").exists()
    assert (job_dir / "images" / "editor_page_0003.png").exists()


def test_api_template_source_job_data_only_includes_processed_pages(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates" / "jobs")
    monkeypatch.setattr("app.blueprints.api.routes.authz_service.can_access_job", lambda user, job_id: True)
    job_id = "e" * 32
    job_dir = tmp_path / "templates" / "jobs" / job_id
    ocr_dir = job_dir / "ocr_json"
    ocr_dir.mkdir(parents=True)

    jobs.write_job_meta(
        job_dir,
        {
            "job_name": "template-source",
            "job_type": "template_source",
            "document_mode": "scanned",
        },
    )
    doc = fitz.open()
    for _ in range(3):
        doc.new_page(width=200, height=300)
    doc.save((job_dir / f"{job_id}.pdf").as_posix())
    doc.close()

    (ocr_dir / "page_0002_res_with_pdf_coords.json").write_text(
        json.dumps(
            {
                "page_index_0based": 1,
                "input_path": "page2.png",
                "coord_transform": {"image_size_px": [1000, 1500]},
                "rec_polys": [[[10, 20], [110, 20], [110, 60], [10, 60]]],
                "rec_texts": ["template page"],
                "edit_texts": ["template page"],
                "rec_scores": [0.99],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    resp = client.get(f"/api/job/{job_id}")

    assert resp.status_code == 200
    pages = resp.get_json()["pages"]
    assert [page["page_index_0based"] for page in pages] == [1]
    assert pages[0]["rec_texts"] == ["template page"]
    assert not (job_dir / "images" / "editor_page_0001.png").exists()
    assert not (job_dir / "images" / "editor_page_0003.png").exists()


def test_doc_jobs_download_docx_returns_zip(client, monkeypatch):
    captured = {}

    def fake_zip(job_ids, job_type):
        captured["job_ids"] = job_ids
        captured["job_type"] = job_type
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as zf:
            zf.writestr("sample_translated.docx", b"docx")
        stream.seek(0)
        return stream, 1

    monkeypatch.setattr(jobs, "build_docx_zip", fake_zip)

    resp = client.post("/api/doc-jobs/download-docx", json={"job_ids": ["a" * 32]})

    assert resp.status_code == 200
    assert resp.mimetype == "application/zip"
    assert captured == {"job_ids": {"a" * 32}, "job_type": "doc_workspace"}
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        assert zf.namelist() == ["sample_translated.docx"]


def test_word_jobs_download_docx_requires_selected_jobs(client):
    resp = client.post("/api/word-jobs/download-docx", json={"job_ids": []})

    assert resp.status_code == 400
    assert resp.get_json()["error"] == "No valid job IDs selected."


def test_doc_jobs_stream_returns_sse(client, monkeypatch):
    monkeypatch.setattr(
        jobs,
        "build_jobs_list",
        lambda job_type=None, **kwargs: [{"job_id": "a" * 32, "job_type": job_type}],
    )

    resp = client.get("/api/doc-jobs/stream", buffered=False)

    assert resp.status_code == 200
    assert resp.mimetype == "text/event-stream"
    first_chunk = next(resp.response).decode("utf-8")
    assert "event: jobs" in first_chunk
    assert '"job_type": "doc_workspace"' in first_chunk
    resp.close()


def test_word_jobs_stream_returns_sse(client, monkeypatch):
    monkeypatch.setattr(
        jobs,
        "build_jobs_list",
        lambda job_type=None, **kwargs: [{"job_id": "b" * 32, "job_type": job_type}],
    )

    resp = client.get("/api/word-jobs/stream", buffered=False)

    assert resp.status_code == 200
    assert resp.mimetype == "text/event-stream"
    first_chunk = next(resp.response).decode("utf-8")
    assert "event: jobs" in first_chunk
    assert '"job_type": "word_translate"' in first_chunk
    resp.close()


def test_run_ocr_pipeline_job_skips_paragraph_align_for_general_force(tmp_path, monkeypatch):
    job_id = "d" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    pdf_path = job_dir / f"{job_id}.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(pipeline.jobs, "set_active_upload", lambda payload: None)
    monkeypatch.setattr(pipeline.jobs, "clear_active_upload", lambda current_job_id: None)
    monkeypatch.setattr(pipeline.jobs, "set_job_state", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline.jobs, "write_batch_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline.jobs, "write_batch_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        pipeline.jobs.job_store,
        "get_job",
        lambda current_job_id: None,
    )
    monkeypatch.setattr(
        pipeline.jobs.job_store,
        "deserialize_payload",
        lambda record: {},
    )
    monkeypatch.setattr(
        pipeline.jobs.job_store,
        "update_job",
        lambda *args, **kwargs: None,
    )

    captured_modes: list[str] = []
    monkeypatch.setattr(
        pipeline,
        "run_pipeline",
        lambda **kwargs: captured_modes.append(str(kwargs.get("document_mode") or "")),
    )

    called_align: list[Path] = []
    monkeypatch.setattr(
        pipeline.ocr,
        "update_pp_json_should_translate",
        lambda current_job_dir: called_align.append(Path(current_job_dir)),
    )

    pipeline.run_ocr_pipeline_job(
        job_id=job_id,
        job_dir=job_dir,
        pdf_path=pdf_path,
        dpi=200,
        start_page=1,
        end_page=None,
        translate_source_lang="auto",
        translate_target_lang="en",
        translate_model="dummy-model",
        translate_mode="batch",
        keep_lang="all",
        enable_translate=False,
        document_mode="general_force",
        cancel_event=threading.Event(),
    )

    assert captured_modes == ["general_force"]
    assert called_align == []


def test_glossary_get(client):
    resp = client.get("/api/glossary")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert isinstance(payload, dict)
    assert payload.get("ok") is True


def test_document_templates_crud(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates" / "jobs")

    resp = client.get("/api/document-templates")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["ok"] is True
    assert payload["templates"] == []

    create_resp = client.post(
        "/api/document-templates",
        json={
            "name": "表單 A",
            "pages": [
                {
                    "page_index_0based": 0,
                    "boxes": [
                        {
                            "x_ratio": 0.1,
                            "y_ratio": 0.2,
                            "w_ratio": 0.3,
                            "h_ratio": 0.04,
                            "text": "Inspection Frequency",
                            "font_size": 18,
                            "color": "#112233",
                            "text_align": "center",
                            "rotation": 90,
                            "no_clip": True,
                        }
                    ],
                }
            ],
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.get_json()["template"]
    assert created["name"] == "表單 A"
    assert created["status"] == "saved"
    assert created["pages"][0]["boxes"][0]["rotation"] == 90
    assert created["pages"][0]["boxes"][0]["text_align"] == "center"

    stored = client.get("/api/document-templates").get_json()["templates"]
    assert stored[0]["pages"][0]["boxes"][0]["x_ratio"] == 0.1

    list_resp = client.get("/api/document-templates")
    assert list_resp.status_code == 200
    listed = list_resp.get_json()["templates"]
    assert len(listed) == 1
    assert listed[0]["id"] == created["id"]

    rename_resp = client.patch(
        f"/api/document-templates/{created['id']}/name",
        json={"name": "表單 B"},
    )
    assert rename_resp.status_code == 200
    renamed = rename_resp.get_json()["template"]
    assert renamed["name"] == "表單 B"
    assert renamed["pages"][0]["boxes"][0]["text"] == "Inspection Frequency"

    empty_rename_resp = client.patch(
        f"/api/document-templates/{created['id']}/name",
        json={"name": "   "},
    )
    assert empty_rename_resp.status_code == 400

    listed_after_rename = client.get("/api/document-templates").get_json()["templates"]
    assert listed_after_rename[0]["name"] == "表單 B"

    delete_resp = client.delete(f"/api/document-templates/{created['id']}")
    assert delete_resp.status_code == 200
    assert delete_resp.get_json()["deleted"] is True

    final_resp = client.get("/api/document-templates")
    assert final_resp.get_json()["templates"] == []


def test_document_templates_are_global_when_owner_access_enabled(app):
    with app.app_context():
        created = document_templates.save_document_template(
            {
                "name": "全域模板",
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Template Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="owner-a",
        )
        all_templates = document_templates.load_document_templates(
            owner_work_id="owner-b",
            include_all=False,
        )

    assert [template["id"] for template in all_templates] == [created["id"]]


def test_document_templates_payload_includes_creator(client, app, monkeypatch):
    with app.app_context():
        document_templates.save_document_template(
            {
                "name": "建立者模板",
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Template Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="NE025",
        )

    def fake_snapshot(work_id):
        if work_id == "NE025":
            return SimpleNamespace(work_id="NE025", display_name="Ryan Huang")
        return None

    monkeypatch.setattr("app.blueprints.api.routes.auth_store.get_local_user_snapshot", fake_snapshot)

    resp = client.get("/api/document-templates")
    payload = resp.get_json()

    assert resp.status_code == 200
    assert payload["templates"][0]["creator_work_id"] == "NE025"
    assert payload["templates"][0]["creator_label"] == "Ryan Huang"


def test_document_templates_export_payload(app):
    with app.app_context():
        created = document_templates.save_document_template(
            {
                "name": "備份模板",
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Template Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="NE025",
        )
        payload = document_templates.export_document_templates_payload()

    assert payload["template_count"] == 1
    assert payload["templates"][0]["id"] == created["id"]
    assert payload["templates"][0]["owner_work_id"] == "NE025"


def test_document_templates_restore_replace(app, tmp_path):
    backup_path = tmp_path / "document_templates.json"
    with app.app_context():
        kept = document_templates.save_document_template(
            {
                "name": "還原模板",
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Restore Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="NE025",
        )
        document_templates.export_document_templates(backup_path)
        extra = document_templates.save_document_template(
            {
                "name": "應被移除",
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.4,
                                "y_ratio": 0.5,
                                "w_ratio": 0.2,
                                "h_ratio": 0.04,
                                "text": "Remove Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="NE026",
        )

        result = document_templates.restore_document_templates(backup_path, replace=True)
        templates = document_templates.load_document_templates(include_all=True)

    assert result["restored_count"] == 1
    assert result["skipped_count"] == 0
    assert [template["id"] for template in templates] == [kept["id"]]
    assert extra["id"] not in {template["id"] for template in templates}


def test_document_templates_restore_rebuilds_template_source_job(app, tmp_path, monkeypatch):
    source_job_id = "6" * 32
    backup_path = tmp_path / "document_templates.json"
    template_root = tmp_path / "templates" / "jobs"
    source_job_dir = template_root / source_job_id
    source_job_dir.mkdir(parents=True)
    (source_job_dir / "overlay_debug.pdf").write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", template_root)
    jobs.job_meta_path(source_job_dir).write_text(
        json.dumps(
            {
                "job_name": "template-source",
                "job_type": "template_source",
                "owner_work_id": "NE025",
                "document_mode": "scanned",
                "ocr_completed_at": 1780000000.0,
                "processing_started_at": 1779999900.0,
                "processing_completed_at": 1780000000.0,
                "progress": 1.0,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with app.app_context():
        created = document_templates.save_document_template(
            {
                "name": "來源狀態模板",
                "source_job_id": source_job_id,
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Template Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="NE025",
        )
        document_templates.export_document_templates(backup_path)
        job_store.delete_job(source_job_id)

        result = document_templates.restore_document_templates(backup_path, replace=True)
        record = job_store.get_job(source_job_id)

    assert result["restored_count"] == 1
    assert result["rebuilt_source_jobs"] == 1
    assert record is not None
    assert record.job_id == source_job_id
    assert record.job_type == "template_source"
    assert record.status == "completed"
    assert record.owner_work_id == "NE025"
    assert document_templates.get_document_template(created["id"], include_all=True) is not None


def test_document_template_source_jobs_are_global_status_only(client, app):
    source_job_id = "8" * 32
    with job_store.session_scope() as session:
        existing = session.get(job_store.JobRecord, source_job_id)
        if existing is not None:
            session.delete(existing)

    with app.app_context():
        job_store.create_job(
            job_id=source_job_id,
            job_type="template_source",
            stage="completed",
            status="completed",
            progress=1.0,
            job_name="來源文件",
            owner_work_id="owner-a",
        )
        document_templates.save_document_template(
            {
                "name": "全域模板",
                "source_job_id": source_job_id,
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "x_ratio": 0.1,
                                "y_ratio": 0.2,
                                "w_ratio": 0.3,
                                "h_ratio": 0.04,
                                "text": "Template Text",
                            }
                        ],
                    }
                ],
            },
            owner_work_id="owner-a",
        )

    resp = client.get("/api/document-templates/source-jobs")
    payload = resp.get_json()

    assert resp.status_code == 200
    assert payload["jobs"] == [
        {
            "job_id": source_job_id,
            "status_code": "completed",
            "status_label": "完成",
            "status": "完成",
            "can_open_editor": True,
        }
    ]
    assert "owner_work_id" not in payload["jobs"][0]
    assert "editor_url" not in payload["jobs"][0]


def test_delete_document_template_removes_source_job_dir(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TEMPLATE_JOB_ROOT", tmp_path / "templates" / "jobs")
    template_job_id = "7" * 32
    template_job_dir = state.TEMPLATE_JOB_ROOT / template_job_id
    template_job_dir.mkdir(parents=True)
    jobs.write_job_meta(
        template_job_dir,
        {
            "job_name": "template-source",
            "job_type": "template_source",
            "document_mode": "scanned",
        },
    )

    create_resp = client.post(
        "/api/document-templates",
        json={
            "name": "表單 A",
            "source_job_id": template_job_id,
            "pages": [
                {
                    "page_index_0based": 0,
                    "boxes": [
                        {
                            "x_ratio": 0.1,
                            "y_ratio": 0.2,
                            "w_ratio": 0.3,
                            "h_ratio": 0.04,
                            "text": "Inspection Frequency",
                        }
                    ],
                }
            ],
        },
    )
    template_id = create_resp.get_json()["template"]["id"]

    delete_resp = client.delete(f"/api/document-templates/{template_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.get_json()["deleted"] is True
    assert not template_job_dir.exists()


def test_update_merge_notice_status(client, tmp_path, monkeypatch):
    job_id = "c" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    jobs.write_merge_notices(
        job_dir,
        [
            {
                "notice_id": "p0001-l0001__p0001-l0002",
                "status": "pending",
                "primary_custom_id": "p0001-l0001",
                "secondary_custom_id": "p0001-l0002",
            }
        ],
    )

    resp = client.post(
        f"/api/job/{job_id}/merge-notices/p0001-l0001__p0001-l0002",
        json={
            "status": "accepted",
            "decision": "accept_merge",
            "manual_translation": "人工確認後譯文",
        },
    )

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["ok"] is True
    assert payload["notice"]["status"] == "accepted"
    assert payload["notice"]["decision"] == "accept_merge"
    assert payload["notice"]["manual_translation"] == "人工確認後譯文"
    assert payload["notice"]["reviewer"]["work_id"] == "anonymous"
    assert payload["notice"]["reviewed_at"]
    assert jobs.load_merge_notices(job_dir)[0]["status"] == "accepted"

    reject_resp = client.post(
        f"/api/job/{job_id}/merge-notices/p0001-l0001__p0001-l0002",
        json={"status": "rejected", "decision": "retranslate_segments"},
    )
    assert reject_resp.status_code == 200
    rejected = reject_resp.get_json()["notice"]
    assert rejected["status"] == "rejected"
    assert rejected["decision"] == "retranslate_segments"
    assert rejected["reviewer"]["work_id"] == "anonymous"
    assert rejected["reviewed_at"]


def test_realtime_debug_translations_loads_mirrored_output_root(tmp_path):
    output_dir = tmp_path / "output" / "realtime_debug" / "chunks" / "chunk_0001"
    output_dir.mkdir(parents=True)
    (output_dir / "parsed_translations.json").write_text(
        json.dumps({"p0000-c0001": "Recovered from mirrored output"}, ensure_ascii=False),
        encoding="utf-8",
    )

    assert batch.load_realtime_debug_translations(tmp_path) == {
        "p0000-c0001": "Recovered from mirrored output"
    }


def test_batch_restore_uses_realtime_debug_translations_when_output_missing(client, tmp_path, monkeypatch):
    job_id = "e" * 32
    job_dir = tmp_path / "jobs" / job_id
    (job_dir / "realtime_debug" / "chunks" / "chunk_0001").mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    (job_dir / "batch_config.json").write_text(
        json.dumps({"document_mode": "general_force", "target_lang": "en"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (job_dir / "realtime_debug" / "chunks" / "chunk_0001" / "parsed_translations.json").write_text(
        json.dumps({"p0000-b0001": "Recovered header"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.load_ocr_pages",
        lambda current_job_dir: [{"page_index_0based": 0, "rec_texts": [], "rec_polys": []}],
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.load_pp_pages",
        lambda current_job_dir: {},
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.batch.build_edits_payload_from_translations",
        lambda ocr_pages, translations, **kwargs: {
            "pages": [
                {
                    "page_index_0based": 0,
                    "boxes": [{"id": 200001, "text": translations.get("p0000-b0001", "")}],
                }
            ]
        },
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(f"/api/job/{job_id}/batch-restore")

    assert resp.status_code == 200
    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    assert saved["pages"][0]["boxes"][0]["text"] == "Recovered header"


def test_save_job_writes_form_tm_from_editor_edits(client, tmp_path, monkeypatch):
    job_id = "a" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_PATH", tmp_path / "translation_memory.json")
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    with job_store.session_scope() as session:
        session.query(job_store.TranslationMemoryEntryRecord).delete()

    (job_dir / "batch_config.json").write_text(
        json.dumps({"document_mode": "form", "target_lang": "en"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    payload = {
        "pages": [
            {
                "page_index_0based": 0,
                "boxes": [
                    {
                        "id": 100000,
                        "deleted": False,
                        "bbox": {"x": 0, "y": 0, "w": 100, "h": 20},
                        "text": "Corrected translation",
                        "font_size": 16,
                        "no_clip": False,
                        "color": "#0000ff",
                        "text_align": "right",
                        "rotation": 90,
                        "auto_generated": True,
                        "tm_source_text": "表格內容",
                        "tm_source_normalized": "表格內容",
                        "tm_target_lang": "en",
                        "tm_document_mode": "form",
                    }
                ],
            }
        ]
    }

    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(f"/api/job/{job_id}/save", json=payload)
    assert resp.status_code == 200
    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    assert saved["pages"][0]["boxes"][0]["text_align"] == "right"
    assert saved["pages"][0]["boxes"][0]["rotation"] == 90

    entry = translation_memory.find_sql_entry(
        "表格內容",
        source_lang="auto",
        target_lang="en",
        document_mode="form",
    )
    assert entry is not None
    assert entry.source_text == "表格內容"
    assert entry.source_normalized == "表格內容"
    assert entry.target_text == "Corrected translation"
    assert entry.target_lang == "en"
    assert entry.document_mode == "form"
    assert entry.status == "approved"
    assert entry.source == "editor"
    assert entry.source_job_id == job_id
    assert entry.source_metadata == {"box_id": 100000, "page_index_0based": 0}
    assert not state.TRANSLATION_MEMORY_PATH.exists()



def test_save_job_writes_only_changed_non_prefilled_tm_boxes(client, tmp_path, monkeypatch):
    job_id = "b" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    with job_store.session_scope() as session:
        session.query(job_store.TranslationMemoryEntryRecord).delete()

    (job_dir / "batch_config.json").write_text(
        json.dumps(
            {"document_mode": "form", "source_lang": "zh-tw", "target_lang": "en"},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    existing_payload = {
        "pages": [
            {
                "page_index_0based": 0,
                "boxes": [
                    {"id": 1, "text": "Unchanged translation", "auto_generated": True},
                    {"id": 2, "text": "Prefilled translation", "auto_generated": True},
                    {"id": 3, "text": "Old translation", "auto_generated": True},
                ],
            }
        ]
    }
    (job_dir / "edits.json").write_text(
        json.dumps(existing_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    payload = {
        "pages": [
            {
                "page_index_0based": 0,
                "boxes": [
                    {
                        "id": 1,
                        "deleted": False,
                        "text": "Unchanged translation",
                        "auto_generated": True,
                        "tm_source_text": "未變更原文",
                        "tm_source_normalized": "未變更原文",
                        "tm_target_lang": "en",
                        "tm_document_mode": "form",
                    },
                    {
                        "id": 2,
                        "deleted": False,
                        "text": "Prefilled translation",
                        "auto_generated": True,
                        "tm_prefilled": True,
                        "tm_source_text": "已命中原文",
                        "tm_source_normalized": "已命中原文",
                        "tm_target_lang": "en",
                        "tm_document_mode": "form",
                    },
                    {
                        "id": 3,
                        "deleted": False,
                        "text": "Corrected translation",
                        "auto_generated": True,
                        "tm_source_text": "已修改原文",
                        "tm_source_normalized": "已修改原文",
                        "tm_target_lang": "en",
                        "tm_document_mode": "form",
                    },
                ],
            }
        ]
    }

    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(f"/api/job/{job_id}/save", json=payload)
    assert resp.status_code == 200

    assert translation_memory.find_sql_entry(
        "未變更原文",
        source_lang="zh-tw",
        target_lang="en",
        document_mode="form",
    ) is None
    assert translation_memory.find_sql_entry(
        "已命中原文",
        source_lang="zh-tw",
        target_lang="en",
        document_mode="form",
    ) is None
    changed_entry = translation_memory.find_sql_entry(
        "已修改原文",
        source_lang="zh-tw",
        target_lang="en",
        document_mode="form",
    )
    assert changed_entry is not None
    assert changed_entry.target_text == "Corrected translation"

def test_upload_word_workspace_accepts_doc(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_path,
        display_name,
        source_lang,
        target_lang,
        creator_name="",
        retain_terms_raw=None,
        **kwargs,
    ):
        captured.append(
            {
                "source_name": Path(source_path).name,
                "display_name": display_name,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "creator_name": creator_name,
                "system_prompt": kwargs.get("system_prompt", ""),
                "layout_mode": kwargs.get("layout_mode", ""),
                "translate_tables": kwargs.get("translate_tables", None),
            }
        )
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "system_prompt": "Use concise legal wording.",
            "layout_mode": "bilingual_below",
            "translate_tables": "false",
            "docx": (io.BytesIO(b"legacy doc"), "legacy.doc"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert len(captured) == 1
    assert Path(captured[0]["source_name"]).suffix == ".doc"
    assert captured[0]["display_name"] == "legacy"
    assert captured[0]["source_lang"] == "auto"
    assert captured[0]["target_lang"] == "en"
    assert captured[0]["creator_name"] == ""
    assert captured[0]["system_prompt"] == "Use concise legal wording."
    assert captured[0]["layout_mode"] == "bilingual_below"
    assert captured[0]["translate_tables"] is False


def test_upload_word_workspace_uses_one_local_provider_snapshot_for_all_files(
    app,
    client,
    tmp_path,
    monkeypatch,
):
    app.config.update(
        LOCAL_WORD_PROVIDER_ENABLED=True,
        LOCAL_WORD_MODEL="quality-local-model",
    )
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(
        "app.blueprints.main.routes._resolve_department_glossary_submission",
        lambda **kwargs: {},
    )
    monkeypatch.setattr(
        "app.blueprints.main.routes._enforce_submit_quota",
        lambda creator_name: None,
    )
    captured: list[dict[str, object]] = []

    def fake_enqueue(*args, **kwargs):
        captured.append(dict(kwargs))
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "translation_provider": "local",
            "layout_mode": "replace_original",
            "translate_tables": "true",
            "docx": [
                (io.BytesIO(b"first"), "first.docx"),
                (io.BytesIO(b"second"), "second.docx"),
            ],
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert len(captured) == 2
    assert {
        (row["translation_provider"], row["translation_model"])
        for row in captured
    } == {("local", "quality-local-model")}
    assert {row["layout_mode"] for row in captured} == {"bilingual_below"}
    assert {row["translate_tables"] for row in captured} == {True}


def test_upload_word_workspace_defaults_provider_to_cloud(
    app,
    client,
    tmp_path,
    monkeypatch,
):
    app.config["WORD_TRANSLATE_MODEL"] = "cloud-word-model"
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(
        "app.blueprints.main.routes._resolve_department_glossary_submission",
        lambda **kwargs: {},
    )
    monkeypatch.setattr(
        "app.blueprints.main.routes._enforce_submit_quota",
        lambda creator_name: None,
    )
    captured: dict[str, object] = {}
    audit_details: list[dict[str, object]] = []

    def fake_enqueue(*args, **kwargs):
        captured.update(kwargs)
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )
    monkeypatch.setattr(
        "app.blueprints.main.routes.audit_service.record_audit",
        lambda event, *, detail, **kwargs: audit_details.append(dict(detail)),
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "endpoint": "https://attacker.example/v1",
            "api_key": "plaintext-secret",
            "credential": "plaintext-credential",
            "docx": (io.BytesIO(b"docx"), "sample.docx"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured["translation_provider"] == "cloud"
    assert captured["translation_model"] == "cloud-word-model"
    serialized = json.dumps(
        {"enqueue": captured, "audit": audit_details},
        ensure_ascii=False,
    )
    assert "attacker.example" not in serialized
    assert "plaintext-secret" not in serialized
    assert "plaintext-credential" not in serialized


def test_upload_word_workspace_rejects_unavailable_provider(
    app,
    client,
    tmp_path,
    monkeypatch,
):
    app.config["LOCAL_WORD_PROVIDER_ENABLED"] = False
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(
        "app.blueprints.main.routes._resolve_department_glossary_submission",
        lambda **kwargs: {},
    )
    monkeypatch.setattr(
        "app.blueprints.main.routes._enforce_submit_quota",
        lambda creator_name: None,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "translation_provider": "local",
            "docx": (io.BytesIO(b"docx"), "sample.docx"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 400


@pytest.mark.parametrize(
    ("source_lang", "target_lang"),
    [
        ("en", "zh"),
        ("zh", "zh-cn"),
        ("en", "en"),
    ],
)
def test_upload_word_workspace_rejects_unsupported_local_language_direction(
    app,
    client,
    tmp_path,
    monkeypatch,
    source_lang,
    target_lang,
):
    app.config.update(
        LOCAL_WORD_PROVIDER_ENABLED=True,
        LOCAL_WORD_MODEL="quality-local-model",
    )
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(
        "app.blueprints.main.routes._enforce_submit_quota",
        lambda creator_name: None,
    )
    called = False

    def fake_enqueue(*args, **kwargs):
        nonlocal called
        called = True
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": source_lang,
            "target_lang": target_lang,
            "translation_provider": "local",
            "docx": (io.BytesIO(b"docx"), "sample.docx"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 400
    assert b"only supports" in resp.data
    assert called is False


def test_upload_word_workspace_defaults_to_translate_tables(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    monkeypatch.setattr("app.blueprints.main.routes._enforce_submit_quota", lambda creator_name: None)
    captured: list[dict[str, object]] = []

    def fake_enqueue(
        source_path,
        display_name,
        source_lang,
        target_lang,
        creator_name="",
        retain_terms_raw=None,
        **kwargs,
    ):
        captured.append({"translate_tables": kwargs.get("translate_tables", None)})
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "docx": (io.BytesIO(b"docx"), "sample.docx"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [{"translate_tables": True}]


def test_upload_word_workspace_defaults_invalid_layout_mode(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    monkeypatch.setattr("app.blueprints.main.routes._enforce_submit_quota", lambda creator_name: None)
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_path,
        display_name,
        source_lang,
        target_lang,
        creator_name="",
        retain_terms_raw=None,
        **kwargs,
    ):
        captured.append({
            "layout_mode": kwargs.get("layout_mode", ""),
            "translate_tables": kwargs.get("translate_tables", None),
        })
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "layout_mode": "side_by_side",
            "translate_tables": "unsupported",
            "docx": (io.BytesIO(b"docx"), "sample.docx"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [{"layout_mode": "replace_original", "translate_tables": True}]


def test_upload_word_workspace_preserves_chinese_display_name(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_path,
        display_name,
        source_lang,
        target_lang,
        creator_name="",
        retain_terms_raw=None,
        **kwargs,
    ):
        captured.append(
            {
                "source_name": Path(source_path).name,
                "display_name": display_name,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "creator_name": creator_name,
            }
        )
        return "b" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.word_translate.enqueue_word_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-word-workspace",
        data={
            "source_lang": "auto",
            "target_lang": "en",
            "docx": (io.BytesIO(b"docx"), "中文檔名.docx"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert len(captured) == 1
    assert Path(captured[0]["source_name"]).suffix == ".docx"
    assert captured[0]["display_name"] == "中文檔名"
    assert captured[0]["source_lang"] == "auto"
    assert captured[0]["target_lang"] == "en"
    assert captured[0]["creator_name"] == ""


def test_upload_doc_workspace_passes_source_language(client, tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr("app.blueprints.main.routes._resolve_department_glossary_submission", lambda **kwargs: {})
    captured: list[dict[str, str]] = []

    def fake_enqueue(
        source_path,
        display_name,
        source_lang,
        target_lang,
        creator_name="",
        owner_work_id="",
        system_prompt="",
    ):
        captured.append(
            {
                "source_name": Path(source_path).name,
                "display_name": display_name,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "creator_name": creator_name,
                "system_prompt": system_prompt,
            }
        )
        return "c" * 32

    monkeypatch.setattr(
        "app.blueprints.main.routes.doc_workspace.enqueue_doc_job_from_upload",
        fake_enqueue,
    )

    resp = client.post(
        "/upload-doc-workspace",
        data={
            "source_lang": "en",
            "target_lang": "zh",
            "creator_name": "bob",
            "system_prompt": "Use concise legal wording.",
            "pdf": (io.BytesIO(b"%PDF-1.4"), "source.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    assert captured == [
        {
            "source_name": captured[0]["source_name"],
            "display_name": "source",
            "source_lang": "en",
            "target_lang": "zh",
            "creator_name": "",
            "system_prompt": "Use concise legal wording.",
        }
    ]


def test_enqueue_doc_job_from_upload_stores_system_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "DOC_WORKSPACE_JOB_ROOT", tmp_path / "doc_jobs")
    captured: dict[str, object] = {}

    def fake_create_job(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("app.services.doc_workspace.jobs.job_store.create_job", fake_create_job)
    monkeypatch.setattr("app.services.doc_workspace.jobs.job_store.register_artifact", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.doc_workspace.jobs.notify_jobs_update", lambda: None)

    source_path = tmp_path / "source.pdf"
    source_path.write_bytes(b"%PDF-1.4")

    job_id = doc_workspace.enqueue_doc_job_from_upload(
        source_path,
        "sample",
        "auto",
        "en",
        system_prompt="Use concise legal wording.",
    )

    meta = jobs.load_job_meta(jobs.job_root_for_type("doc_workspace") / job_id)
    assert meta is not None
    assert meta["system_prompt"] == "Use concise legal wording."
    assert captured["payload"]["system_prompt"] == "Use concise legal wording."


def test_build_download_name_preserves_chinese_job_name():
    assert jobs.build_download_name("a" * 32, "中文檔名", ext="pdf", suffix="translate") == "中文檔名_translate.pdf"
    assert jobs.build_docx_name("a" * 32, "中文檔名") == "中文檔名_translated.docx"


def test_retranslate_region_replaces_overlapping_auto_boxes_only(client, tmp_path, monkeypatch):
    job_id = "b" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    (job_dir / "batch_config.json").write_text(
        json.dumps(
            {
                "document_mode": "form",
                "target_lang": "en",
                "model": "fake-model",
                "system_prompt": "translate",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (job_dir / "edits.json").write_text(
        json.dumps(
            {
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "id": 100000,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 10, "w": 80, "h": 20},
                                "text": "old auto",
                                "auto_generated": True,
                            },
                            {
                                "id": 5,
                                "deleted": False,
                                "bbox": {"x": 12, "y": 12, "w": 50, "h": 16},
                                "text": "manual keep",
                                "auto_generated": False,
                            },
                        ],
                    }
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.run_region_ocr",
        lambda current_job_dir, page_idx, bbox: {
            "page_index_0based": page_idx,
            "region_bbox": bbox,
            "rec_polys": [
                [[15, 15], [65, 15], [65, 25], [15, 25]],
                [[15, 28], [90, 28], [90, 40], [15, 40]],
            ],
            "rec_texts": ["補翻來源第一行", "補翻來源第二行"],
            "rec_scores": [0.99, 0.99],
        },
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.batch.translate_texts_for_region",
        lambda texts, **kwargs: ["merged paragraph translation"],
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(
        f"/api/job/{job_id}/retranslate-region",
        json={
            "page_index_0based": 0,
            "bbox": {"x": 0, "y": 0, "w": 120, "h": 60},
            "replace_existing": True,
        },
    )
    assert resp.status_code == 200

    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    boxes = saved["pages"][0]["boxes"]
    assert boxes[0]["deleted"] is True
    assert boxes[1]["deleted"] is False
    assert boxes[1]["text"] == "manual keep"
    assert boxes[2]["text"] == "merged paragraph translation"
    assert boxes[2]["auto_generated"] is True
    assert boxes[2]["no_clip"] is True
    assert boxes[2]["text_align"] == "left"
    assert boxes[2]["rotation"] == 0
    assert boxes[2]["source"] == "manual_region_retranslate"
    assert boxes[2]["tm_source_text"] == "補翻來源第一行\n補翻來源第二行"


def test_retranslate_region_uses_realtime_model_for_translation(client, tmp_path, monkeypatch):
    job_id = "e" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(state, "DOC_TRANSLATE_MODEL", "doc-model")
    monkeypatch.setattr(state, "PDF_REALTIME_TRANSLATE_MODEL", "realtime-model")

    (job_dir / "batch_config.json").write_text(
        json.dumps(
            {
                "document_mode": "general_force",
                "target_lang": "en",
                "model": "job-model",
                "system_prompt": "translate",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (job_dir / "edits.json").write_text(
        json.dumps({"pages": [{"page_index_0based": 0, "boxes": []}]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.run_region_ocr",
        lambda current_job_dir, page_idx, bbox: {
            "page_index_0based": page_idx,
            "region_bbox": bbox,
            "rec_polys": [[[15, 15], [65, 15], [65, 25], [15, 25]]],
            "rec_texts": ["補翻來源"],
            "rec_scores": [0.99],
        },
    )

    captured: dict[str, object] = {}

    def fake_translate(texts, **kwargs):
        captured["texts"] = texts
        captured["model_name"] = kwargs.get("model_name")
        return ["translated"]

    monkeypatch.setattr(
        "app.blueprints.api.routes.batch.translate_texts_for_region",
        fake_translate,
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(
        f"/api/job/{job_id}/retranslate-region",
        json={
            "page_index_0based": 0,
            "bbox": {"x": 0, "y": 0, "w": 120, "h": 60},
            "replace_existing": False,
        },
    )

    assert resp.status_code == 200
    assert captured["texts"] == ["補翻來源"]
    assert captured["model_name"] == "realtime-model"


def test_region_ocr_preview_returns_image_and_ocr_text(client, tmp_path, monkeypatch):
    job_id = "c" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.run_region_ocr",
        lambda current_job_dir, page_idx, bbox: {
            "page_index_0based": page_idx,
            "region_bbox": bbox,
            "merged_bbox": {"x": 10, "y": 10, "w": 50, "h": 25},
            "image_data_url": "data:image/png;base64,AAA",
            "rec_polys": [
                [[10, 10], [20, 10], [20, 20], [10, 20]],
                [[30, 10], [40, 10], [40, 20], [30, 20]],
            ],
            "rec_texts": ["第一行", "第二行"],
            "rec_scores": [0.9, 0.9],
        },
    )

    resp = client.post(
        f"/api/job/{job_id}/region-ocr-preview",
        json={
            "page_index_0based": 0,
            "bbox": {"x": 0, "y": 0, "w": 120, "h": 60},
        },
    )

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["ok"] is True
    assert payload["ocr_lines"] == ["第一行第二行"]
    assert payload["source_text"] == "第一行第二行"
    assert payload["image_data_url"] == "data:image/png;base64,AAA"
    assert payload["ocr_items"][0]["text"] == "第一行"


def test_retranslate_box_updates_only_target_box(client, tmp_path, monkeypatch):
    job_id = "f" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    (job_dir / "batch_config.json").write_text(
        json.dumps(
            {
                "document_mode": "general_force",
                "target_lang": "en",
                "model": "fake-model",
                "system_prompt": "translate",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (job_dir / "edits.json").write_text(
        json.dumps(
            {
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "id": 200001,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 10, "w": 80, "h": 20},
                                "text": "Old translation",
                                "auto_generated": True,
                                "tm_source_text": "舊原文",
                            },
                            {
                                "id": 200002,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 40, "w": 80, "h": 20},
                                "text": "Keep me",
                                "auto_generated": True,
                                "tm_source_text": "另一段",
                            },
                        ],
                    }
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.blueprints.api.routes.batch.translate_texts_for_region",
        lambda texts, **kwargs: ["Updated translation"],
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(
        f"/api/job/{job_id}/retranslate-box",
        json={
            "page_index_0based": 0,
            "box_id": 200001,
            "source_text": "修正後原文",
        },
    )

    assert resp.status_code == 200
    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    boxes = saved["pages"][0]["boxes"]
    assert boxes[0]["text"] == "Updated translation"
    assert boxes[0]["tm_source_text"] == "修正後原文"
    assert boxes[0]["source"] == "manual_box_retranslate"
    assert boxes[1]["text"] == "Keep me"


def test_retranslate_boxes_updates_multiple_targets(client, tmp_path, monkeypatch):
    job_id = "9" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    (job_dir / "batch_config.json").write_text(
        json.dumps(
            {
                "document_mode": "general_force",
                "target_lang": "en",
                "model": "fake-model",
                "system_prompt": "translate",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (job_dir / "edits.json").write_text(
        json.dumps(
            {
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "id": 200001,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 10, "w": 80, "h": 20},
                                "text": "Box one",
                                "auto_generated": False,
                            },
                            {
                                "id": 200002,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 40, "w": 80, "h": 20},
                                "text": "Box two",
                                "auto_generated": False,
                            },
                        ],
                    }
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.blueprints.api.routes.batch.translate_texts_for_region",
        lambda texts, **kwargs: [f"Translated::{text}" for text in texts],
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(
        f"/api/job/{job_id}/retranslate-boxes",
        json={
            "targets": [
                {
                    "page_index_0based": 0,
                    "box_id": 200001,
                    "source_text": "第一段",
                },
                {
                    "page_index_0based": 0,
                    "box_id": 200002,
                    "source_text": "第二段",
                },
            ]
        },
    )

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["updated_count"] == 2
    assert len(payload["items"]) == 2
    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    boxes = saved["pages"][0]["boxes"]
    assert boxes[0]["text"] == "Translated::第一段"
    assert boxes[0]["tm_source_text"] == "第一段"
    assert boxes[1]["text"] == "Translated::第二段"
    assert boxes[1]["tm_source_text"] == "第二段"


def test_glossary_retranslate_updates_matching_boxes_only_text(client, tmp_path, monkeypatch):
    job_id = "f" * 32
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(state, "JOB_ROOT", tmp_path / "jobs")

    (job_dir / "batch_config.json").write_text(
        json.dumps(
            {
                "document_mode": "general_force",
                "target_lang": "en",
                "model": "fake-model",
                "system_prompt": "translate",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (job_dir / "edits.json").write_text(
        json.dumps(
            {
                "pages": [
                    {
                        "page_index_0based": 0,
                        "boxes": [
                            {
                                "id": 200001,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 10, "w": 80, "h": 20},
                                "text": "Old translation",
                                "auto_generated": True,
                                "font_size": 19,
                                "color": "#112233",
                                "align": "center",
                                "tm_source_text": "這段有髖臼杯",
                                "tm_source_normalized": "這段有髖臼杯",
                            },
                            {
                                "id": 200003,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 25, "w": 80, "h": 20},
                                "text": "Another old translation",
                                "auto_generated": True,
                                "font_size": 21,
                                "color": "#445566",
                                "align": "right",
                                "tm_source_text": "另一段也有髖臼杯",
                                "tm_source_normalized": "另一段也有髖臼杯",
                            },
                            {
                                "id": 200002,
                                "deleted": False,
                                "bbox": {"x": 10, "y": 40, "w": 80, "h": 20},
                                "text": "Keep me",
                                "auto_generated": True,
                                "font_size": 17,
                                "color": "#778899",
                                "align": "left",
                                "tm_source_text": "另一段",
                                "tm_source_normalized": "另一段",
                            },
                        ],
                    }
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.blueprints.api.routes.glossary.load_combined_glossary",
        lambda: [("髖臼杯", "acetabular cup")],
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.batch.translate_texts_for_region",
        lambda texts, **kwargs: [f"Retranslated::{texts[0]}"],
    )
    monkeypatch.setattr(
        "app.blueprints.api.routes.ocr.apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits: Path(current_job_dir) / "edited.pdf",
    )

    resp = client.post(
        f"/api/job/{job_id}/glossary-retranslate",
        json={"cn": "髖臼杯"},
    )

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["updated_count"] == 2
    saved = json.loads((job_dir / "edits.json").read_text(encoding="utf-8"))
    boxes = saved["pages"][0]["boxes"]
    assert boxes[0]["text"] == "Retranslated::這段有髖臼杯"
    assert boxes[0]["bbox"] == {"x": 10, "y": 10, "w": 80, "h": 20}
    assert boxes[0]["font_size"] == 19
    assert boxes[0]["color"] == "#112233"
    assert boxes[0]["align"] == "center"
    assert boxes[0]["tm_source_text"] == "這段有髖臼杯"
    assert boxes[1]["text"] == "Retranslated::另一段也有髖臼杯"
    assert boxes[1]["bbox"] == {"x": 10, "y": 25, "w": 80, "h": 20}
    assert boxes[1]["font_size"] == 21
    assert boxes[1]["color"] == "#445566"
    assert boxes[1]["align"] == "right"
    assert boxes[2]["text"] == "Keep me"
