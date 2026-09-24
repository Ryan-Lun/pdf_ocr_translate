from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit


SAFE_DIAGNOSTIC_FIELDS = (
    "component",
    "stage",
    "attempt",
    "failure_kind",
    "error_type",
    "status_code",
    "provider_error_code",
    "request_id",
    "external_service",
    "translation_provider",
    "deployment",
    "model",
    "job_id",
    "detail",
    "preview_id",
    "library_id",
    "fallback_count",
)

FAILURE_KINDS = frozenset(
    {
        "timeout",
        "rate_limit",
        "auth_failed",
        "permission_denied",
        "model_not_found",
        "deployment_not_found",
        "endpoint_not_found",
        "connection_failed",
        "provider_unavailable",
        "invalid_response",
        "configuration_error",
        "worker_failure",
        "unknown",
    }
)

_FAILURE_KIND_ALIASES = {
    "auth": "auth_failed",
    "quota": "rate_limit",
    "request_failed": "connection_failed",
    "classifier_retry_exhausted": "provider_unavailable",
}
_TEXT_FIELDS = frozenset(SAFE_DIAGNOSTIC_FIELDS) - {"attempt", "status_code"}
_MAX_DETAIL_LENGTH = 500


def build_safe_diagnostic_summary(
    *,
    component: object,
    detail: Mapping[str, Any] | None = None,
    exc: Exception | None = None,
    job_id: object | None = None,
) -> dict[str, Any]:
    """Return the safe diagnostic contract shared by logs, System Errors, and Alerts."""
    try:
        source = detail if isinstance(detail, Mapping) else {}
        summary: dict[str, Any] = {
            "component": _clean_text(component) or "unknown",
            "failure_kind": _failure_kind(source, exc),
        }
        for field in _TEXT_FIELDS - {"component", "failure_kind", "error_type", "job_id"}:
            value = _safe_text(_source_value(source, field))
            if value:
                summary[field] = value
        for field in ("attempt", "status_code"):
            value = _safe_integer(source.get(field))
            if value is not None:
                summary[field] = value

        error_type = _safe_error_type(source.get("error_type")) or _exception_type(exc)
        if error_type:
            summary["error_type"] = error_type
        cleaned_job_id = _clean_text(job_id or source.get("job_id"))
        if cleaned_job_id:
            summary["job_id"] = cleaned_job_id
        return _ordered_summary(summary)
    except Exception:
        return minimum_safe_diagnostic_summary(component=component, job_id=job_id)


def minimum_safe_diagnostic_summary(
    *,
    component: object,
    job_id: object | None = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "component": _clean_text(component) or "unknown",
        "failure_kind": "unknown",
        "error_type": "diagnostics_failure",
    }
    cleaned_job_id = _clean_text(job_id)
    if cleaned_job_id:
        summary["job_id"] = cleaned_job_id
    return _ordered_summary(summary)


def format_logfmt(summary: Mapping[str, Any]) -> str:
    """Render a Safe Diagnostic Summary as a single safe logfmt-style line."""
    return " ".join(
        f"{field}={json.dumps(summary[field], ensure_ascii=True)}"
        for field in SAFE_DIAGNOSTIC_FIELDS
        if field in summary
    )


def format_logfmt_value(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def split_exception_message(value: object) -> tuple[str, str]:
    """Separate a user-facing retry wrapper from its underlying failure detail."""
    text = sanitize_message(value)
    if not text:
        return "", ""

    match = re.match(
        r"^(.*?)\s*[：:]\s*(.*?)\s*請向系統管理員回報此問題。?\s*$",
        text,
    )
    if not match:
        return "", text
    return match.group(1).strip(), match.group(2).strip()



def safe_api_error(exc: Exception, *, fallback: str) -> str:
    """Expose only sanitized, actionable transport errors to API clients."""
    message = sanitize_message(exc)
    lowered = message.lower()
    if message and (
        lowered.startswith("request timed out")
        or lowered.startswith("http ")
        or "connection failed" in lowered
        or "connection refused" in lowered
    ):
        return message
    return fallback


def log_exception(
    logger: logging.Logger,
    level: int,
    event: str,
    exc: Exception,
    **fields: object,
) -> None:
    """Write a sanitized, consistently structured application log entry."""
    context, message = split_exception_message(exc)
    values: dict[str, object] = {
        key: value
        for key, value in fields.items()
        if value is not None and str(value).strip()
    }
    if context:
        values["error_context"] = context
    if message:
        values["error_message"] = message
    rendered = " ".join(
        f"{key}={format_logfmt_value(value)}"
        for key, value in values.items()
    )
    logger.log(level, "%s%s", _clean_text(event) or "exception", f" {rendered}" if rendered else "")


def sanitize_message(value: object, *, maximum_length: int = _MAX_DETAIL_LENGTH) -> str:
    text = _clean_text(value)
    if not text:
        return ""
    text = _strip_urls_to_paths(text)
    text = _redact_sensitive_pairs(text)
    return text[:maximum_length]


def _ordered_summary(summary: Mapping[str, Any]) -> dict[str, Any]:
    return {field: summary[field] for field in SAFE_DIAGNOSTIC_FIELDS if field in summary}


def _safe_text(value: object) -> str:
    return sanitize_message(value)


def _source_value(source: Mapping[str, Any], field: str) -> object:
    value = source.get(field)
    if field == "translation_provider" and not value:
        return source.get("provider")
    return value


def _safe_integer(value: object) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _failure_kind(detail: Mapping[str, Any], exc: Exception | None) -> str:
    supplied = _clean_text(detail.get("failure_kind")).lower()
    supplied = _FAILURE_KIND_ALIASES.get(supplied, supplied)
    if supplied in FAILURE_KINDS:
        return supplied

    status_code = _safe_integer(detail.get("status_code"))
    if status_code == 401:
        return "auth_failed"
    if status_code == 403:
        return "permission_denied"
    if status_code == 429:
        return "rate_limit"

    combined = f"{type(exc).__name__} {exc}".lower() if exc is not None else ""
    if "timeout" in combined or "timed out" in combined:
        return "timeout"
    if any(token in combined for token in ("connection", "connect", "network")):
        return "connection_failed"
    if "invalid response" in combined or "invalid content" in combined:
        return "invalid_response"
    return "unknown"


def _safe_error_type(value: object) -> str:
    cleaned = _clean_text(value)
    return cleaned if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", cleaned) else ""


def _exception_type(exc: Exception | None) -> str:
    return _clean_text(exc.__class__.__name__) if exc is not None else ""


def _clean_text(value: object) -> str:
    return " ".join(str(value or "").split()).strip()


def _strip_urls_to_paths(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        parsed = urlsplit(match.group(0))
        return parsed.path or "[url]"

    return re.sub(r"https?://[^\s]+", replace, value)


def _redact_sensitive_pairs(value: str) -> str:
    patterns = (
        r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|secret|credential)\s*[:=]\s*[^\s,;]+",
        r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+",
        r"(?i)([?&](?:token|key|code|secret|password|signature|sig)=)[^&\s]+",
    )
    redacted = value
    for pattern in patterns:
        redacted = re.sub(pattern, lambda match: f"{match.group(1)}=[redacted]", redacted)
    return redacted
