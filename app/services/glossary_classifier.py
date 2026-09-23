from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping

from . import openai_config, state


logger = logging.getLogger(__name__)

CLASSIFICATION_SOURCE_AI = "ai"
CLASSIFICATION_SOURCE_FALLBACK = "fallback"
CLASSIFICATION_SOURCE_MANUAL = "manual"
CLASSIFICATION_SOURCE_LEGACY = "legacy"

CLASSIFICATION_STATUS_SUCCEEDED = "succeeded"
CLASSIFICATION_STATUS_FAILED = "failed"
CLASSIFICATION_STATUS_MANUAL = "manual"
CLASSIFICATION_STATUS_NOT_CLASSIFIED = "not_classified"

VALIDATION_TYPE_LEXICAL_REQUIRED = "lexical_required"
VALIDATION_TYPE_REFERENCE_ONLY = "reference_only"
CLASSIFIER_ALLOWED_TYPES = frozenset(
    {VALIDATION_TYPE_LEXICAL_REQUIRED, VALIDATION_TYPE_REFERENCE_ONLY}
)
MAX_REASON_LENGTH = 240
MAX_ATTEMPTS = 2

_SYSTEM_PROMPT = """You classify approved Department Glossary term pairs.
Return only a JSON object with exactly these fields:
{"suggested_validation_type":"lexical_required|reference_only","reason":"short reason"}

You must never return strict_required.
Use lexical_required for professional, process, quality, technical, noun, or verb terms whose approved lexical choice should remain consistent. Use reference_only only for general writing preferences or non-essential common wording. When uncertain, use lexical_required.
Do not change, correct, reinterpret, or suggest alternatives for source_term or target_term.
"""


def _clean_reason(value: object) -> str:
    return " ".join(str(value or "").split())[:MAX_REASON_LENGTH]


def _fallback_result() -> dict[str, str | None]:
    return {
        "validation_type": VALIDATION_TYPE_LEXICAL_REQUIRED,
        "classification_source": CLASSIFICATION_SOURCE_FALLBACK,
        "classification_status": CLASSIFICATION_STATUS_FAILED,
        "suggested_validation_type": None,
        "classification_reason": "Azure glossary classification unavailable; lexical-required fallback applied.",
        "classifier_model": state.DOC_TRANSLATE_MODEL,
    }


def _response_content(response: object) -> str:
    try:
        return str(response.choices[0].message.content or "").strip()
    except (AttributeError, IndexError, TypeError):
        return ""


def _parse_result(raw_content: str) -> dict[str, str | None] | None:
    try:
        payload = json.loads(raw_content)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, Mapping):
        return None
    suggested_type = str(payload.get("suggested_validation_type") or "").strip().lower()
    reason = _clean_reason(payload.get("reason"))
    if suggested_type not in CLASSIFIER_ALLOWED_TYPES or not reason:
        return None
    return {
        "validation_type": suggested_type,
        "classification_source": CLASSIFICATION_SOURCE_AI,
        "classification_status": CLASSIFICATION_STATUS_SUCCEEDED,
        "suggested_validation_type": suggested_type,
        "classification_reason": reason,
        "classifier_model": state.DOC_TRANSLATE_MODEL,
    }


def classify_single_entry(
    *,
    source_term: str,
    target_term: str,
    source_lang: str,
    target_lang: str,
    library_name: str,
    department_code: str,
    client_factory: Callable[[], object] | None = None,
) -> dict[str, str | None]:
    """Return an allowlisted Azure classification or the safe lexical fallback."""
    if not state.OPENAI_API_KEY or not state.AZURE_BASE_URL or not state.DOC_TRANSLATE_MODEL:
        return _fallback_result()

    request_payload = {
        "source_term": str(source_term),
        "target_term": str(target_term),
        "source_lang": str(source_lang),
        "target_lang": str(target_lang),
        "library_name": str(library_name),
        "department_code": str(department_code),
    }
    client = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            if client is None:
                client = client_factory() if client_factory is not None else openai_config.create_sync_client()
            response = client.chat.completions.create(
                model=state.DOC_TRANSLATE_MODEL,
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(request_payload, ensure_ascii=False)},
                ],
                temperature=0,
            )
            parsed = _parse_result(_response_content(response))
            if parsed is not None:
                return parsed
            raise ValueError("Classifier response did not match the approved schema.")
        except Exception as exc:  # The caller receives a deterministic fallback.
            logger.warning(
                "Glossary classification attempt failed attempt=%s error_type=%s",
                attempt,
                exc.__class__.__name__,
            )
    return _fallback_result()
