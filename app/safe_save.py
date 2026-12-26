"""Saves results as new files. An existing file is never overwritten."""

import os
import tempfile
from pathlib import Path

from app.errors import AppError


def tagged_name(original, tag):
    """report.pdf + "redacted" -> report_redacted.pdf"""
    original = Path(original)
    return f"{original.stem}_{tag}{original.suffix}"


def save_new_file(folder, name, data):
    """Write data to a new file in folder and return its path.

    data is bytes, or a series of bytes for files too large to hold in memory.
    If the name is taken, "name (2)", "name (3)" and so on are tried. The data is
    first written to a temporary file, so a failure never leaves half a file
    under the final name.
    """
    if not name or Path(name).name != name:
        raise ValueError("name must be a plain file name")

    folder = Path(folder)
    temp = None
    try:
        handle, temp_name = tempfile.mkstemp(dir=folder, prefix=".saving-", suffix=".tmp")
        temp = Path(temp_name)
        with os.fdopen(handle, "wb") as f:
            for piece in [data] if isinstance(data, bytes) else data:
                f.write(piece)
            f.flush()
            os.fsync(f.fileno())

        target = _reserve_name(folder, _shorten(folder, name))
        try:
            os.replace(temp, target)  # replaces only the empty file reserved above
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return target
    except OSError as error:
        reason = error.strerror or "unknown error"
        raise AppError(f"The new file could not be saved in {folder}: {reason}.") from error
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _shorten(folder, name):
    """Cut the middle out of a name that is too long for the system.

    The end is kept, because it says what the file is, as in "photo.jpg.enc".
    """
    def too_long(name):
        if os.name == "nt":  # leaves room for " (99)"
            return len(name) > 250 or len(str(folder.absolute())) + 1 + len(name) > 254
        return len(name.encode()) > 250

    start, end = name[:-30], name[-30:]
    while start and too_long(f"{start}...{end}"):
        start = start[:-1]
    return f"{start}...{end}" if start and too_long(name) else name


def _reserve_name(folder, name):
    """Create an empty file under the first free name.

    Mode "x" fails if the file exists, so no other program can take the name
    between checking and saving.
    """
    stem, suffix = Path(name).stem, Path(name).suffix
    number = 1
    while True:
        target = folder / (name if number == 1 else f"{stem} ({number}){suffix}")
        try:
            open(target, "x").close()
            return target
        except FileExistsError:
            number += 1
