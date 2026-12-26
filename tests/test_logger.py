import pytest

from app.logger import Action, Result, log_action, read_log


def test_entry_is_recorded(tmp_path):
    log = tmp_path / "logs" / "activity.log"
    assert log_action(Action.SCAN, Result.SUCCESS, "report.PDF", count=3, log_file=log)
    [entry] = read_log(log)
    assert entry["action"] == "Scan"
    assert entry["result"] == "Success"
    assert entry["file_type"] == ".pdf"
    assert entry["count"] == 3
    assert entry["time"]


def test_entries_are_added_in_order(tmp_path):
    log = tmp_path / "activity.log"
    log_action(Action.ENCRYPT, Result.SUCCESS, "a.txt", log_file=log)
    log_action(Action.DECRYPT, Result.FAILED, "a.txt.enc", log_file=log)
    assert [e["action"] for e in read_log(log)] == ["Encrypt", "Decrypt"]


@pytest.mark.parametrize("name", [
    "12345-1234567-1.pdf",
    "ali.test@example.com",
    "scan.12345-1234567-1",
])
def test_private_file_names_are_not_recorded(tmp_path, name):
    log = tmp_path / "activity.log"
    log_action(Action.SCAN, Result.SUCCESS, tmp_path / name, log_file=log)
    text = log.read_text(encoding="utf-8")
    assert "1234567" not in text
    assert "example" not in text


def test_free_text_is_rejected(tmp_path):
    log = tmp_path / "activity.log"
    with pytest.raises(TypeError):
        log_action("password is FakePass", Result.SUCCESS, "a.txt", log_file=log)
    with pytest.raises(TypeError):
        log_action(Action.SCAN, "FakePass", "a.txt", log_file=log)
    with pytest.raises(TypeError):
        log_action(Action.SCAN, Result.SUCCESS, "a.txt", count="FakePass", log_file=log)
    assert not log.exists()


def test_unwritable_log_does_not_stop_the_task(tmp_path):
    # A folder cannot be opened as a file, so writing fails.
    assert log_action(Action.SCAN, Result.SUCCESS, "a.txt", log_file=tmp_path) is False


def test_missing_and_damaged_logs(tmp_path):
    log = tmp_path / "activity.log"
    assert read_log(log) == []
    log.write_text("not json\n123\n", encoding="utf-8")
    log_action(Action.SCAN, Result.SUCCESS, "a.txt", log_file=log)
    assert len(read_log(log)) == 1
