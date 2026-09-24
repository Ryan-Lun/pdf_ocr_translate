from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def classify_failure_kind(exc: Exception | None, *, status_code: object | None = None) -> str:
    status = _status_code(status_code) or _status_code_from_exception(exc)
    if status == 401:
        return "auth_failed"
    if status == 403:
        return "permission_denied"
    if status == 404:
        return "endpoint_not_found"
    if status == 429:
        return "rate_limit"

    exc_name = type(exc).__name__.lower() if exc is not None else ""
    message = str(exc or "").lower()
    combined = f"{exc_name} {message}"
    if "timeout" in combined or "timed out" in combined:
        return "timeout"
    if "ratelimit" in combined or ("rate" in combined and "limit" in combined):
        return "rate_limit"
    if any(token in combined for token in ("auth", "unauthorized", "401")):
        return "auth_failed"
    if any(token in combined for token in ("forbidden", "403", "permission")):
        return "permission_denied"
    if "not found" in combined or "404" in combined:
        return "endpoint_not_found"
    if "quota" in combined:
        return "rate_limit"
    if any(token in combined for token in ("request", "connection", "connect", "network")):
        return "connection_failed"
    if any(token in combined for token in ("invalid response", "invalid content", "malformed")):
        return "invalid_response"
    return "unknown"


def external_service_failure_detail(
    *,
    stage: str,
    external_service: str,
    exc: Exception | None = None,
    failure_kind: str | None = None,
    translation_provider: str | None = None,
    deployment: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Return allowlisted metadata for a final external-service failure."""
    status_code = _status_code_from_exception(exc)
    detail: dict[str, Any] = {
        "stage": stage,
        "external_service": external_service,
        "failure_kind": failure_kind or classify_failure_kind(exc, status_code=status_code),
    }
    if translation_provider:
        detail["translation_provider"] = translation_provider
    if deployment:
        detail["deployment"] = deployment
    if model:
        detail["model"] = model
    if status_code is not None:
        detail["status_code"] = status_code

    provider_error_code = _safe_error_code(exc)
    if provider_error_code:
        detail["provider_error_code"] = provider_error_code
    request_id = _request_id(exc)
    if request_id:
        detail["request_id"] = request_id
    return detail


def openai_system_error_detail(
    *,
    stage: str,
    deployment: str,
    failure_kind: str | None = None,
    exc: Exception | None = None,
    job_type: str = "pdf_translate",
) -> dict[str, Any]:
    del job_type
    return external_service_failure_detail(
        stage=stage,
        external_service="openai",
        translation_provider="cloud",
        deployment=deployment,
        exc=exc,
        failure_kind=failure_kind,
    )


def user_job_failure_message(job_id: object | None, *, exc: Exception | None = None) -> str:
    safe_message = " ".join(str(exc or "").split()).strip()
    if safe_message.startswith("選擇的部門詞彙庫") or safe_message.startswith("請選擇部門詞彙庫"):
        return safe_message
    cleaned_job_id = " ".join(str(job_id or "").split()).strip()
    if cleaned_job_id:
        return f"Job failed. Please retry or contact an administrator (Job ID: {cleaned_job_id})."
    return "Job failed. Please retry or contact an administrator."


def _status_code_from_exception(exc: Exception | None) -> int | None:
    if exc is None:
        return None
    direct = _status_code(getattr(exc, "status_code", None))
    if direct is not None:
        return direct
    response = getattr(exc, "response", None)
    return _status_code(getattr(response, "status_code", None))


def _status_code(value: object | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _safe_error_code(exc: Exception | None) -> str:
    if exc is None:
        return ""
    for value in (getattr(exc, "code", None), getattr(exc, "error_code", None)):
        cleaned = " ".join(str(value or "").split()).strip()
        if cleaned and len(cleaned) <= 128:
            return cleaned
    return ""


def _request_id(exc: Exception | None) -> str:
    response = getattr(exc, "response", None) if exc is not None else None
    headers = getattr(response, "headers", None)
    if not isinstance(headers, Mapping):
        return ""
    for key in ("x-request-id", "request-id", "apim-request-id"):
        value = headers.get(key)
        cleaned = " ".join(str(value or "").split()).strip()
        if cleaned and len(cleaned) <= 128:
            return cleaned
    return ""
