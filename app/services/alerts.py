from __future__ import annotations

import logging
import socket
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Mapping

import requests

from . import diagnostics, state

logger = logging.getLogger(__name__)

DEFAULT_TEAMS_ALERT_TIMEOUT_SECONDS = 2.0
DEFAULT_TEAMS_ALERT_DEDUP_SECONDS = 900.0
MAX_ALERT_SUMMARY_LENGTH = 500
SAFE_TEAMS_DETAIL_FIELDS = (
    "component",
    "stage",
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


@dataclass(frozen=True)
class AlertResult:
    sent: bool
    reason: str = ""
    status_code: int | None = None
    response_text: str = ""


class AlertDedupCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sent_at: dict[tuple[str, ...], float] = {}

    def should_send(
        self,
        key: tuple[str, ...],
        *,
        now_ts: float,
        ttl_seconds: float,
    ) -> bool:
        if ttl_seconds <= 0:
            return True
        with self._lock:
            previous_ts = self._sent_at.get(key)
            if previous_ts is not None and now_ts - previous_ts < ttl_seconds:
                return False
            self._sent_at[key] = now_ts
            self._prune(now_ts, ttl_seconds)
            return True

    def _prune(self, now_ts: float, ttl_seconds: float) -> None:
        stale_keys = [
            key
            for key, sent_at in self._sent_at.items()
            if now_ts - sent_at >= ttl_seconds
        ]
        for key in stale_keys:
            self._sent_at.pop(key, None)


_DEFAULT_DEDUP_CACHE = AlertDedupCache()


def send_teams_alert(
    config: Mapping[str, Any],
    *,
    source: str,
    message: str,
    exception_type: str = "",
    job_id: str | None = None,
    alert_summary: str | None = None,
    detail: Mapping[str, Any] | None = None,
    post: Callable[..., Any] | None = None,
    dedup_cache: AlertDedupCache | None = None,
    now: Callable[[], float] | None = None,
    bypass_dedup: bool = False,
) -> AlertResult:
    if not teams_alert_enabled(config):
        return AlertResult(sent=False, reason="disabled")

    now_fn = now or _default_now
    now_ts = float(now_fn())
    ttl_seconds = _float_config(
        config,
        "TEAMS_ALERT_DEDUP_SECONDS",
        DEFAULT_TEAMS_ALERT_DEDUP_SECONDS,
        minimum=0.0,
    )
    cleaned_source = diagnostics.sanitize_message(source) or "unknown"
    cleaned_message = diagnostics.sanitize_message(message) or "System error"
    summary = _build_safe_alert_summary(
        source=cleaned_source,
        exception_type=exception_type,
        job_id=job_id,
        alert_summary=alert_summary,
        detail=detail,
    )
    cache = dedup_cache or _DEFAULT_DEDUP_CACHE
    if not bypass_dedup and not cache.should_send(
        _alert_dedup_key(summary),
        now_ts=now_ts,
        ttl_seconds=ttl_seconds,
    ):
        return AlertResult(sent=False, reason="deduplicated")

    webhook_url = _clean_text(config.get("TEAMS_ALERT_WEBHOOK_URL"))
    payload = build_teams_alert_payload(
        config,
        source=cleaned_source,
        message=cleaned_message,
        exception_type=exception_type,
        job_id=job_id,
        alert_summary=alert_summary,
        detail=detail,
        safe_summary=summary,
        now_ts=now_ts,
    )
    post_fn = post or requests.post
    timeout_seconds = _float_config(
        config,
        "TEAMS_ALERT_TIMEOUT_SECONDS",
        DEFAULT_TEAMS_ALERT_TIMEOUT_SECONDS,
        minimum=0.1,
    )
    try:
        response = post_fn(webhook_url, json=payload, timeout=timeout_seconds)
        status_code = int(getattr(response, "status_code", 0) or 0)
        if 200 <= status_code <= 299:
            return AlertResult(sent=True, status_code=status_code)
        logger.warning("teams_alert_delivery_failed %s", diagnostics.format_logfmt(dict(summary, component="teams.alert", stage="delivery", failure_kind="delivery_failed", status_code=status_code)))
        return AlertResult(
            sent=False,
            reason="delivery_failed",
            status_code=status_code,
        )
    except requests.exceptions.Timeout:
        logger.warning("teams_alert_delivery_failed %s", diagnostics.format_logfmt(dict(summary, component="teams.alert", stage="delivery", failure_kind="timeout")))
        return AlertResult(sent=False, reason="timeout")
    except requests.exceptions.RequestException:
        logger.warning("teams_alert_delivery_failed %s", diagnostics.format_logfmt(dict(summary, component="teams.alert", stage="delivery", failure_kind="connection_failed")))
        return AlertResult(sent=False, reason="request_failed")
    except Exception:
        logger.warning("teams_alert_delivery_failed %s", diagnostics.format_logfmt(dict(summary, component="teams.alert", stage="delivery", failure_kind="unknown")))
        return AlertResult(sent=False, reason="delivery_failed")


def log_startup_warning(config: Mapping[str, Any]) -> None:
    if _bool_config(config, "TEAMS_ALERT_ENABLED", False) and not _clean_text(
        config.get("TEAMS_ALERT_WEBHOOK_URL")
    ):
        logger.warning(
            "Teams Alert is enabled but TEAMS_ALERT_WEBHOOK_URL is empty; "
            "Teams Alert delivery is disabled."
        )


def state_alert_config() -> dict[str, Any]:
    return {
        "TEAMS_ALERT_ENABLED": state.TEAMS_ALERT_ENABLED,
        "TEAMS_ALERT_WEBHOOK_URL": state.TEAMS_ALERT_WEBHOOK_URL,
        "TEAMS_ALERT_TIMEOUT_SECONDS": state.TEAMS_ALERT_TIMEOUT_SECONDS,
        "TEAMS_ALERT_DEDUP_SECONDS": state.TEAMS_ALERT_DEDUP_SECONDS,
        "TEAMS_ALERT_HOST": state.TEAMS_ALERT_HOST,
    }


def teams_alert_enabled(config: Mapping[str, Any]) -> bool:
    return _bool_config(config, "TEAMS_ALERT_ENABLED", False) and bool(
        _clean_text(config.get("TEAMS_ALERT_WEBHOOK_URL"))
    )


def build_teams_alert_payload(
    config: Mapping[str, Any],
    *,
    source: str,
    message: str,
    exception_type: str = "",
    job_id: str | None = None,
    alert_summary: str | None = None,
    detail: Mapping[str, Any] | None = None,
    safe_summary: Mapping[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    timestamp = datetime.fromtimestamp(_default_now() if now_ts is None else now_ts)
    summary = dict(
        safe_summary
        or _build_safe_alert_summary(
            source=source,
            exception_type=exception_type,
            job_id=job_id,
            alert_summary=alert_summary,
            detail=detail,
        )
    )
    cleaned_message = diagnostics.sanitize_message(message) or "System error"
    cleaned_detail = diagnostics.sanitize_message(summary.get("detail"))
    payload: dict[str, Any] = {
        "status": "ERROR",
        "host": _clean_text(config.get("TEAMS_ALERT_HOST")) or socket.gethostname(),
        "time": timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        "message": _compose_alert_message(cleaned_message, cleaned_detail),
        "source": diagnostics.sanitize_message(source) or "unknown",
        "environment": _clean_text(config.get("APP_ENV")) or "unknown",
    }
    for field in SAFE_TEAMS_DETAIL_FIELDS:
        value = summary.get(field)
        if value not in (None, ""):
            payload[field] = value
    return payload


def _build_safe_alert_summary(
    *,
    source: str,
    exception_type: str,
    job_id: str | None,
    alert_summary: str | None,
    detail: Mapping[str, Any] | None,
) -> dict[str, Any]:
    source_detail = dict(detail or {})
    if exception_type and not source_detail.get("error_type"):
        source_detail["error_type"] = exception_type
    summary = diagnostics.build_safe_diagnostic_summary(
        component=source,
        detail=source_detail,
        job_id=job_id,
    )
    cleaned_detail = diagnostics.sanitize_message(alert_summary)
    if cleaned_detail:
        summary["detail"] = cleaned_detail
    return summary


def _alert_dedup_key(summary: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(
        _clean_text(summary.get(field))
        for field in (
            "component",
            "failure_kind",
            "external_service",
            "translation_provider",
            "deployment",
            "model",
            "status_code",
        )
    )


def _compose_alert_message(message: str, detail: str) -> str:
    cleaned_message = _clean_text(message) or "System error"
    cleaned_detail = _clean_text(detail)
    if not cleaned_detail or cleaned_detail in cleaned_message:
        return cleaned_message[:MAX_ALERT_SUMMARY_LENGTH]
    return f"{cleaned_message}: {cleaned_detail}"[:MAX_ALERT_SUMMARY_LENGTH]


def _default_now() -> float:
    return datetime.now().timestamp()


def _bool_config(config: Mapping[str, Any], name: str, default: bool) -> bool:
    value = config.get(name, default)
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    return text in {"1", "true", "yes", "on"}


def _float_config(
    config: Mapping[str, Any],
    name: str,
    default: float,
    *,
    minimum: float,
) -> float:
    value = config.get(name, default)
    try:
        return max(minimum, float(value))
    except (TypeError, ValueError):
        return default


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
