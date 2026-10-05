from pathlib import Path


SESSION_CLIENT = Path("static/session_client.js")


def test_session_client_handles_warning_expiry_and_safe_relogin():
    text = SESSION_CLIENT.read_text(encoding="utf-8")

    assert '"/api/auth/session/refresh"' in text
    assert 'AUTH_SESSION_EXPIRED' in text
    assert 'window.location.assign(`/auth/login?next=${encodeURIComponent(localNextUrl())}`)' in text
    assert "sessionStorage.setItem(snapshotKey" in text
    assert "data-auth-session-refresh" in text
    assert "setWriteLock(true)" in text


def test_protected_workspaces_load_session_client_before_api_scripts():
    templates = [
        Path("app/blueprints/editor/templates/editor/editor.html"),
        Path("app/blueprints/main/templates/main/template_editor.html"),
        Path("app/blueprints/main/templates/main/overlay_workspace.html"),
        Path("app/blueprints/main/templates/main/doc_workspace.html"),
        Path("app/blueprints/main/templates/main/word_workspace.html"),
        Path("app/blueprints/main/templates/main/overlay_templates.html"),
    ]

    for template in templates:
        text = template.read_text(encoding="utf-8")
        session_pos = text.index("session_client.js")
        assert session_pos < text.index("static_asset_url('", session_pos + 1)


def test_editors_register_and_restore_expired_snapshots():
    for filename in ("static/app.js", "static/template_editor.js"):
        text = Path(filename).read_text(encoding="utf-8")
        assert "registerAuthSessionEditorState();" in text
        assert "consumeEditorSnapshot()" in text
        assert "restoreExpiredEditorSnapshot(expiredSnapshot)" in text
        assert "clearEditorSnapshot()" in text
