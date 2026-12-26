"""Activity log that cannot contain sensitive values or passwords.

There is deliberately no free-text field. Callers choose from fixed actions and
results, and may add a count. File names are not recorded either, because a name
such as "35202-1234567-1.pdf" can itself be private; only the file type is kept.
"""

import json
from datetime import datetime
from enum import Enum
from pathlib import Path

LOG_FILE = Path.home() / ".privacy_protection" / "activity.log"

KNOWN_TYPES = {".txt", ".docx", ".pdf", ".jpg", ".jpeg", ".png", ".enc"}


class Action(Enum):
    SCAN = "Scan"
    REDACT = "Redact"
    VIEW_METADATA = "View metadata"
    CLEAN_METADATA = "Clean metadata"
    ENCRYPT = "Encrypt"
    DECRYPT = "Decrypt"
    EXPORT_REPORT = "Export report"


class Result(Enum):
    SUCCESS = "Success"
    FAILED = "Failed"


def log_action(action, result, file_path, count=None, log_file=None):
    """Add one entry. Returns False if the log could not be written.

    A logging problem must not stop the user's real task, so it is not raised.
    """
    if not isinstance(action, Action) or not isinstance(result, Result):
        raise TypeError("action and result must be Action and Result values")
    if count is not None and type(count) is not int:
        raise TypeError("count must be a whole number")

    suffix = Path(file_path).suffix.lower()
    entry = {
        "time": datetime.now().isoformat(sep=" ", timespec="seconds"),
        "action": action.value,
        "result": result.value,
        "file_type": suffix if suffix in KNOWN_TYPES else "other",
    }
    if count is not None:
        entry["count"] = count

    log_file = Path(log_file or LOG_FILE)
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        return False
    return True


def read_log(log_file=None):
    """Return all entries, oldest first. Damaged lines are skipped."""
    try:
        text = Path(log_file or LOG_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    entries = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries
