import contextlib

from app.services import job_store


def test_upsert_editor_presence_uses_single_locked_update_or_insert(monkeypatch):
    captured: dict[str, object] = {}

    class FakeSession:
        def execute(self, statement, params):
            captured["statement"] = str(statement)
            captured["params"] = params

    @contextlib.contextmanager
    def fake_session_scope():
        yield FakeSession()

    monkeypatch.setattr(job_store, "session_scope", fake_session_scope)

    job_store.upsert_editor_presence(
        job_id="a" * 32,
        work_id="  USER01  ",
        display_name="Test User",
        remote_addr="127.0.0.1",
        user_agent="pytest",
    )

    statement = str(captured["statement"])
    assert "WITH (UPDLOCK, SERIALIZABLE)" in statement
    assert "IF @@ROWCOUNT = 0" in statement
    assert "INSERT INTO" in statement
    assert captured["params"]["work_id"] == "USER01"
