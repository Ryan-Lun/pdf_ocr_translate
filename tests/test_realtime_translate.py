from types import SimpleNamespace
import inspect

import pytest

from app.services import realtime_translate


def test_extract_batch_item_payload_reuses_batch_messages():
    custom_id, system_prompt, user_text = realtime_translate._extract_batch_item_payload(
        {
            "custom_id": "p0000-l0001",
            "body": {
                "messages": [
                    {"role": "system", "content": "base prompt"},
                    {"role": "user", "content": "source text"},
                ]
            },
        }
    )

    assert custom_id == "p0000-l0001"
    assert system_prompt == "base prompt"
    assert user_text == "source text"


def test_realtime_translate_defaults_to_three_retries():
    assert inspect.signature(realtime_translate._translate_item).parameters["max_retries"].default == 3
    assert inspect.signature(realtime_translate._translate_chunk).parameters["max_retries"].default == 3


def test_realtime_translate_item_failure_uses_chinese_error(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_TIMEOUT_SECONDS", "3.5")

    class _FailingRawResponse:
        async def create(self, **kwargs):
            raise TimeoutError("Request timed out.")

    class _FailingCompletions:
        with_raw_response = _FailingRawResponse()

    class _FailingChat:
        completions = _FailingCompletions()

    class _FailingClient:
        chat = _FailingChat()

    item = {
        "custom_id": "p0000-l0001",
        "body": {
            "messages": [
                {"role": "system", "content": "base prompt"},
                {"role": "user", "content": "第一段"},
            ]
        },
    }
    warnings: list[str] = []

    with pytest.raises(RuntimeError, match="PDF 原版面翻譯單段請求連續失敗 1 次"):
        __import__("asyncio").run(
            realtime_translate._translate_item(
                _FailingClient(),
                job_dir=tmp_path,
                chunk_label="chunk_0001",
                item=item,
                model_name="fake-model",
                request_delay=0,
                max_retries=1,
                warning_callback=warnings.append,
            )
        )
    assert warnings == ["第 1 次 PDF 原版面翻譯單段請求失敗：Request timed out. (read timeout=3.5s)"]


def test_realtime_translate_chunk_failure_does_not_fallback_to_singles(tmp_path, monkeypatch):
    calls = {"chunk": 0, "item": 0}

    async def fake_translate_chunk(*args, **kwargs):
        calls["chunk"] += 1
        warning_callback = kwargs.get("warning_callback")
        if warning_callback is not None:
            warning_callback("第 1 次 PDF 原版面翻譯批次區塊請求失敗：Request timed out.")
        raise RuntimeError("PDF 原版面翻譯批次區塊請求連續失敗 1 次，已中斷任務：Request timed out.")

    async def fake_translate_item(*args, **kwargs):
        calls["item"] += 1
        return "p0000-l0001", "translated"

    monkeypatch.setattr(realtime_translate, "_translate_chunk", fake_translate_chunk)
    monkeypatch.setattr(realtime_translate, "_translate_item", fake_translate_item)
    items = [
        {
            "custom_id": "p0000-l0001",
            "body": {"messages": [{"content": "base prompt"}, {"content": "第一段"}]},
        },
        {
            "custom_id": "p0000-l0002",
            "body": {"messages": [{"content": "base prompt"}, {"content": "第二段"}]},
        },
    ]
    warnings: list[str] = []

    with pytest.raises(RuntimeError, match="PDF 原版面翻譯批次區塊請求連續失敗"):
        __import__("asyncio").run(
            realtime_translate._translate_chunk_with_fallback(
                object(),
                job_dir=tmp_path,
                chunk_label="chunk_0001",
                items=items,
                model_name="fake-model",
                request_delay=0,
                warning_callback=warnings.append,
            )
        )

    assert calls == {"chunk": 1, "item": 0}
    assert warnings == ["第 1 次 PDF 原版面翻譯批次區塊請求失敗：Request timed out."]


def test_realtime_translate_chunk_counts_three_retry_attempts(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_TIMEOUT_SECONDS", "4.5")
    calls = {"create": 0}

    async def fake_acquire_async(model_name, estimated_tokens):
        return None

    async def fake_sleep(seconds):
        return None

    class _FailingRawResponse:
        async def create(self, **kwargs):
            calls["create"] += 1
            raise TimeoutError("Request timed out.")

    class _FailingCompletions:
        with_raw_response = _FailingRawResponse()

    class _FailingChat:
        completions = _FailingCompletions()

    class _FailingClient:
        chat = _FailingChat()

    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "acquire_async",
        fake_acquire_async,
    )
    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "update_from_headers",
        lambda model_name, headers: None,
    )
    monkeypatch.setattr(realtime_translate.asyncio, "sleep", fake_sleep)

    items = [
        {
            "custom_id": "p0000-l0001",
            "body": {"messages": [{"content": "base prompt"}, {"content": "第一段"}]},
        },
        {
            "custom_id": "p0000-l0002",
            "body": {"messages": [{"content": "base prompt"}, {"content": "第二段"}]},
        },
    ]
    warnings: list[str] = []

    with pytest.raises(RuntimeError, match="PDF 原版面翻譯批次區塊請求連續失敗 3 次"):
        __import__("asyncio").run(
            realtime_translate._translate_chunk(
                _FailingClient(),
                job_dir=tmp_path,
                chunk_label="chunk_0001",
                items=items,
                model_name="fake-model",
                request_delay=0,
                warning_callback=warnings.append,
            )
        )

    assert calls["create"] == 3
    assert warnings == [
        "第 1 次 PDF 原版面翻譯批次區塊請求失敗：Request timed out. (read timeout=4.5s)",
        "第 2 次 PDF 原版面翻譯批次區塊請求失敗：Request timed out. (read timeout=4.5s)",
        "第 3 次 PDF 原版面翻譯批次區塊請求失敗：Request timed out. (read timeout=4.5s)",
    ]


def test_chunk_roundtrip_serializes_and_parses_delimited_items():
    items = [
        {
            "custom_id": "p0000-l0001",
            "body": {
                "messages": [
                    {"role": "system", "content": "base prompt"},
                    {"role": "user", "content": "第一段"},
                ]
            },
        },
        {
            "custom_id": "p0000-l0002",
            "body": {
                "messages": [
                    {"role": "system", "content": "base prompt"},
                    {"role": "user", "content": "第二段"},
                ]
            },
        },
    ]

    serialized = realtime_translate._serialize_translation_chunk(items)
    assert "<<<p0000-l0001>>>" in serialized
    assert "<<<p0000-l0002>>>" in serialized

    parsed = realtime_translate._parse_translation_chunk_output(
        "<<<p0000-l0001>>>\nFirst section\n\n<<<p0000-l0002>>>\nSecond section",
        ["p0000-l0001", "p0000-l0002"],
    )
    assert parsed == {
        "p0000-l0001": "First section",
        "p0000-l0002": "Second section",
    }


def test_chunk_batch_items_respects_segment_limit():
    items = []
    for idx in range(3):
        items.append(
            {
                "custom_id": f"p0000-l000{idx}",
                "body": {
                    "messages": [
                        {"role": "system", "content": "base prompt"},
                        {"role": "user", "content": f"文字 {idx}"},
                    ]
                },
            }
        )

    chunks = realtime_translate._chunk_batch_items(items, max_segments=2, max_chars=100)
    assert [len(chunk) for chunk in chunks] == [2, 1]


def test_normalize_numbered_item_breaks_splits_later_items_on_same_line():
    text = "1. First step 2. Second step 3. Third step"

    assert realtime_translate._normalize_numbered_item_breaks(text) == (
        "1. First step\n2. Second step\n3. Third step"
    )


def test_normalize_numbered_item_breaks_preserves_single_item_line():
    text = "Section 2. Scope"

    assert realtime_translate._normalize_numbered_item_breaks(text) == text


def test_normalize_numbered_item_breaks_splits_first_item_after_colon():
    text = "Steps: 1. First step 2. Second step"

    assert realtime_translate._normalize_numbered_item_breaks(text) == (
        "Steps:\n1. First step\n2. Second step"
    )


def test_glossary_protection_wraps_and_restores_terms():
    protected = realtime_translate.batch.glossary.apply_glossary_with_protection(
        "本產品符合品質系統規範。",
        [("品質系統規範", "Quality System Regulation")],
    )

    assert "Quality System Regulation" in protected
    assert "[[[GLOSSARY_TERM_" in protected
    assert (
        realtime_translate.batch.glossary.restore_protected_glossary_terms(protected)
        == "本產品符合Quality System Regulation。"
    )


def test_normalize_realtime_translation_restores_terms_and_numbered_items():
    text = (
        "1. First step [[[GLOSSARY_TERM_0001::Quality System Regulation]]] "
        "2. Second step"
    )

    assert realtime_translate._normalize_realtime_translation(text) == (
        "1. First step Quality System Regulation\n2. Second step"
    )


def test_parse_translation_chunk_output_restores_required_glossary_terms():
    output = '<<<p0000-l0000>>>\nThe <term id="0001">Visual Appearance</term> shape'

    translations = realtime_translate._parse_translation_chunk_output(
        output,
        ["p0000-l0000"],
        {"p0000-l0000": {"0001": "Appearance"}},
    )

    assert translations == {"p0000-l0000": "The Appearance shape"}


def test_parse_translation_chunk_output_rejects_missing_required_glossary_terms():
    output = "<<<p0000-l0000>>>\nThe shape"

    with pytest.raises(RuntimeError, match="missing required glossary terms"):
        realtime_translate._parse_translation_chunk_output(
            output,
            ["p0000-l0000"],
            {"p0000-l0000": {"0001": "Appearance"}},
        )


def test_realtime_translate_item_retries_missing_required_glossary_term(tmp_path, monkeypatch):
    calls = {"count": 0}
    responses = ["The shape", '<term id="0001">Appearance</term>']

    async def fake_acquire_async(*args, **kwargs):
        return None

    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "acquire_async",
        fake_acquire_async,
    )
    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "update_from_headers",
        lambda *args, **kwargs: None,
    )

    class _FakeParsed:
        def __init__(self, content):
            self.choices = [
                type(
                    "Choice",
                    (),
                    {"message": type("Message", (), {"content": content})()},
                )()
            ]

    class _FakeRawResponse:
        headers = {}

        def __init__(self, content):
            self._content = content

        def parse(self):
            return _FakeParsed(self._content)

    class _FakeWithRawResponse:
        async def create(self, **kwargs):
            calls["count"] += 1
            return _FakeRawResponse(responses.pop(0))

    class _FakeCompletions:
        with_raw_response = _FakeWithRawResponse()

    class _FakeChat:
        completions = _FakeCompletions()

    class _FakeClient:
        chat = _FakeChat()

    item = {
        "custom_id": "p0000-l0000",
        "body": {
            "messages": [
                {"role": "system", "content": "translate"},
                {"role": "user", "content": '<term id="0001">Appearance</term>形狀'},
            ]
        },
    }

    custom_id, translated = __import__("asyncio").run(
        realtime_translate._translate_item(
            _FakeClient(),
            job_dir=tmp_path,
            chunk_label="chunk_0001",
            item=item,
            model_name="fake-model",
            request_delay=0,
            max_retries=2,
        )
    )

    assert custom_id == "p0000-l0000"
    assert translated == "Appearance"
    assert calls["count"] == 2




def test_realtime_chunk_requires_manual_review_for_partial_delimiter_response(tmp_path, monkeypatch):
    async def fake_acquire_async(model_name, estimated_tokens):
        return None

    async def fake_sleep(seconds):
        return None

    class _RawResponse:
        headers = {}

        def parse(self):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="<<<p0000-c0001>>>\nMerged translation"
                        )
                    )
                ]
            )

    class _WithRawResponse:
        async def create(self, **kwargs):
            return _RawResponse()

    class _Completions:
        with_raw_response = _WithRawResponse()

    class _Chat:
        completions = _Completions()

    class _Client:
        chat = _Chat()

    calls: list[str] = []

    async def fake_translate_item(client, **kwargs):
        custom_id = kwargs["item"]["custom_id"]
        calls.append(custom_id)
        return custom_id, f"Translation for {custom_id}"

    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "acquire_async",
        fake_acquire_async,
    )
    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "update_from_headers",
        lambda model_name, headers: None,
    )
    monkeypatch.setattr(realtime_translate.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(realtime_translate, "_translate_item", fake_translate_item)

    items = [
        {
            "custom_id": "p0000-c0001",
            "body": {"messages": [{"content": "base"}, {"content": "first segment"}]},
        },
        {
            "custom_id": "p0000-c0002",
            "body": {"messages": [{"content": "base"}, {"content": "second segment"}]},
        },
    ]

    result = __import__("asyncio").run(
        realtime_translate._translate_chunk(
            _Client(),
            job_dir=tmp_path,
            chunk_label="chunk_0001",
            items=items,
            model_name="fake-model",
            request_delay=0,
            max_retries=1,
        )
    )

    assert result == {"p0000-c0001": "Merged translation"}
    assert calls == []
    assert not realtime_translate.jobs.load_merge_notices(tmp_path)
    resolutions = __import__("json").loads(
        (tmp_path / "translation_resolutions.json").read_text(encoding="utf-8")
    )
    assert resolutions[0]["canonical_custom_id"] == "p0000-c0001"
    assert resolutions[0]["reserved_custom_ids"] == ["p0000-c0002"]

def test_realtime_chunk_requires_manual_review_for_overlap_merge(tmp_path, monkeypatch):
    async def fake_acquire_async(model_name, estimated_tokens):
        return None

    async def fake_sleep(seconds):
        return None

    class _RawResponse:
        headers = {}

        def parse(self):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="<<<p0003-c0013>>>\nMerged translation"
                        )
                    )
                ]
            )

    class _WithRawResponse:
        async def create(self, **kwargs):
            return _RawResponse()

    class _Completions:
        with_raw_response = _WithRawResponse()

    class _Chat:
        completions = _Completions()

    class _Client:
        chat = _Chat()

    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "acquire_async",
        fake_acquire_async,
    )
    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "update_from_headers",
        lambda model_name, headers: None,
    )
    monkeypatch.setattr(realtime_translate.asyncio, "sleep", fake_sleep)

    items = [
        {
            "custom_id": "p0003-c0013",
            "body": {"messages": [{"content": "base"}, {"content": "共同內容"}]},
        },
        {
            "custom_id": "p0003-b0007",
            "body": {"messages": [{"content": "base"}, {"content": "共同內容後續"}]},
        },
    ]

    result = __import__("asyncio").run(
        realtime_translate._translate_chunk(
            _Client(),
            job_dir=tmp_path,
            chunk_label="chunk_0001",
            items=items,
            model_name="fake-model",
            request_delay=0,
            max_retries=1,
        )
    )

    assert result == {"p0003-c0013": "Merged translation"}
    assert not realtime_translate.jobs.load_merge_notices(tmp_path)



def test_rejected_merge_retry_gets_new_pending_notice_id(tmp_path):
    jobs = realtime_translate.jobs
    jobs.upsert_merge_notice(
        tmp_path,
        {"notice_id": "primary__secondary", "status": "rejected"},
    )

    updated = jobs.upsert_merge_notice(
        tmp_path,
        {"notice_id": "primary__secondary", "status": "pending"},
    )

    assert updated is not None
    assert updated["notice_id"] == "primary__secondary__retry_1"
    assert [item["status"] for item in jobs.load_merge_notices(tmp_path)] == ["rejected", "pending"]


def test_extract_merge_notice_candidates_from_missing_delimiter():
    items = [
        {
            "custom_id": "p0009-b0007",
            "body": {
                "messages": [
                    {"role": "system", "content": "base prompt"},
                    {"role": "user", "content": "第一段原文"},
                ]
            },
        },
        {
            "custom_id": "p0010-b0002",
            "body": {
                "messages": [
                    {"role": "system", "content": "base prompt"},
                    {"role": "user", "content": "第二段原文"},
                ]
            },
        },
    ]

    candidates = realtime_translate._extract_merge_notice_candidates(
        "<<<p0009-b0007>>>\nMerged translation spanning both pages",
        items,
    )

    assert candidates == [
        {
            "notice_id": "p0009-b0007__p0010-b0002",
            "status": "pending",
            "primary_custom_id": "p0009-b0007",
            "secondary_custom_id": "p0010-b0002",
            "primary_page_index_0based": 9,
            "secondary_page_index_0based": 10,
            "primary_box_id": 200007,
            "secondary_box_id": 200002,
            "primary_kind": "b",
            "secondary_kind": "b",
            "source_text": "第一段原文\n第二段原文",
            "primary_source_text": "第一段原文",
            "secondary_source_text": "第二段原文",
            "suggested_translation": "Merged translation spanning both pages",
            "risk_reason": "missing_expected_segment_ids",
        }
    ]


def test_extract_merge_notice_candidates_when_first_segment_is_missing():
    items = [
        {
            "custom_id": "p0000-c0001",
            "body": {"messages": [{"role": "system", "content": "prompt"}, {"role": "user", "content": "第一段原文"}]},
        },
        {
            "custom_id": "p0000-c0002",
            "body": {"messages": [{"role": "system", "content": "prompt"}, {"role": "user", "content": "第二段原文"}]},
        },
    ]

    candidates = realtime_translate._extract_merge_notice_candidates(
        "<<<p0000-c0002>>>\nTranslation spanning both segments",
        items,
    )

    assert candidates[0]["primary_custom_id"] == "p0000-c0002"
    assert candidates[0]["secondary_custom_id"] == "p0000-c0001"
    assert candidates[0]["source_text"] == "第一段原文\n第二段原文"


def test_realtime_job_pauses_for_merge_review_without_finalizing(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    state_calls: list[dict[str, object]] = []
    status_calls: list[dict[str, object]] = []
    finalized = False

    monkeypatch.setattr(
        realtime_translate,
        "_prepare_realtime_plan",
        lambda *_args, **_kwargs: {
            "batch_items": [
                {
                    "custom_id": "p0000-c0001",
                    "body": {"messages": [{"role": "system", "content": "prompt"}, {"role": "user", "content": "source"}]},
                },
                {
                    "custom_id": "p0000-c0002",
                    "body": {"messages": [{"role": "system", "content": "prompt"}, {"role": "user", "content": "source 2"}]},
                },
            ],
            "prefilled": {},
            "ocr_pages": {},
            "pp_pages": {},
            "document_mode": "form",
            "target_lang": "en",
            "source_lang": "zh-tw",
            "key_map": {},
            "alias_map": {},
            "model_name": "fake-model",
        },
    )
    monkeypatch.setattr(
        realtime_translate,
        "_record_chunk_plan",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.openai_config,
        "create_async_client",
        lambda: object(),
    )

    async def pause_with_candidate(*_args, **_kwargs):
        realtime_translate.jobs.upsert_merge_notice(
            job_dir,
            {
                "notice_id": "p0000-c0001__p0000-c0002",
                "status": "pending",
            },
        )
        raise realtime_translate.MergeReviewRequired(1)

    monkeypatch.setattr(
        realtime_translate,
        "_translate_chunk_with_fallback",
        pause_with_candidate,
    )
    monkeypatch.setattr(
        realtime_translate.jobs,
        "set_job_state",
        lambda *args, **kwargs: state_calls.append(kwargs),
    )
    monkeypatch.setattr(
        realtime_translate.jobs,
        "write_batch_status",
        lambda *args, **kwargs: status_calls.append({"status": args[1] if len(args) > 1 else None, **kwargs}),
    )

    def fail_finalize(**_kwargs):
        nonlocal finalized
        finalized = True

    monkeypatch.setattr(realtime_translate.batch, "finalize_translation_job", fail_finalize)

    result = realtime_translate.run_realtime_translate_job(
        "c" * 32,
        job_dir,
        config={
            "target_lang": "en",
            "source_lang": "zh-tw",
            "model": "fake-model",
            "document_mode": "form",
            "translate_mode": "realtime",
        },
    )

    assert result is True
    assert finalized is False
    assert any(
        call.get("status") == "awaiting_merge_review"
        for call in state_calls
    )
    review_status = next(
        call for call in status_calls if call.get("status") == "awaiting_merge_review"
    )
    assert review_status["merge_review_required"] is True
    assert review_status["merge_review_pending_count"] == 1
    assert realtime_translate.jobs.load_merge_notices(job_dir)[0]["status"] == "pending"



def test_resume_after_merge_review_accepts_primary_only(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "batch_config.json").write_text("{}", encoding="utf-8")
    realtime_translate.jobs.write_merge_notices(
        job_dir,
        [
            {
                "notice_id": "p0000-c0001__p0000-c0002",
                "status": "accepted",
                "primary_custom_id": "p0000-c0001",
                "secondary_custom_id": "p0000-c0002",
                "manual_translation": "人工確認譯文",
            }
        ],
    )
    plan = {
        "batch_items": [
            {
                "custom_id": "p0000-c0001",
                "body": {"messages": [{"content": "prompt"}, {"content": "第一段"}]},
            },
            {
                "custom_id": "p0000-c0002",
                "body": {"messages": [{"content": "prompt"}, {"content": "第二段"}]},
            },
        ],
        "prefilled": {},
        "ocr_pages": [],
        "pp_pages": {},
        "document_mode": "form",
        "target_lang": "en",
        "source_lang": "zh-tw",
        "key_map": {},
        "alias_map": {},
        "model_name": "fake-model",
    }
    finalized: dict[str, object] = {}
    monkeypatch.setattr(realtime_translate, "_prepare_realtime_plan", lambda *_args, **_kwargs: plan)
    monkeypatch.setattr(
        realtime_translate.batch,
        "load_realtime_debug_translations",
        lambda _job_dir: {"p0000-c0001": "舊的模型譯文"},
    )
    monkeypatch.setattr(
        realtime_translate.batch,
        "finalize_translation_job",
        lambda **kwargs: finalized.update(kwargs),
    )
    monkeypatch.setattr(realtime_translate.jobs, "set_job_state", lambda *args, **kwargs: None)
    monkeypatch.setattr(realtime_translate.jobs, "write_batch_status", lambda *args, **kwargs: None)

    result = realtime_translate.resume_after_merge_review("c" * 32, job_dir)

    assert result == "completed"
    assert finalized["translations"] == {"p0000-c0001": "人工確認譯文"}
    assert finalized["backend_id"] == "realtime_merge_reviewed"



def test_resume_after_merge_review_recovers_valid_partial_chunk_segments(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    chunk_dir = job_dir / "realtime_debug" / "chunks" / "chunk_0001"
    chunk_dir.mkdir(parents=True)
    (job_dir / "batch_config.json").write_text("{}", encoding="utf-8")
    (chunk_dir / "response_attempt_3.txt").write_text(
        "<<<p0000-c0001>>>\n模型合併譯文\n<<<p0000-c0003>>>\n第三段譯文",
        encoding="utf-8",
    )
    realtime_translate.jobs.write_merge_notices(
        job_dir,
        [
            {
                "notice_id": "p0000-c0001__p0000-c0002",
                "status": "accepted",
                "primary_custom_id": "p0000-c0001",
                "secondary_custom_id": "p0000-c0002",
                "manual_translation": "人工確認譯文",
            }
        ],
    )
    plan = {
        "batch_items": [
            {"custom_id": "p0000-c0001", "body": {"messages": [{"content": "prompt"}, {"content": "第一段"}]}},
            {"custom_id": "p0000-c0002", "body": {"messages": [{"content": "prompt"}, {"content": "第二段"}]}},
            {"custom_id": "p0000-c0003", "body": {"messages": [{"content": "prompt"}, {"content": "第三段"}]}},
        ],
        "prefilled": {},
        "ocr_pages": [],
        "pp_pages": {},
        "document_mode": "form",
        "target_lang": "en",
        "source_lang": "zh-tw",
        "key_map": {},
        "alias_map": {},
        "model_name": "fake-model",
    }
    finalized: dict[str, object] = {}
    monkeypatch.setattr(realtime_translate, "_prepare_realtime_plan", lambda *_args, **_kwargs: plan)
    monkeypatch.setattr(realtime_translate.batch, "finalize_translation_job", lambda **kwargs: finalized.update(kwargs))
    monkeypatch.setattr(realtime_translate.jobs, "set_job_state", lambda *args, **kwargs: None)
    monkeypatch.setattr(realtime_translate.jobs, "write_batch_status", lambda *args, **kwargs: None)

    assert realtime_translate.resume_after_merge_review("c" * 32, job_dir) == "completed"
    assert finalized["translations"] == {
        "p0000-c0001": "人工確認譯文",
        "p0000-c0003": "第三段譯文",
    }


def test_finalize_translation_job_writes_realtime_restore_snapshot(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    monkeypatch.setattr(
        realtime_translate.batch.ocr,
        "apply_edits_to_pdf",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch.jobs,
        "write_batch_status",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch.jobs,
        "set_job_state",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch.translation_memory,
        "load_translation_memory",
        lambda: {},
    )
    monkeypatch.setattr(
        realtime_translate.batch.translation_memory,
        "write_translation_memory",
        lambda memory: None,
    )

    realtime_translate.batch.finalize_translation_job(
        job_id="a" * 32,
        job_dir=job_dir,
        ocr_pages=[{"page_index_0based": 0, "rec_texts": [], "rec_polys": []}],
        pp_pages={},
        document_mode="general_force",
        target_lang="en",
        source_lang="auto",
        key_map={},
        translations={"p0000-b0001": "Header", "p0000-c0000": "Cell"},
        status_meta={},
        backend_id="realtime",
    )

    raw_text = (job_dir / realtime_translate.state.BATCH_OUTPUT_NAME).read_text(encoding="utf-8")
    assert '"custom_id": "p0000-b0001"' in raw_text
    assert '"output_text": "Header"' in raw_text


def test_finalize_translation_job_skips_tm_write_when_overlay_tm_disabled(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    monkeypatch.setattr(realtime_translate.state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", False)
    monkeypatch.setattr(
        realtime_translate.batch.ocr,
        "apply_edits_to_pdf",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch.jobs,
        "write_batch_status",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch.jobs,
        "set_job_state",
        lambda *args, **kwargs: None,
    )

    called = {"load": 0, "write": 0}
    monkeypatch.setattr(
        realtime_translate.batch.translation_memory,
        "load_translation_memory",
        lambda: called.__setitem__("load", called["load"] + 1) or {},
    )
    monkeypatch.setattr(
        realtime_translate.batch.translation_memory,
        "write_translation_memory",
        lambda memory: called.__setitem__("write", called["write"] + 1),
    )

    realtime_translate.batch.finalize_translation_job(
        job_id="b" * 32,
        job_dir=job_dir,
        ocr_pages=[{"page_index_0based": 0, "rec_texts": [], "rec_polys": []}],
        pp_pages={},
        document_mode="general_force",
        target_lang="en",
        source_lang="auto",
        key_map={
            "p0000-b0001": {
                "source_text": "標題",
                "source_normalized": "標題",
            }
        },
        translations={"p0000-b0001": "Header"},
        status_meta={},
        backend_id="realtime",
    )

    assert called == {"load": 0, "write": 0}


def test_realtime_chunk_prompt_includes_tm_rules_when_later_item_has_reference(
    monkeypatch,
    tmp_path,
):
    captured: dict[str, str] = {}

    class _FakeParsed:
        choices = [
            type(
                "Choice",
                (),
                {
                    "message": type(
                        "Message",
                        (),
                        {"content": "<<<p0000-l0001>>>\nFirst\n\n<<<p0000-l0002>>>\nSecond"},
                    )()
                },
            )()
        ]

    class _FakeRawResponse:
        headers = {}

        def parse(self):
            return _FakeParsed()

    class _FakeWithRawResponse:
        async def create(self, **kwargs):
            captured["system_prompt"] = kwargs["messages"][0]["content"]
            return _FakeRawResponse()

    class _FakeCompletions:
        with_raw_response = _FakeWithRawResponse()

    class _FakeChat:
        completions = _FakeCompletions()

    class _FakeClient:
        chat = _FakeChat()

    async def fake_acquire_async(*args, **kwargs):
        return None

    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "acquire_async",
        fake_acquire_async,
    )
    monkeypatch.setattr(
        realtime_translate.rate_limiter.REALTIME_RATE_LIMITER,
        "update_from_headers",
        lambda *args, **kwargs: None,
    )

    items = [
        {
            "custom_id": "p0000-l0001",
            "body": {
                "messages": [
                    {"role": "system", "content": "base prompt"},
                    {"role": "user", "content": "第一段"},
                ]
            },
        },
        {
            "custom_id": "p0000-l0002",
            "body": {
                "messages": [
                    {
                        "role": "system",
                        "content": realtime_translate.batch._append_translation_memory_instruction(
                            "base prompt"
                        ),
                    },
                    {
                        "role": "user",
                        "content": "Current source text:\n<source>第二段</source>",
                    },
                ]
            },
        },
    ]

    translations = __import__("asyncio").run(
        realtime_translate._translate_chunk(
            _FakeClient(),
            job_dir=tmp_path,
            chunk_label="chunk_0001",
            items=items,
            model_name="fake-model",
            request_delay=0,
            max_retries=1,
        )
    )

    assert translations == {"p0000-l0001": "First", "p0000-l0002": "Second"}
    assert "cannot override the current source text" in captured["system_prompt"]
    assert "Required Glossary Term" in captured["system_prompt"]


def test_realtime_translate_job_completes_when_all_segments_are_sql_tm_exact(
    monkeypatch,
    tmp_path,
):
    tm = realtime_translate.batch.translation_memory
    monkeypatch.setattr(
        realtime_translate.state,
        "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY",
        True,
    )
    monkeypatch.setattr(realtime_translate.state, "TRANSLATION_MEMORY_ENABLED", True)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    monkeypatch.setattr(
        realtime_translate.batch.ocr,
        "load_ocr_pages",
        lambda current_job_dir: [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [],
            }
        ],
    )
    monkeypatch.setattr(
        realtime_translate.batch.ocr,
        "load_pp_pages",
        lambda current_job_dir: {},
    )
    monkeypatch.setattr(
        realtime_translate.batch.glossary,
        "load_combined_glossary",
        lambda: [],
    )

    def fake_retrieve_sql(source_text, **kwargs):
        exact = tm.TranslationMemoryMatch(
            entry_id=505,
            match_type="byte_exact",
            source_text=str(source_text),
            source_normalized=tm.normalize_source_text(str(source_text)),
            target_text="Confirm whether the equipment is operating normally.",
            source_lang="zh-tw",
            target_lang="en",
            document_mode="form",
            score=1.0,
        )
        return tm.TranslationMemoryRetrievalResult(
            source_text=str(source_text),
            source_normalized=tm.normalize_source_text(str(source_text)),
            source_lang="zh-tw",
            target_lang="en",
            document_mode="form",
            exact_match=exact,
            fuzzy_references=[],
            semantic_references=[],
        )

    monkeypatch.setattr(tm, "retrieve_sql", fake_retrieve_sql)
    monkeypatch.setattr(tm, "record_exact_reuse", lambda entry_ids: None)
    monkeypatch.setattr(
        realtime_translate.jobs,
        "set_job_state",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.jobs,
        "write_batch_status",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.jobs,
        "write_merge_notices",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.jobs,
        "write_batch_alias_map",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.jobs,
        "write_batch_prefill_map",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch,
        "_write_batch_key_map",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        realtime_translate.batch,
        "_write_required_glossary_hits_from_key_map",
        lambda *args, **kwargs: None,
    )
    finalized: dict[str, object] = {}
    monkeypatch.setattr(
        realtime_translate.batch,
        "finalize_translation_job",
        lambda **kwargs: finalized.update(kwargs),
    )

    def fail_create_async_client():
        raise AssertionError(
            "realtime OpenAI request must not start for all-exact TM jobs"
        )

    monkeypatch.setattr(
        realtime_translate.openai_config,
        "create_async_client",
        fail_create_async_client,
    )

    result = realtime_translate.run_realtime_translate_job(
        "b" * 32,
        job_dir,
        config={
            "target_lang": "en",
            "source_lang": "zh-tw",
            "model": "dummy-model",
            "document_mode": "form",
            "translate_mode": "realtime",
        },
    )

    assert result is True
    assert finalized["backend_id"] == "realtime_prefill_only"
    assert finalized["translations"] == {
        "p0000-l0000": "Confirm whether the equipment is operating normally."
    }



def _mapping_test_item(custom_id: str, source: str = "source") -> dict:
    return {
        "custom_id": custom_id,
        "body": {"messages": [{"role": "system", "content": "prompt"}, {"role": "user", "content": source}]},
    }


def test_high_confidence_same_page_edge_merge_uses_first_source_as_canonical():
    items = [
        _mapping_test_item("p0000-c0001", "第一段"),
        _mapping_test_item("p0000-c0002", "第二段"),
        _mapping_test_item("p0000-c0003", "第三段"),
    ]

    resolved = realtime_translate._resolve_high_confidence_chunk(
        "<<<p0000-c0002>>>\nmerged first and second\n<<<p0000-c0003>>>\nthird",
        items,
        {},
    )

    assert resolved is not None
    assert resolved["translations"] == {
        "p0000-c0001": "merged first and second",
        "p0000-c0003": "third",
    }
    assert resolved["resolution"]["canonical_custom_id"] == "p0000-c0001"
    assert resolved["resolution"]["reserved_custom_ids"] == ["p0000-c0002"]


def test_internal_missing_segment_is_ambiguous_and_not_auto_merged():
    items = [
        _mapping_test_item("p0000-c0001"),
        _mapping_test_item("p0000-c0002"),
        _mapping_test_item("p0000-c0003"),
    ]

    assert realtime_translate._resolve_high_confidence_chunk(
        "<<<p0000-c0001>>>\nfirst and maybe second\n<<<p0000-c0003>>>\nthird",
        items,
        {},
    ) is None


def test_ambiguous_chunk_retries_only_affected_segments_as_single_items(tmp_path, monkeypatch):
    class _RawResponse:
        headers = {}

        def parse(self):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="<<<p0000-c0001>>>\nfirst\n<<<p0000-c0003>>>\nthird"
                        )
                    )
                ]
            )

    class _WithRawResponse:
        async def create(self, **kwargs):
            return _RawResponse()

    class _Client:
        chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=_WithRawResponse()))

    async def no_wait(seconds):
        return None

    async def fake_acquire(model_name, estimated_tokens):
        return None

    calls: list[str] = []

    async def fake_translate_item(client, **kwargs):
        custom_id = kwargs["item"]["custom_id"]
        calls.append(custom_id)
        return custom_id, f"local {custom_id}"

    monkeypatch.setattr(realtime_translate.asyncio, "sleep", no_wait)
    monkeypatch.setattr(realtime_translate.rate_limiter.REALTIME_RATE_LIMITER, "acquire_async", fake_acquire)
    monkeypatch.setattr(realtime_translate.rate_limiter.REALTIME_RATE_LIMITER, "update_from_headers", lambda *args: None)
    monkeypatch.setattr(realtime_translate, "_translate_item", fake_translate_item)

    items = [
        _mapping_test_item("p0000-c0001"),
        _mapping_test_item("p0000-c0002"),
        _mapping_test_item("p0000-c0003"),
    ]
    result = __import__("asyncio").run(
        realtime_translate._translate_chunk(
            _Client(),
            job_dir=tmp_path,
            chunk_label="chunk_0001",
            items=items,
            model_name="fake-model",
            request_delay=0,
            max_retries=1,
        )
    )

    assert calls == ["p0000-c0001", "p0000-c0002", "p0000-c0003"]
    assert result == {
        "p0000-c0001": "local p0000-c0001",
        "p0000-c0002": "local p0000-c0002",
        "p0000-c0003": "local p0000-c0003",
    }



def test_realtime_job_finalizes_with_warning_for_unresolved_model_content(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    plan = {
        "batch_items": [_mapping_test_item("p0000-c0001")],
        "prefilled": {},
        "ocr_pages": [],
        "pp_pages": {},
        "document_mode": "form",
        "target_lang": "en",
        "source_lang": "zh-tw",
        "key_map": {},
        "alias_map": {},
        "model_name": "fake-model",
    }
    finalized: dict[str, object] = {}
    monkeypatch.setattr(realtime_translate, "_prepare_realtime_plan", lambda *_args, **_kwargs: plan)
    monkeypatch.setattr(realtime_translate, "_record_chunk_plan", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(realtime_translate.openai_config, "create_async_client", lambda: object())
    monkeypatch.setattr(realtime_translate.jobs, "set_job_state", lambda *args, **kwargs: None)
    monkeypatch.setattr(realtime_translate.jobs, "write_batch_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(realtime_translate.jobs, "write_merge_notices", lambda *args, **kwargs: None)
    monkeypatch.setattr(realtime_translate.batch, "finalize_translation_job", lambda **kwargs: finalized.update(kwargs))

    async def unresolved_content(*args, **kwargs):
        kwargs["quality_warning_callback"]("p0000-c0001: unresolved")
        return {}

    monkeypatch.setattr(realtime_translate, "_translate_chunk_with_fallback", unresolved_content)

    result = realtime_translate.run_realtime_translate_job(
        "d" * 32,
        job_dir,
        config={
            "target_lang": "en",
            "source_lang": "zh-tw",
            "model": "fake-model",
            "document_mode": "form",
            "translate_mode": "realtime",
        },
    )

    assert result is True
    assert finalized["translations"] == {}
    assert finalized["status_meta"]["completion_status"] == "completed_with_warnings"



def test_realtime_segment_validation_rejects_numbered_heading_shift():
    source_by_id = {
        "p0001-c0012": "6.1標準件：標準碼錶",
        "p0001-c0013": "驗，並將結果記錄保存。",
        "p0001-c0014": "6.2 校正環境：溫度 22±2℃。",
        "p0001-c0015": "場之環境條件執行校正。",
        "p0001-c0016": "6.3校正週期：二年。",
        "p0001-c0017": "6.4 校正前準備動作：",
    }
    translated = {
        "p0001-c0012": "6.1 Standard Item: Standard stopwatch",
        "p0001-c0013": "6.2 Calibration Environment: Temperature 22±2℃.",
        "p0001-c0014": "6.3 Calibration Cycle: Two years.",
        "p0001-c0015": "6.4 Preparation Actions Before Calibration.",
        "p0001-c0016": "6.5.2 Timer: ...",
        "p0001-c0017": "6.4 Preparation actions before calibration.",
    }

    mismatches = realtime_translate._find_segment_heading_mismatches(
        source_by_id,
        translated,
    )

    assert mismatches == [
        "p0001-c0013",
        "p0001-c0014",
        "p0001-c0015",
        "p0001-c0016",
    ]



def test_realtime_chunk_retries_segments_after_numbered_heading_shift(tmp_path, monkeypatch):
    class _RawResponse:
        headers = {}

        def parse(self):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                "<<<p0001-c0012>>>\\n6.1 Standard Item\\n"
                                "<<<p0001-c0013>>>\\n6.2 Calibration Environment\\n"
                                "<<<p0001-c0014>>>\\n6.3 Calibration Cycle\\n"
                                "<<<p0001-c0015>>>\\n6.4 Preparation Actions"
                            )
                        )
                    )
                ]
            )

    class _WithRawResponse:
        async def create(self, **kwargs):
            return _RawResponse()

    class _Client:
        chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=_WithRawResponse()))

    async def no_wait(seconds):
        return None

    async def fake_acquire(model_name, estimated_tokens):
        return None

    calls: list[str] = []

    async def fake_translate_item(client, **kwargs):
        custom_id = kwargs["item"]["custom_id"]
        calls.append(custom_id)
        return custom_id, {
            "p0001-c0012": "6.1 Standard Item",
            "p0001-c0013": "The results are retained.",
            "p0001-c0014": "6.2 Calibration Environment",
            "p0001-c0015": "The calibration uses the applicable site conditions.",
        }[custom_id]

    monkeypatch.setattr(realtime_translate.asyncio, "sleep", no_wait)
    monkeypatch.setattr(realtime_translate.rate_limiter.REALTIME_RATE_LIMITER, "acquire_async", fake_acquire)
    monkeypatch.setattr(realtime_translate.rate_limiter.REALTIME_RATE_LIMITER, "update_from_headers", lambda *args: None)
    monkeypatch.setattr(realtime_translate, "_translate_item", fake_translate_item)

    items = [
        _mapping_test_item("p0001-c0012", "6.1標準件：標準碼錶"),
        _mapping_test_item("p0001-c0013", "驗，並將結果記錄保存。"),
        _mapping_test_item("p0001-c0014", "6.2 校正環境：溫度 22±2℃。"),
        _mapping_test_item("p0001-c0015", "場之環境條件執行校正。"),
    ]
    result = __import__("asyncio").run(
        realtime_translate._translate_chunk(
            _Client(),
            job_dir=tmp_path,
            chunk_label="chunk_0001",
            items=items,
            model_name="fake-model",
            request_delay=0,
            max_retries=1,
        )
    )

    assert calls == [
        "p0001-c0012",
        "p0001-c0013",
        "p0001-c0014",
        "p0001-c0015",
    ]
    assert result["p0001-c0013"] == "The results are retained."
    assert result["p0001-c0014"] == "6.2 Calibration Environment"



def test_high_confidence_merge_accepts_missing_continuation_between_headings():
    items = [
        _mapping_test_item("p0000-c0001", "6.1第一段"),
        _mapping_test_item("p0000-c0002", "續文，沒有新的標題"),
        _mapping_test_item("p0000-c0003", "6.2第二段"),
    ]

    resolved = realtime_translate._resolve_high_confidence_chunk(
        "<<<p0000-c0001>>>\n6.1 First section with continuation\n<<<p0000-c0003>>>\n6.2 Second section",
        items,
        {},
    )

    assert resolved is not None
    assert resolved["translations"] == {
        "p0000-c0001": "6.1 First section with continuation",
        "p0000-c0003": "6.2 Second section",
    }
    assert resolved["resolution"]["reserved_custom_ids"] == ["p0000-c0002"]
