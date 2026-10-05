from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping

from . import diagnostics, openai_config, state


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
CLASSIFIER_ALLOWED_TYPES = frozenset({VALIDATION_TYPE_LEXICAL_REQUIRED})
MAX_REASON_LENGTH = 240
MAX_VARIANTS = 12
MAX_VARIANT_LENGTH = 500
MAX_ATTEMPTS = 2

_SYSTEM_PROMPT = """You classify approved Department Glossary term pairs.
Return only a JSON object with exactly these fields:
{"suggested_validation_type":"lexical_required","reason":"short reason","suggested_variants":[{"term":"records","kind":"inflection"},{"term":"define","kind":"derivation"}]}

You must never return strict_required.
Use lexical_required for every approved term whose target wording should remain consistent. Do not return reference_only; legacy reference_only data is migrated to lexical_required. When uncertain, use lexical_required.
For every suggestion, return an object with exactly term and kind. kind must be inflection or derivation. Suggest every standard grammatical inflection that preserves the same technical concept. For a countable noun, include its standard plural form. For a verb, include only standard tense or participle forms when they are a normal use of the same term. Because every candidate is individually reviewed by a human before it can affect validation, err toward useful recall: suggest plausible same-root lexical-family forms that may be needed in natural professional English, including noun, verb, adjective, participle, and abstract-noun forms. For example, standard may suggest standards, standardize, standardized, and standardization; Precaution may suggest precautions and precautionary; definition may suggest define, defined, defining, definitions, and definable. Tag non-inflection forms as derivation. Derivations are only suggestions for human review; never treat them as interchangeable by default. Do not suggest capitalization-only differences. Return an empty suggested_variants array only when no safe inflection or same-root derivation exists. Never suggest synonyms, paraphrases, spelling corrections, or a different technical concept. Do not change, correct, reinterpret, or suggest alternatives for source_term or target_term.
"""


def _clean_reason(value: object) -> str:
    return " ".join(str(value or "").split())[:MAX_REASON_LENGTH]


def _clean_variants(value: object, target_term: str) -> list[dict[str, str]]:
    if not isinstance(value, (list, tuple)):
        return []
    target_key = str(target_term or "").strip().casefold()
    variants: list[dict[str, str]] = []
    seen = set()
    for raw in value:
        if isinstance(raw, Mapping):
            term = " ".join(str(raw.get("term") or "").split()).strip()
            kind = str(raw.get("kind") or "").strip().lower()
        else:
            term = " ".join(str(raw or "").split()).strip()
            kind = "inflection"
        key = term.casefold()
        if (
            not term
            or len(term) > MAX_VARIANT_LENGTH
            or key == target_key
            or key in seen
            or kind not in {"inflection", "derivation"}
        ):
            continue
        seen.add(key)
        variants.append({"term": term, "kind": kind})
        if len(variants) >= MAX_VARIANTS:
            break
    return variants


def _fallback_result() -> dict[str, str | None]:
    return {
        "validation_type": VALIDATION_TYPE_LEXICAL_REQUIRED,
        "classification_source": CLASSIFICATION_SOURCE_FALLBACK,
        "classification_status": CLASSIFICATION_STATUS_FAILED,
        "suggested_validation_type": None,
        "classification_reason": "Azure glossary classification unavailable; lexical-required fallback applied.",
        "classifier_model": state.WORD_TRANSLATE_MODEL,
    }


def _response_content(response: object) -> str:
    try:
        return str(response.choices[0].message.content or "").strip()
    except (AttributeError, IndexError, TypeError):
        return ""


def _parse_result(raw_content: str, *, target_term: str) -> dict[str, object] | None:
    try:
        payload = json.loads(raw_content)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, Mapping):
        return None
    suggested_type = str(payload.get("suggested_validation_type") or "").strip().lower()
    if suggested_type == VALIDATION_TYPE_REFERENCE_ONLY:
        suggested_type = VALIDATION_TYPE_LEXICAL_REQUIRED
    reason = _clean_reason(payload.get("reason"))
    variants = _clean_variants(payload.get("suggested_variants"), target_term)
    if suggested_type not in CLASSIFIER_ALLOWED_TYPES or not reason:
        return None
    result = {
        "validation_type": suggested_type,
        "classification_source": CLASSIFICATION_SOURCE_AI,
        "classification_status": CLASSIFICATION_STATUS_SUCCEEDED,
        "suggested_validation_type": suggested_type,
        "classification_reason": reason,
        "classifier_model": state.WORD_TRANSLATE_MODEL,
    }
    if variants:
        result["suggested_variants"] = variants
    return result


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
    if not state.OPENAI_API_KEY or not state.AZURE_BASE_URL or not state.WORD_TRANSLATE_MODEL:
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
                model=state.WORD_TRANSLATE_MODEL,
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(request_payload, ensure_ascii=False)},
                ],
                temperature=0,
            )
            parsed = _parse_result(_response_content(response), target_term=target_term)
            if parsed is not None:
                return parsed
            raise ValueError("Classifier response did not match the approved schema.")
        except Exception as exc:  # The caller receives a deterministic fallback.
            diagnostics.log_exception(logger, logging.WARNING, "glossary_classification_attempt_failed", exc, component="glossary.classifier", stage="classify", attempt=attempt, external_service="openai", model=state.WORD_TRANSLATE_MODEL)
    return _fallback_result()
