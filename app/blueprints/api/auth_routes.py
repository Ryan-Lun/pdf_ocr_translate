from __future__ import annotations

from flask import jsonify
from flask_login import current_user

from ...services import session_policy
from .shared import api_bp


@api_bp.post("/auth/session/refresh", endpoint="refresh_auth_session")
def refresh_auth_session():
    if not current_user.is_authenticated:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    try:
        status = session_policy.refresh_session()
    except session_policy.SessionExpiredError:
        return session_policy.expired_response()
    return jsonify({"ok": True, "session": status})
