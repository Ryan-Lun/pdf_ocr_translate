from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import (
    audit_service,
    diagnostics,
    batch,
    external_failures,
    jobs,
    openai_config,
    rate_limiter,
    state,
)

logger = logging.getLogger(__name__)


class RealtimeContentError(RuntimeError):
    """A model-content problem that should not fail the whole translation job."""


class MergeReviewRequired(RuntimeError):
    """Raised when a realtime response needs human merge confirmation."""

    def __init__(self, candidate_count: int) -> None:
        self.candidate_count = max(1, int(candidate_count))
        super().__init__(
            f"PDF 原版面翻譯需要人工合併確認：{self.candidate_count} 筆候選內容"
        )


_GLOBAL_SEMAPHORE = threading.BoundedSemaphore(state.PDF_REALTIME_GLOBAL_CONCURRENCY)
_NUMBERED_ITEM_RE = re.compile(r"(?<!\d)(\d+)\.(?=\s)")
_REALTIME_DELIMITER_RE = re.compile(r"^<<<([^>\r\n]+)>>>\s*$", re.MULTILINE)
_REALTIME_CUSTOM_ID_RE = re.compile(r"^p(\d+)-([lbc])(\d+)$")
_SEGMENT_HEADING_RE = re.compile(r"^\s*(\d+(?:[.．]\d+)+)")


def _unwrap_code_fences(text: str) -> str:
    cleaned = str(text or "").strip()
    match = re.match(r"^```(?:text|markdown)?\s*(.*?)\s*```$", cleaned, re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else cleaned


def _realtime_debug_dir(job_dir: Path) -> Path:
    return job_dir / "realtime_debug" / "chunks"


def _output_realtime_debug_dir(job_dir: Path) -> Path:
    return job_dir / "output" / "realtime_debug" / "chunks"


def _realtime_debug_roots(job_dir: Path) -> tuple[Path, ...]:
    return (_realtime_debug_dir(job_dir), _output_realtime_debug_dir(job_dir))


def _write_debug_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(content or ""), encoding="utf-8")


def _write_debug_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _chunk_debug_path(job_dir: Path, chunk_label: str) -> Path:
    return _realtime_debug_dir(job_dir) / chunk_label


def _chunk_debug_paths(job_dir: Path, chunk_label: str) -> tuple[Path, ...]:
    return tuple(root / chunk_label for root in _realtime_debug_roots(job_dir))


def _record_chunk_request(
    *,
    job_dir: Path,
    chunk_label: str,
    mode: str,
    system_prompt: str,
    payload: str,
    expected_ids: list[str],
) -> None:
    for chunk_dir in _chunk_debug_paths(job_dir, chunk_label):
        _write_debug_json(
            chunk_dir / "request_meta.json",
            {
                "mode": mode,
                "expected_ids": expected_ids,
            },
        )
        _write_debug_text(chunk_dir / "system_prompt.txt", system_prompt)
        _write_debug_text(chunk_dir / "payload.txt", payload)


def _record_chunk_response(
    *,
    job_dir: Path,
    chunk_label: str,
    attempt: int,
    content: str,
) -> None:
    for chunk_dir in _chunk_debug_paths(job_dir, chunk_label):
        _write_debug_text(
            chunk_dir / f"response_attempt_{attempt}.txt",
            content,
        )


def _record_chunk_error(
    *,
    job_dir: Path,
    chunk_label: str,
    attempt: int,
    error: str,
) -> None:
    for chunk_dir in _chunk_debug_paths(job_dir, chunk_label):
        _write_debug_text(
            chunk_dir / f"error_attempt_{attempt}.txt",
            error,
        )


def _record_chunk_parsed(
    *,
    job_dir: Path,
    chunk_label: str,
    translations: dict[str, str],
) -> None:
    for chunk_dir in _chunk_debug_paths(job_dir, chunk_label):
        _write_debug_json(
            chunk_dir / "parsed_translations.json",
            translations,
        )


def _record_chunk_plan(job_dir: Path, chunks: list[list[dict[str, Any]]]) -> None:
    payload: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks, start=1):
        ids: list[str] = []
        chars = 0
        for item in chunk:
            custom_id, _, user_text = _extract_batch_item_payload(item)
            ids.append(custom_id)
            chars += len(user_text)
        payload.append(
            {
                "chunk_label": f"chunk_{idx:04d}",
                "size": len(chunk),
                "chars": chars,
                "ids": ids,
            }
        )
    _write_debug_json(job_dir / "realtime_debug" / "chunk_plan.json", payload)
    _write_debug_json(job_dir / "output" / "realtime_debug" / "chunk_plan.json", payload)


def _normalize_numbered_item_breaks(text: str) -> str:
    if not text:
        return ""

    normalized_lines: list[str] = []
    for raw_line in str(text).splitlines():
        matches = list(_NUMBERED_ITEM_RE.finditer(raw_line))
        if not matches:
            normalized_lines.append(raw_line)
            continue

        prefix = raw_line[: matches[0].start()].rstrip()
        split_from_first = bool(prefix) and prefix.endswith((":", "："))
        split_matches = matches if split_from_first else matches[1:]
        if not split_matches:
            normalized_lines.append(raw_line)
            continue

        segments: list[str] = []
        last = 0
        for match in split_matches:
            segment = raw_line[last:match.start()].rstrip()
            if segment:
                segments.append(segment)
            last = match.start()
        tail = raw_line[last:].strip()
        if tail:
            segments.append(tail)
        normalized_lines.extend(segments or [raw_line])

    return "\n".join(normalized_lines)


def _normalize_realtime_translation(
    text: str,
    required_terms: batch.glossary.RequiredTermContext = None,
) -> str:
    normalized = batch.normalize_text(str(text or ""))
    normalized = batch.glossary.restore_protected_glossary_terms(normalized, required_terms)
    return _normalize_numbered_item_breaks(normalized)


def _realtime_attempt_error(kind: str, max_retries: int, detail: Exception) -> RuntimeError:
    label = "單段" if kind == "item" else "批次區塊"
    error_detail = openai_config.format_request_error(detail)
    return RuntimeError(f"PDF 原版面翻譯{label}請求連續失敗 {max_retries} 次，已中斷任務：{error_detail} 請向系統管理員回報此問題。")


def _extract_batch_item_payload(item: dict[str, Any]) -> tuple[str, str, str]:
    custom_id = str(item.get("custom_id") or "").strip()
    body = item.get("body") or {}
    messages = body.get("messages") or []
    if len(messages) < 2:
        raise RuntimeError(f"Invalid realtime batch item payload for {custom_id or 'unknown item'}.")
    system_prompt = str(messages[0].get("content") or "")
    user_text = str(messages[1].get("content") or "")
    if not custom_id or not system_prompt or not user_text:
        raise RuntimeError(f"Incomplete realtime batch item payload for {custom_id or 'unknown item'}.")
    return custom_id, system_prompt, user_text


def _parse_realtime_custom_id(custom_id: str) -> tuple[int, str, int] | None:
    match = _REALTIME_CUSTOM_ID_RE.match(str(custom_id or "").strip())
    if not match:
        return None
    return int(match.group(1)), str(match.group(2)), int(match.group(3))


def _editor_box_id_from_custom_id(custom_id: str) -> int | None:
    parsed = _parse_realtime_custom_id(custom_id)
    if not parsed:
        return None
    _, kind, index = parsed
    if kind == "l":
        return index
    if kind == "c":
        return 100000 + index
    if kind == "b":
        return 200000 + index
    return None



def _segment_heading(text: str) -> str | None:
    match = _SEGMENT_HEADING_RE.match(str(text or ""))
    if not match:
        return None
    return match.group(1).replace("．", ".")


def _find_segment_heading_mismatches(
    source_by_id: dict[str, str],
    translated_by_id: dict[str, str],
) -> list[str]:
    """Find delimiter-preserving outputs whose numbered heading moved segments."""
    mismatches: list[str] = []
    for custom_id, translated in translated_by_id.items():
        source_heading = _segment_heading(source_by_id.get(custom_id, ""))
        translated_heading = _segment_heading(translated)
        if source_heading != translated_heading and (source_heading or translated_heading):
            mismatches.append(custom_id)
    return mismatches


def _extract_chunk_segments(
    output: str,
    required_terms_by_id: dict[str, batch.glossary.RequiredTermContext] | None = None,
) -> tuple[str, list[tuple[str, str]]]:
    cleaned = _unwrap_code_fences(output)
    matches = list(_REALTIME_DELIMITER_RE.finditer(cleaned))
    segments: list[tuple[str, str]] = []
    required_terms_by_id = required_terms_by_id or {}
    for idx, match in enumerate(matches):
        custom_id = str(match.group(1) or "").strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
        text = _normalize_realtime_translation(
            cleaned[start:end].strip(),
            required_terms_by_id.get(custom_id),
        )
        segments.append((custom_id, text))
    return cleaned, segments


def _extract_merge_notice_candidates(output: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    _, segments = _extract_chunk_segments(output)
    if not segments or not items:
        return []

    expected_ids = [_extract_batch_item_payload(item)[0] for item in items]
    found_ids = [custom_id for custom_id, _ in segments]
    if len(found_ids) >= len(expected_ids):
        return []

    item_meta: dict[str, dict[str, Any]] = {}
    for item in items:
        custom_id, _, user_text = _extract_batch_item_payload(item)
        parsed = _parse_realtime_custom_id(custom_id)
        if not parsed:
            continue
        page_idx, kind, _ = parsed
        item_meta[custom_id] = {
            "page_index_0based": page_idx,
            "kind": kind,
            "source_text": batch.glossary.restore_protected_glossary_terms(
                batch.normalize_text(user_text),
                batch.glossary.required_term_targets_from_text(user_text),
            ),
            "editor_box_id": _editor_box_id_from_custom_id(custom_id),
        }

    segment_map = {custom_id: text for custom_id, text in segments if custom_id}
    candidates: list[dict[str, Any]] = []
    missing_ids = [custom_id for custom_id in expected_ids if custom_id not in found_ids]
    returned_indexes = {expected_ids.index(custom_id) for custom_id in found_ids if custom_id in expected_ids}
    for missing_id in missing_ids:
        current_index = expected_ids.index(missing_id)
        anchor_indexes = sorted(
            returned_indexes,
            key=lambda index: (abs(index - current_index), index),
        )
        if not anchor_indexes:
            continue
        anchor_id = expected_ids[anchor_indexes[0]]
        anchor_text = segment_map.get(anchor_id)
        anchor_meta = item_meta.get(anchor_id)
        missing_meta = item_meta.get(missing_id)
        if not anchor_text or not anchor_meta or not missing_meta:
            continue
        source_parts = [
            (str(item_meta.get(custom_id, {}).get("source_text") or "").strip())
            for custom_id in (
                [anchor_id, missing_id]
                if anchor_indexes[0] < current_index
                else [missing_id, anchor_id]
            )
        ]
        candidates.append(
            {
                "notice_id": f"{anchor_id}__{missing_id}",
                "status": "pending",
                "primary_custom_id": anchor_id,
                "secondary_custom_id": missing_id,
                "primary_page_index_0based": anchor_meta["page_index_0based"],
                "secondary_page_index_0based": missing_meta["page_index_0based"],
                "primary_box_id": anchor_meta["editor_box_id"],
                "secondary_box_id": missing_meta["editor_box_id"],
                "primary_kind": anchor_meta["kind"],
                "secondary_kind": missing_meta["kind"],
                "source_text": "\n".join(text for text in source_parts if text),
                "primary_source_text": str(anchor_meta.get("source_text") or "").strip(),
                "secondary_source_text": str(missing_meta.get("source_text") or "").strip(),
                "suggested_translation": anchor_text,
                "risk_reason": "missing_expected_segment_ids",
            }
        )
    return candidates







def _record_translation_resolution(job_dir: Path, resolution: dict[str, Any]) -> None:
    """Persist the canonical/reserved decision used by the final PDF writeback."""
    paths = (
        job_dir / "translation_resolutions.json",
        job_dir / "output" / "translation_resolutions.json",
    )
    for path in paths:
        try:
            existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        except (OSError, json.JSONDecodeError):
            existing = []
        if not isinstance(existing, list):
            existing = []
        if resolution not in existing:
            existing.append(resolution)
        _write_debug_json(path, existing)


def _item_source_meta(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    meta: dict[str, dict[str, Any]] = {}
    for item in items:
        custom_id, _, user_text = _extract_batch_item_payload(item)
        parsed = _parse_realtime_custom_id(custom_id)
        if not parsed:
            continue
        page_index, kind, _ = parsed
        meta[custom_id] = {
            "page_index_0based": page_index,
            "kind": kind,
            "source_text": batch.normalize_text(user_text),
            "editor_box_id": _editor_box_id_from_custom_id(custom_id),
        }
    return meta


def _resolve_high_confidence_chunk(
    output: str,
    items: list[dict[str, Any]],
    required_terms_by_id: dict[str, batch.glossary.RequiredTermContext],
) -> dict[str, Any] | None:
    """Resolve an edge merge only when the source group is unambiguous.

    A missing run at the beginning or end has one possible neighbouring anchor.
    An internal missing run has two possible anchors, so it is deliberately sent
    to local single-segment retry instead of guessing a writeback position.
    """
    _, segments = _extract_chunk_segments(output, required_terms_by_id)
    expected_ids = [_extract_batch_item_payload(item)[0] for item in items]
    if not expected_ids or len(set(expected_ids)) != len(expected_ids):
        return None
    found_ids = [custom_id for custom_id, _ in segments]
    if not found_ids or len(found_ids) != len(set(found_ids)):
        return None
    expected_positions = {custom_id: index for index, custom_id in enumerate(expected_ids)}
    if any(custom_id not in expected_positions for custom_id in found_ids):
        return None
    if [expected_positions[custom_id] for custom_id in found_ids] != sorted(
        expected_positions[custom_id] for custom_id in found_ids
    ):
        return None
    missing_indexes = [index for index, custom_id in enumerate(expected_ids) if custom_id not in found_ids]
    if not missing_indexes:
        return None
    start = missing_indexes[0]
    end = missing_indexes[-1]
    if missing_indexes != list(range(start, end + 1)):
        return None

    source_meta = _item_source_meta(items)
    source_by_id = {
        custom_id: str(meta.get("source_text") or "")
        for custom_id, meta in source_meta.items()
    }
    if start == 0:
        group_start = 0
        group_end = end + 1
    elif end == len(expected_ids) - 1:
        group_start = start - 1
        group_end = end
    else:
        # An internal omission is safe only when every omitted item is a
        # continuation between two explicitly numbered source headings.
        left_id = expected_ids[start - 1]
        right_id = expected_ids[end + 1]
        missing_source_ids = expected_ids[start : end + 1]
        if (
            _segment_heading(source_by_id.get(left_id, "")) is None
            or _segment_heading(source_by_id.get(right_id, "")) is None
            or any(_segment_heading(source_by_id.get(custom_id, "")) for custom_id in missing_source_ids)
        ):
            return None
        group_start = start - 1
        group_end = end

    group_ids = expected_ids[group_start : group_end + 1]
    pages = {source_meta.get(custom_id, {}).get("page_index_0based") for custom_id in group_ids}
    if len(pages) != 1 or None in pages:
        return None

    segment_map = dict(segments)
    anchor_id = group_ids[-1] if start == 0 else group_ids[0]
    translated = str(segment_map.get(anchor_id) or "").strip()
    if not translated:
        return None
    translated_by_id = dict(segments)
    if _find_segment_heading_mismatches(source_by_id, translated_by_id):
        return None
    for custom_id, text in segments:
        if batch.glossary.find_missing_required_glossary_terms(
            text,
            required_terms_by_id.get(custom_id),
        ):
            return None

    translations = {
        custom_id: text
        for custom_id, text in segments
        if custom_id != anchor_id and custom_id not in group_ids
    }
    translations[group_ids[0]] = translated
    reserved_ids = group_ids[1:]
    resolution = {
        "resolution_type": "high_confidence_auto_merge",
        "confidence": "high",
        "canonical_custom_id": group_ids[0],
        "reserved_custom_ids": reserved_ids,
        "source_custom_ids": group_ids,
        "anchor_custom_id": anchor_id,
        "page_index_0based": next(iter(pages)),
        "writeback_policy": "canonical_only_reserved_unfilled",
    }
    return {
        "translations": translations,
        "reserved_ids": reserved_ids,
        "resolution": resolution,
    }


def _extract_valid_partial_translations(
    output: str,
    expected_ids: list[str],
    required_terms_by_id: dict[str, batch.glossary.RequiredTermContext],
    source_by_id: dict[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    _, segments = _extract_chunk_segments(output, required_terms_by_id)
    expected = set(expected_ids)
    translations: dict[str, str] = {}
    returned_ids: list[str] = []
    for custom_id, text in segments:
        if custom_id not in expected or custom_id in translations or not text:
            continue
        if batch.glossary.find_missing_required_glossary_terms(
            text,
            required_terms_by_id.get(custom_id),
        ):
            continue
        translations[custom_id] = text
        returned_ids.append(custom_id)
    if source_by_id:
        for custom_id in _find_segment_heading_mismatches(source_by_id, translations):
            translations.pop(custom_id, None)
    missing_ids = [custom_id for custom_id in expected_ids if custom_id not in translations]
    affected: list[str] = []
    for custom_id in missing_ids:
        index = expected_ids.index(custom_id)
        for candidate_index in (index - 1, index, index + 1):
            if 0 <= candidate_index < len(expected_ids):
                candidate = expected_ids[candidate_index]
                if candidate not in affected:
                    affected.append(candidate)
    return translations, affected or list(expected_ids)


def _record_merge_notice_candidates(
    *,
    job_dir: Path,
    chunk_label: str,
    items: list[dict[str, Any]],
    output: str,
    error: str,
    status: str = "pending",
) -> None:
    for notice in _extract_merge_notice_candidates(output, items):
        jobs.upsert_merge_notice(
            job_dir,
            {
                **notice,
                "status": status,
                "chunk_label": chunk_label,
                "error": str(error or ""),
            },
        )



def _build_chunk_prompt(*, system_prompt: str) -> str:
    return "\n\n".join(
        [
            system_prompt,
            "\n".join(
                [
                    "You will receive multiple translation items.",
                    "Each item starts with a delimiter line exactly in the form <<<ID>>>.",
                    "Translate the text under each delimiter.",
                    "Return the translations using the exact same delimiters, ids, and order.",
                    "Do not omit, rename, or add delimiters.",
                    "Output only the translated items.",
                ]
            ),
        ]
    ).strip()


def _merge_chunk_system_prompt(items: list[dict[str, Any]]) -> str:
    if not items:
        return ""
    _, base_prompt, _ = _extract_batch_item_payload(items[0])
    for item in items:
        _, item_prompt, _ = _extract_batch_item_payload(item)
        if batch.TRANSLATION_MEMORY_REFERENCE_INSTRUCTION in item_prompt:
            return batch._append_translation_memory_instruction(base_prompt)
    return base_prompt


def _chunk_batch_items(
    items: list[dict[str, Any]],
    *,
    max_segments: int,
    max_chars: int,
) -> list[list[dict[str, Any]]]:
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for item in items:
        _, _, user_text = _extract_batch_item_payload(item)
        item_chars = len(user_text)
        if current and (len(current) >= max_segments or current_chars + item_chars > max_chars):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(item)
        current_chars += item_chars
    if current:
        chunks.append(current)
    return chunks


def _serialize_translation_chunk(items: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in items:
        custom_id, _, user_text = _extract_batch_item_payload(item)
        parts.append(f"<<<{custom_id}>>>\n{user_text}")
    return "\n\n".join(parts)


def _parse_translation_chunk_output(
    output: str,
    expected_ids: list[str],
    required_terms_by_id: dict[str, batch.glossary.RequiredTermContext] | None = None,
) -> dict[str, str]:
    required_terms_by_id = required_terms_by_id or {}
    _, segments = _extract_chunk_segments(output, required_terms_by_id)
    if len(segments) != len(expected_ids):
        raise RuntimeError(
            f"Expected {len(expected_ids)} delimiters but received {len(segments)}."
        )

    found_ids: list[str] = []
    translations: dict[str, str] = {}
    for custom_id, text in segments:
        found_ids.append(custom_id)
        if not text:
            raise RuntimeError(f"Empty translation for {custom_id}.")
        missing_terms = batch.glossary.find_missing_required_glossary_terms(
            text,
            required_terms_by_id.get(custom_id),
        )
        if missing_terms:
            raise RuntimeError(
                f"Translation for {custom_id} is missing required glossary terms: {missing_terms}"
            )
        translations[custom_id] = text

    if found_ids != expected_ids:
        raise RuntimeError(f"Delimiter order mismatch. expected={expected_ids} actual={found_ids}")
    return translations


def _prepare_realtime_plan(
    job_dir,
    config: dict[str, Any],
) -> dict[str, Any]:
    document_mode = batch.resolve_document_mode(
        config.get("document_mode") or (jobs.load_job_meta(job_dir) or {}).get("document_mode")
    )
    source_lang = str(config.get("source_lang") or "auto")
    target_lang = str(config.get("target_lang") or "en")
    model_name = str(config.get("model") or state.PDF_REALTIME_TRANSLATE_MODEL)
    system_prompt = batch.resolve_batch_prompt(target_lang, config.get("system_prompt"))
    selected_library_id = batch.glossary.selected_department_glossary_library_id_from_mappings(
        config,
        jobs.load_job_meta(job_dir),
        jobs.job_store.deserialize_payload(jobs.job_store.get_job(Path(job_dir).name)),
    )
    glossary_entries, glossary_context = batch.glossary.load_execution_department_glossary(
        selected_library_id,
        source_lang=source_lang,
        target_lang=target_lang,
    )
    ocr_pages = batch.ocr.load_ocr_pages(job_dir)
    pp_pages = batch.ocr.load_pp_pages(job_dir)
    batch.glossary.add_department_glossary_context_to_config(config, glossary_context)
    jobs.write_batch_config(job_dir, config)
    batch.glossary.write_department_glossary_context_artifact(job_dir, glossary_context)
    tm_artifact_collector = batch.translation_memory.create_artifact_collector()
    batch_items, alias_map, key_map, prefilled = batch.build_batch_items(
        ocr_pages,
        model_name=model_name,
        system_prompt=system_prompt,
        glossary_entries=glossary_entries,
        pp_pages=pp_pages,
        target_lang=target_lang,
        source_lang=source_lang,
        document_mode=document_mode,
        tm_artifact_collector=tm_artifact_collector,
    )
    batch.translation_memory.write_tm_artifacts(job_dir, tm_artifact_collector)
    jobs.write_batch_alias_map(job_dir, alias_map)
    jobs.write_batch_prefill_map(job_dir, prefilled)
    batch._write_batch_key_map(job_dir, key_map)
    batch._write_required_glossary_hits_from_key_map(job_dir, key_map)
    return {
        "document_mode": document_mode,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "model_name": model_name,
        "system_prompt": system_prompt,
        "ocr_pages": ocr_pages,
        "pp_pages": pp_pages,
        "glossary_entries": glossary_entries,
        "batch_items": batch_items,
        "alias_map": alias_map,
        "key_map": key_map,
        "prefilled": prefilled,
    }


async def _translate_item(
    client,
    *,
    job_dir: Path,
    chunk_label: str,
    item: dict[str, Any],
    model_name: str,
    request_delay: float,
    max_retries: int = 3,
    warning_callback: Callable[[str], None] | None = None,
    key_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, str]:
    retry_count = max(1, int(max_retries))
    custom_id, system_prompt, user_text = _extract_batch_item_payload(item)
    required_terms = batch._glossary_application_from_key_meta(
        (key_map or {}).get(custom_id),
        text=user_text,
    )
    if not (
        required_terms.required_terms
        or required_terms.lexical_terms
        or required_terms.reference_terms
    ):
        required_terms = batch.glossary.required_term_targets_from_text(user_text)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_text},
    ]
    _record_chunk_request(
        job_dir=job_dir,
        chunk_label=chunk_label,
        mode="single",
        system_prompt=system_prompt,
        payload=user_text,
        expected_ids=[custom_id],
    )
    estimated_tokens = rate_limiter.estimate_messages_tokens(messages) + state.REALTIME_COMPLETION_TOKEN_BUDGET
    content_failure = False
    for attempt in range(retry_count):
        content_failure = False
        try:
            await rate_limiter.REALTIME_RATE_LIMITER.acquire_async(model_name, estimated_tokens)
            await asyncio.to_thread(_GLOBAL_SEMAPHORE.acquire)
            try:
                response = await openai_config.create_chat_completion(
                    client.chat.completions.with_raw_response.create,
                    model=model_name,
                    messages=messages,
                    temperature=0,
                    max_tokens=4000,
                )
            finally:
                _GLOBAL_SEMAPHORE.release()
            rate_limiter.REALTIME_RATE_LIMITER.update_from_headers(model_name, response.headers)
            await asyncio.sleep(request_delay)
            parsed = response.parse()
            raw_content = str(parsed.choices[0].message.content or "").strip()
            _record_chunk_response(
                job_dir=job_dir,
                chunk_label=chunk_label,
                attempt=attempt + 1,
                content=raw_content,
            )
            content = _normalize_realtime_translation(raw_content, required_terms)
            missing_terms = batch.glossary.find_missing_required_glossary_terms(
                content,
                required_terms,
            )
            if missing_terms:
                content_failure = True
                raise RuntimeError(
                    f"Translation for {custom_id} is missing required glossary terms: {missing_terms}"
                )
            if content:
                _record_chunk_parsed(
                    job_dir=job_dir,
                    chunk_label=chunk_label,
                    translations={custom_id: content},
                )
                return custom_id, content
            content_failure = True
            raise RuntimeError("Empty realtime translation response.")
        except Exception as exc:
            error_detail = openai_config.format_request_error(exc)
            _record_chunk_error(
                job_dir=job_dir,
                chunk_label=chunk_label,
                attempt=attempt + 1,
                error=error_detail,
            )
            if warning_callback is not None:
                warning_callback(f"第 {attempt + 1} 次 PDF 原版面翻譯單段請求失敗：{error_detail}")
            if attempt == retry_count - 1:
                if content_failure:
                    raise RealtimeContentError(
                        f"{custom_id}: {error_detail}"
                    ) from exc
                raise _realtime_attempt_error("item", retry_count, exc) from exc
            await asyncio.sleep((2**attempt) + random.uniform(0, 0.5))


async def _translate_chunk(
    client,
    *,
    job_dir: Path,
    chunk_label: str,
    items: list[dict[str, Any]],
    model_name: str,
    request_delay: float,
    max_retries: int = 3,
    warning_callback: Callable[[str], None] | None = None,
    key_map: dict[str, dict[str, Any]] | None = None,
    resolution_callback: Callable[[dict[str, Any]], None] | None = None,
    quality_warning_callback: Callable[[str], None] | None = None,
) -> dict[str, str]:
    retry_count = max(1, int(max_retries))
    if not items:
        return {}
    expected_ids = [_extract_batch_item_payload(item)[0] for item in items]
    system_prompt = _merge_chunk_system_prompt(items)
    prompt = _build_chunk_prompt(system_prompt=system_prompt)
    payload = _serialize_translation_chunk(items)
    required_terms_by_id: dict[str, batch.glossary.RequiredTermContext] = {}
    for custom_id, item in zip(expected_ids, items):
        _, _, user_text = _extract_batch_item_payload(item)
        application = batch._glossary_application_from_key_meta(
            (key_map or {}).get(custom_id),
            text=user_text,
        )
        if application.required_terms or application.lexical_terms or application.reference_terms:
            required_terms_by_id[custom_id] = application
        else:
            required_terms_by_id[custom_id] = batch.glossary.required_term_targets_from_text(user_text)
    _record_chunk_request(
        job_dir=job_dir,
        chunk_label=chunk_label,
        mode="chunk",
        system_prompt=prompt,
        payload=payload,
        expected_ids=expected_ids,
    )
    estimated_tokens = rate_limiter.estimate_text_tokens(prompt) + rate_limiter.estimate_text_tokens(payload) + state.REALTIME_COMPLETION_TOKEN_BUDGET

    last_content = ""
    for attempt in range(retry_count):
        try:
            await rate_limiter.REALTIME_RATE_LIMITER.acquire_async(model_name, estimated_tokens)
            await asyncio.to_thread(_GLOBAL_SEMAPHORE.acquire)
            try:
                response = await openai_config.create_chat_completion(
                    client.chat.completions.with_raw_response.create,
                    model=model_name,
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": payload},
                    ],
                    temperature=0,
                    max_tokens=4000,
                )
            finally:
                _GLOBAL_SEMAPHORE.release()
            rate_limiter.REALTIME_RATE_LIMITER.update_from_headers(model_name, response.headers)
            await asyncio.sleep(request_delay)
            parsed = response.parse()
            content = str(parsed.choices[0].message.content or "").strip()
            last_content = content
            _record_chunk_response(
                job_dir=job_dir,
                chunk_label=chunk_label,
                attempt=attempt + 1,
                content=content,
            )
            translations = _parse_translation_chunk_output(content, expected_ids, required_terms_by_id)
            source_by_id = {
                _extract_batch_item_payload(item)[0]: _extract_batch_item_payload(item)[2]
                for item in items
            }
            heading_mismatches = _find_segment_heading_mismatches(source_by_id, translations)
            if heading_mismatches:
                raise RuntimeError(
                    "Segment heading mismatch: " + ", ".join(heading_mismatches)
                )
            if translations:
                _record_chunk_parsed(
                    job_dir=job_dir,
                    chunk_label=chunk_label,
                    translations=translations,
                )
                return translations
            raise RuntimeError("Empty realtime chunk translation response.")
        except Exception as exc:
            error_detail = openai_config.format_request_error(exc)
            _record_chunk_error(
                job_dir=job_dir,
                chunk_label=chunk_label,
                attempt=attempt + 1,
                error=error_detail,
            )
            if warning_callback is not None:
                warning_callback(f"第 {attempt + 1} 次 PDF 原版面翻譯批次區塊請求失敗：{error_detail}")
            if attempt == retry_count - 1:
                if last_content:
                    resolved = _resolve_high_confidence_chunk(
                        last_content, items, required_terms_by_id
                    )
                    if resolved is not None:
                        _record_chunk_parsed(
                            job_dir=job_dir,
                            chunk_label=chunk_label,
                            translations=resolved["translations"],
                        )
                        _record_translation_resolution(job_dir, {
                            **resolved["resolution"],
                            "chunk_label": chunk_label,
                        })
                        if resolution_callback is not None:
                            resolution_callback(resolved["resolution"])
                        return resolved["translations"]

                    item_by_id = {
                        _extract_batch_item_payload(item)[0]: item for item in items
                    }
                    source_by_id = {
                        custom_id: _extract_batch_item_payload(item)[2]
                        for custom_id, item in item_by_id.items()
                    }
                    partial, affected_ids = _extract_valid_partial_translations(
                        last_content,
                        expected_ids,
                        required_terms_by_id,
                        source_by_id,
                    )
                    for custom_id in affected_ids:
                        try:
                            retried_id, retried_text = await _translate_item(
                                client,
                                job_dir=job_dir,
                                chunk_label=f"{chunk_label}__local_{custom_id}",
                                item=item_by_id[custom_id],
                                model_name=model_name,
                                request_delay=request_delay,
                                warning_callback=warning_callback,
                                key_map=key_map,
                            )
                        except RealtimeContentError as content_exc:
                            warning = f"{custom_id}: {content_exc}"
                            if quality_warning_callback is not None:
                                quality_warning_callback(warning)
                            if warning_callback is not None:
                                warning_callback(f"PDF 原版面翻譯內容品質警告：{warning}")
                            continue
                        partial[retried_id] = retried_text
                    if partial:
                        _record_chunk_parsed(
                            job_dir=job_dir,
                            chunk_label=chunk_label,
                            translations=partial,
                        )
                        return partial
                    warning = (
                        f"{chunk_label}: chunk response could not be mapped to valid segments; "
                        "unresolved segments were left unchanged"
                    )
                    if quality_warning_callback is not None:
                        quality_warning_callback(warning)
                    if warning_callback is not None:
                        warning_callback(f"PDF 原版面翻譯內容品質警告：{warning}")
                    return {}
                raise _realtime_attempt_error("chunk", retry_count, exc) from exc
            await asyncio.sleep((2**attempt) + random.uniform(0, 0.5))


async def _translate_chunk_with_fallback(
    client,
    *,
    job_dir: Path,
    chunk_label: str,
    items: list[dict[str, Any]],
    model_name: str,
    request_delay: float,
    warning_callback: Callable[[str], None] | None = None,
    key_map: dict[str, dict[str, Any]] | None = None,
    resolution_callback: Callable[[dict[str, Any]], None] | None = None,
    quality_warning_callback: Callable[[str], None] | None = None,
) -> dict[str, str]:
    if not items:
        return {}
    if len(items) == 1:
        try:
            custom_id, text = await _translate_item(
                client,
                job_dir=job_dir,
                chunk_label=f"{chunk_label}__single",
                item=items[0],
                model_name=model_name,
                request_delay=request_delay,
                warning_callback=warning_callback,
                key_map=key_map,
            )
            return {custom_id: text} if custom_id and text else {}
        except RealtimeContentError as content_exc:
            warning = f"{items[0].get('custom_id')}: {content_exc}"
            if quality_warning_callback is not None:
                quality_warning_callback(warning)
            if warning_callback is not None:
                warning_callback(f"PDF 原版面翻譯內容品質警告：{warning}")
            return {}
    return await _translate_chunk(
        client,
        job_dir=job_dir,
        chunk_label=chunk_label,
        items=items,
        model_name=model_name,
        request_delay=request_delay,
        warning_callback=warning_callback,
        key_map=key_map,
        resolution_callback=resolution_callback,
        quality_warning_callback=quality_warning_callback,
    )




def _load_recoverable_partial_chunk_translations(
    job_dir: Path,
    plan: dict[str, Any],
) -> dict[str, str]:
    """Recover valid segments from the final partial response of failed chunks.

    A delimiter mismatch prevents normal chunk parsing from producing an artifact,
    even though most segment translations in that response may be valid. This is
    used only after human merge review, before canonical translations are built.
    """
    expected_items = {
        _extract_batch_item_payload(item)[0]: item
        for item in plan["batch_items"]
    }
    required_terms_by_id: dict[str, batch.glossary.RequiredTermContext] = {}
    for custom_id, item in expected_items.items():
        _, _, user_text = _extract_batch_item_payload(item)
        application = batch._glossary_application_from_key_meta(
            plan["key_map"].get(custom_id),
            text=user_text,
        )
        if application.required_terms or application.lexical_terms or application.reference_terms:
            required_terms_by_id[custom_id] = application
        else:
            required_terms_by_id[custom_id] = batch.glossary.required_term_targets_from_text(user_text)

    # Use only the latest response per chunk. Mirrored output artifacts are
    # intentionally supported for recovery from older or interrupted jobs.
    latest_responses: dict[str, tuple[int, int, Path]] = {}
    for root_priority, root in enumerate(_realtime_debug_roots(job_dir)):
        if not root.exists():
            continue
        for path in root.rglob("response_attempt_*.txt"):
            match = re.fullmatch(r"response_attempt_(\d+)\.txt", path.name)
            if not match:
                continue
            chunk_label = path.parent.name
            candidate = (int(match.group(1)), -root_priority, path)
            previous = latest_responses.get(chunk_label)
            if previous is None or candidate[:2] > previous[:2]:
                latest_responses[chunk_label] = candidate

    recovered: dict[str, str] = {}
    for _, _, path in latest_responses.values():
        try:
            response = path.read_text(encoding="utf-8")
        except OSError:
            continue
        _, segments = _extract_chunk_segments(response, required_terms_by_id)
        for custom_id, translated in segments:
            if custom_id not in expected_items or not translated:
                continue
            if batch.glossary.find_missing_required_glossary_terms(
                translated,
                required_terms_by_id.get(custom_id),
            ):
                continue
            recovered[custom_id] = translated
    return recovered


def _set_merge_review_waiting(job_id: str, job_dir: Path, status_meta: dict[str, Any], candidate_count: int) -> None:
    pending_count = jobs.pending_merge_notice_count(job_dir)
    count = pending_count or candidate_count
    review_message = f"需要人工合併確認：{count} 筆候選內容"
    jobs.write_batch_status(
        job_dir,
        "awaiting_merge_review",
        **status_meta,
        merge_review_required=True,
        merge_review_pending_count=count,
        error="",
    )
    jobs.set_job_state(
        job_dir,
        status="awaiting_merge_review",
        stage="translate",
        extra_meta={
            "merge_review_required": True,
            "merge_review_pending_count": count,
            "last_warning": review_message,
        },
    )


async def _retranslate_review_items(
    *,
    job_dir: Path,
    plan: dict[str, Any],
    notices: list[dict[str, Any]],
) -> dict[str, str]:
    item_by_id = {
        _extract_batch_item_payload(item)[0]: item
        for item in plan["batch_items"]
    }
    affected_ids: list[str] = []
    for notice in notices:
        for key in ("primary_custom_id", "secondary_custom_id"):
            custom_id = str(notice.get(key) or "").strip()
            if custom_id and custom_id not in affected_ids:
                affected_ids.append(custom_id)
    missing_ids = [custom_id for custom_id in affected_ids if custom_id not in item_by_id]
    if missing_ids:
        raise RuntimeError(f"找不到待重新翻譯的 segment：{', '.join(missing_ids)}")

    client = openai_config.create_async_client()
    semaphore = asyncio.Semaphore(state.PDF_REALTIME_JOB_CONCURRENCY)
    request_delay = 60.0 / max(1, state.PDF_REALTIME_RPM_LIMIT)
    results: dict[str, str] = {}

    async def translate_pair(index: int, custom_ids: list[str]) -> dict[str, str]:
        async with semaphore:
            translated = await _translate_chunk_with_fallback(
                client,
                job_dir=job_dir,
                chunk_label=f"merge_review_{index:04d}",
                items=[item_by_id[custom_id] for custom_id in custom_ids],
                model_name=plan["model_name"],
                request_delay=request_delay,
                key_map=plan["key_map"],
            )
            return translated

    review_pairs = []
    seen_pairs: set[tuple[str, ...]] = set()
    for notice in notices:
        pair = tuple(
            custom_id
            for custom_id in (
                str(notice.get("primary_custom_id") or "").strip(),
                str(notice.get("secondary_custom_id") or "").strip(),
            )
            if custom_id
        )
        if not pair or pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        review_pairs.append(pair)

    translated_pairs = await asyncio.gather(
        *(translate_pair(index, list(pair)) for index, pair in enumerate(review_pairs, start=1))
    )
    for translated in translated_pairs:
        results.update(translated)
    return results


def resume_after_merge_review(job_id: str, job_dir: Path) -> str:
    """Apply resolved merge decisions and finalize the reviewed PDF output."""
    notices = jobs.load_merge_notices(job_dir)
    pending = [
        notice
        for notice in notices
        if str(notice.get("status") or "pending").strip().lower() not in {"accepted", "rejected"}
    ]
    if pending:
        return "awaiting_merge_review"

    # A rejected candidate can create a newer retry candidate for the same pair.
    # Only the newest decision is authoritative during resume.
    latest_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for notice in notices:
        pair = (
            str(notice.get("primary_custom_id") or "").strip(),
            str(notice.get("secondary_custom_id") or "").strip(),
        )
        if pair != ("", ""):
            latest_by_pair[pair] = notice
    notices = list(latest_by_pair.values()) or notices

    config = jobs.load_batch_config(job_dir) or {}
    target_lang = str(config.get("target_lang") or "en")
    model_name = str(config.get("model") or state.PDF_REALTIME_TRANSLATE_MODEL)
    existing_status = jobs.load_batch_status(job_dir) or {}
    status_meta = batch._build_batch_status_meta(job_id, target_lang, model_name, existing_status)
    status_meta["translate_mode"] = "realtime"
    jobs.set_job_state(job_dir, status="running", stage="translate", extra_meta={"last_warning": ""})

    try:
        plan = _prepare_realtime_plan(job_dir, config)
        translations = batch.load_realtime_debug_translations(job_dir)
        translations.update(_load_recoverable_partial_chunk_translations(job_dir, plan))
        accepted_secondary_ids: set[str] = set()
        rejected_notices: list[dict[str, Any]] = []
        for notice in notices:
            status = str(notice.get("status") or "pending").strip().lower()
            primary_id = str(notice.get("primary_custom_id") or "").strip()
            secondary_id = str(notice.get("secondary_custom_id") or "").strip()
            if status == "accepted":
                manual_translation = str(
                    notice.get("manual_translation") or notice.get("suggested_translation") or ""
                ).strip()
                if not primary_id or not manual_translation:
                    raise RuntimeError(f"合併候選缺少有效人工譯文：{notice.get('notice_id')}")
                translations[primary_id] = manual_translation
                if secondary_id:
                    accepted_secondary_ids.add(secondary_id)
                    translations.pop(secondary_id, None)
            elif status == "rejected":
                rejected_notices.append(notice)

        if rejected_notices:
            translations.update(
                asyncio.run(
                    _retranslate_review_items(
                        job_dir=job_dir,
                        plan=plan,
                        notices=rejected_notices,
                    )
                )
            )

        translations = batch.apply_alias_map_to_translations(translations, plan["alias_map"])
        expected_ids = {
            _extract_batch_item_payload(item)[0]
            for item in plan["batch_items"]
        }
        unresolved_ids = sorted(
            custom_id
            for custom_id in expected_ids
            if custom_id not in translations and custom_id not in accepted_secondary_ids
        )
        if unresolved_ids:
            raise RuntimeError(
                "人工合併審核後仍缺少有效譯文：" + ", ".join(unresolved_ids[:20])
            )

        batch.finalize_translation_job(
            job_id=job_id,
            job_dir=job_dir,
            ocr_pages=plan["ocr_pages"],
            pp_pages=plan["pp_pages"],
            document_mode=plan["document_mode"],
            target_lang=plan["target_lang"],
            source_lang=plan["source_lang"],
            key_map=plan["key_map"],
            translations=translations,
            status_meta=status_meta,
            backend_id="realtime_merge_reviewed",
            prefilled_ids=set(plan["prefilled"]),
        )
        return "completed"
    except MergeReviewRequired as exc:
        _set_merge_review_waiting(job_id, job_dir, status_meta, exc.candidate_count)
        return "awaiting_merge_review"
    except Exception as exc:
        error_message = external_failures.user_job_failure_message(job_id, exc=exc)
        diagnostics.log_exception(
            logger,
            logging.ERROR,
            "realtime_merge_review_resume_failed",
            exc,
            component="realtime.merge_review",
            stage="resume",
            job_id=job_id,
        )
        jobs.write_batch_status(job_dir, "failed", **status_meta, error=error_message)
        jobs.fail_job(
            job_dir,
            stage="translate",
            error_message=error_message,
            completed_at=time.time(),
        )
        raise


def run_realtime_translate_job(
    job_id: str,
    job_dir,
    config: dict[str, Any] | None = None,
) -> bool:
    config = config or jobs.load_batch_config(job_dir) or {}
    config = {
        **config,
        "translate_mode": jobs.normalize_translate_mode(
            config.get("translate_mode") or (jobs.load_job_meta(job_dir) or {}).get("translate_mode")
        ),
    }
    target_lang = str(config.get("target_lang") or "en")
    model_name = str(config.get("model") or state.PDF_REALTIME_TRANSLATE_MODEL)
    existing_status = jobs.load_batch_status(job_dir) or {}
    status_meta = batch._build_batch_status_meta(job_id, target_lang, model_name, existing_status)
    status_meta["translate_mode"] = "realtime"

    jobs.set_job_state(
        job_dir,
        status="running",
        stage="translate",
        extra_meta={"translate_started_at": time.time(), "last_warning": ""},
    )
    jobs.write_merge_notices(job_dir, [])
    jobs.write_batch_status(job_dir, "running", **status_meta, completed_chunks=0, total_chunks=0)

    try:
        plan = _prepare_realtime_plan(job_dir, config)
        batch_items = plan["batch_items"]
        prefilled = plan["prefilled"]
        if not batch_items and not prefilled:
            raise RuntimeError("No OCR text lines found to translate.")
        if not batch_items and prefilled:
            translations = batch.build_translations_from_jsonl_text("", prefilled=prefilled)
            batch.finalize_translation_job(
                job_id=job_id,
                job_dir=job_dir,
                ocr_pages=plan["ocr_pages"],
                pp_pages=plan["pp_pages"],
                document_mode=plan["document_mode"],
                target_lang=plan["target_lang"],
                source_lang=plan["source_lang"],
                key_map=plan["key_map"],
                translations=translations,
                status_meta=status_meta,
                backend_id="realtime_prefill_only",
                prefilled_ids=set(prefilled),
            )
            return True

        chunks = _chunk_batch_items(
            batch_items,
            max_segments=state.PDF_REALTIME_MAX_SEGMENTS_PER_REQUEST,
            max_chars=state.PDF_REALTIME_MAX_CHARS_PER_REQUEST,
        )
        _record_chunk_plan(job_dir, chunks)
        jobs.write_batch_status(
            job_dir,
            "running",
            **status_meta,
            completed_chunks=0,
            total_chunks=len(chunks),
        )

        async def _runner() -> dict[str, str]:
            client = openai_config.create_async_client()
            semaphore = asyncio.Semaphore(state.PDF_REALTIME_JOB_CONCURRENCY)
            request_delay = 60.0 / max(1, state.PDF_REALTIME_RPM_LIMIT)
            translations = batch.build_translations_from_jsonl_text("", prefilled=plan["prefilled"])
            quality_warnings: list[str] = []

            def record_warning(message: str) -> None:
                jobs.record_job_warning(
                    job_dir,
                    stage="translate",
                    message=message,
                )

            async def _task(index: int, realtime_items: list[dict[str, Any]]) -> tuple[int, dict[str, str]]:
                async with semaphore:
                    chunk_translations = await _translate_chunk_with_fallback(
                        client,
                        job_dir=job_dir,
                        chunk_label=f"chunk_{index:04d}",
                        items=realtime_items,
                        model_name=plan["model_name"],
                        request_delay=request_delay,
                        warning_callback=record_warning,
                        key_map=plan["key_map"],
                        quality_warning_callback=quality_warnings.append,
                    )
                    return index, chunk_translations

            tasks = [_task(index, chunk) for index, chunk in enumerate(chunks, start=1)]
            completed = 0
            for coro in asyncio.as_completed(tasks):
                _, chunk_translations = await coro
                translations.update(chunk_translations)
                completed += 1
                progress = round((completed / max(1, len(chunks))) * 100.0, 2)
                jobs.write_batch_status(
                    job_dir,
                    "running",
                    **status_meta,
                    completed_chunks=completed,
                    total_chunks=len(chunks),
                    progress=progress,
                )
                jobs.set_job_state(job_dir, status="running", stage="translate", progress=progress)
            return batch.apply_alias_map_to_translations(translations, plan["alias_map"]), quality_warnings

        translations, quality_warnings = asyncio.run(_runner())
        if quality_warnings:
            status_meta = {
                **status_meta,
                "completion_status": "completed_with_warnings",
                "translation_warning_count": len(quality_warnings),
            }
        batch.finalize_translation_job(
            job_id=job_id,
            job_dir=job_dir,
            ocr_pages=plan["ocr_pages"],
            pp_pages=plan["pp_pages"],
            document_mode=plan["document_mode"],
            target_lang=plan["target_lang"],
            source_lang=plan["source_lang"],
            key_map=plan["key_map"],
            translations=translations,
            status_meta=status_meta,
            backend_id="realtime",
            prefilled_ids=set(plan["prefilled"]),
        )
        return True
    except MergeReviewRequired as exc:
        _set_merge_review_waiting(job_id, job_dir, status_meta, exc.candidate_count)
        return True
    except Exception as exc:
        diagnostics.log_exception(logger, logging.ERROR, "realtime_translate_failed", exc, component="realtime.translate", stage="translate", job_id=job_id)
        jobs.write_batch_status(job_dir, "failed", **status_meta, error=external_failures.user_job_failure_message(job_id, exc=exc))
        now_ts = time.time()
        jobs.fail_job(
            job_dir,
            stage="translate",
            error_message=external_failures.user_job_failure_message(job_id, exc=exc),
            completed_at=now_ts,
            extra_meta={"translate_completed_at": now_ts},
        )
        audit_service.record_system_error(
            "realtime.translate",
            "Realtime translate failed",
            exc=exc,
            job_id=job_id,
            detail=external_failures.openai_system_error_detail(
                stage="translate",
                deployment=model_name,
                exc=exc,
            ),
        )
        return False
