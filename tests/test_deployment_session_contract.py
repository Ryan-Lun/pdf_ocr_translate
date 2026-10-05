from pathlib import Path


SERVICE_TEMPLATES = (
    Path("deploy/systemd/uo_regulations_translate.service.template"),
    Path("deploy/systemd/uo_regulations_translate_worker.service.template"),
)


def test_web_and_worker_share_the_same_environment_file():
    contents = [path.read_text(encoding="utf-8") for path in SERVICE_TEMPLATES]

    assert all("EnvironmentFile={{ENV_FILE}}" in content for content in contents)
    assert contents[0].count("EnvironmentFile={{ENV_FILE}}") == 1
    assert contents[1].count("EnvironmentFile={{ENV_FILE}}") == 1


def test_session_restart_runbook_mentions_fixed_secret_and_worker_boundary():
    text = Path("docs/system-description/13-系統維護與備份還原.md").read_text(encoding="utf-8")

    assert "SECRET_KEY" in text
    assert "EnvironmentFile" in text
    assert "session" in text.lower()
    assert "worker" in text.lower()
