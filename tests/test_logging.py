from datetime import datetime
from datetime import timezone

from novelpromptcli.logging_utils import (
    LogEntry,
    append_log_entry,
    purge_expired_logs,
    read_log_file,
)


def test_append_log_entry_creates_daily_file(tmp_path):
    entry = LogEntry(
        timestamp=datetime(2025, 10, 17, 12, 0, 0),
        session_id="session-1",
        command="run",
        template_id="scene",
        parameters={"protagonist": "李明"},
        model="gpt-test",
        output_preview="preview",
        output_full="full text",
    )
    path = append_log_entry(entry, tmp_path, save_full=True)
    assert path.name == "2025-10-17.log"

    entries = read_log_file(path)
    assert len(entries) == 1
    first = entries[0]
    assert first["command"] == "run"
    assert first["output_full"] == "full text"
    assert first["command_args"] == []


def test_append_log_entry_keeps_full_output_when_disabled(tmp_path):
    entry = LogEntry(
        timestamp=datetime(2025, 10, 18, 9, 0, 0),
        command="run",
        output_full="complete",
    )
    path = append_log_entry(entry, tmp_path, save_full=False)
    entries = read_log_file(path)
    assert entries[0]["output_full"] == "complete"


def test_purge_expired_logs_removes_old_files(tmp_path):
    old_path = tmp_path / "2000-01-01.log"
    old_path.write_text("", encoding="utf-8")

    # use timezone-aware UTC datetime to avoid DeprecationWarning
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    recent_path = tmp_path / f"{today}.log"
    recent_path.write_text("", encoding="utf-8")

    removed = purge_expired_logs(tmp_path, retention_days=30)

    assert not old_path.exists()
    assert recent_path.exists()
    assert any(path.name == "2000-01-01.log" for path in removed)
