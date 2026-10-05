from __future__ import annotations

import time
from typing import Any

from flask import current_app, jsonify, request, session

SESSION_LOGIN_AT_KEY = "_auth_login_at"
SESSION_LAST_ACTIVITY_KEY = "_auth_last_activity_at"
ACTIVITY_WRITE_INTERVAL_SECONDS = 60
SESSION_EXPIRED_ERROR_CODE = "AUTH_SESSION_EXPIRED"
SESSION_EXPIRED_MESSAGE = "登入已逾時，請重新登入。"


def _now() -> int:
    return int(time.time())


def _timeout_seconds(config: Any | None = None) -> tuple[int, int]:
    config = config or current_app.config
    return (
        int(config.get("AUTH_IDLE_TIMEOUT_MINUTES", 60)) * 60,
        int(config.get("AUTH_MAX_SESSION_HOURS", 12)) * 60 * 60,
    )


def _timestamp(value: object) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _set_baseline(now: int) -> None:
    session[SESSION_LOGIN_AT_KEY] = now
    session[SESSION_LAST_ACTIVITY_KEY] = now
    session.modified = True


def start_session(now: int | None = None) -> None:
    """Record the absolute and idle baselines after a successful login."""
    _set_baseline(now if now is not None else _now())


def ensure_baseline(now: int | None = None) -> tuple[int, int]:
    """Return session timestamps, initializing legacy sessions when needed."""
    current = now if now is not None else _now()
    login_at = _timestamp(session.get(SESSION_LOGIN_AT_KEY))
    last_activity_at = _timestamp(session.get(SESSION_LAST_ACTIVITY_KEY))
    changed = False
    if login_at is None:
        login_at = current
        session[SESSION_LOGIN_AT_KEY] = login_at
        changed = True
    if last_activity_at is None:
        last_activity_at = current
        session[SESSION_LAST_ACTIVITY_KEY] = last_activity_at
        changed = True
    if changed:
        session.modified = True
    return login_at, last_activity_at


def is_expired(now: int | None = None) -> bool:
    current = now if now is not None else _now()
    login_at, last_activity_at = ensure_baseline(current)
    idle_seconds, absolute_seconds = _timeout_seconds()
    return (
        current - last_activity_at >= idle_seconds
        or current - login_at >= absolute_seconds
    )


def touch_activity(*, force: bool = False, now: int | None = None) -> None:
    current = now if now is not None else _now()
    _, last_activity_at = ensure_baseline(current)
    if force or current - last_activity_at >= ACTIVITY_WRITE_INTERVAL_SECONDS:
        session[SESSION_LAST_ACTIVITY_KEY] = current
        session.modified = True


def is_qualifying_activity() -> bool:
    if request.endpoint in {"static", "api.editor_presence", "api.refresh_auth_session"}:
        return False
    if request.method in {"HEAD", "OPTIONS"}:
        return False
    if request.path.startswith("/api/"):
        return request.method not in {"GET", "HEAD", "OPTIONS"}
    return True


def refresh_session(now: int | None = None) -> dict[str, int]:
    current = now if now is not None else _now()
    if is_expired(current):
        raise SessionExpiredError
    touch_activity(force=True, now=current)
    login_at, _ = ensure_baseline(current)
    idle_seconds, absolute_seconds = _timeout_seconds()
    warning_seconds = int(current_app.config.get("AUTH_IDLE_WARNING_MINUTES", 5)) * 60
    return {
        "idle_timeout_seconds": idle_seconds,
        "idle_warning_seconds": warning_seconds,
        "absolute_timeout_seconds": absolute_seconds,
        "login_at": login_at,
        "last_activity_at": current,
    }


def session_status(now: int | None = None) -> dict[str, int]:
    current = now if now is not None else _now()
    login_at, last_activity_at = ensure_baseline(current)
    idle_seconds, absolute_seconds = _timeout_seconds()
    warning_seconds = int(current_app.config.get("AUTH_IDLE_WARNING_MINUTES", 5)) * 60
    return {
        "idle_timeout_seconds": idle_seconds,
        "idle_warning_seconds": warning_seconds,
        "absolute_timeout_seconds": absolute_seconds,
        "login_at": login_at,
        "last_activity_at": last_activity_at,
    }


def expired_response():
    return jsonify(
        {
            "ok": False,
            "error_code": SESSION_EXPIRED_ERROR_CODE,
            "error": SESSION_EXPIRED_MESSAGE,
        }
    ), 401


class SessionExpiredError(RuntimeError):
    pass
