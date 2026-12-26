from concurrent.futures import ThreadPoolExecutor

import pytest

from app import safe_save
from app.errors import AppError
from app.safe_save import save_new_file, tagged_name


def test_tagged_name():
    assert tagged_name("C:/docs/report.final.pdf", "redacted") == "report.final_redacted.pdf"


def test_saves_new_file(tmp_path):
    path = save_new_file(tmp_path, "a.txt", b"hello")
    assert path == tmp_path / "a.txt"
    assert path.read_bytes() == b"hello"
    assert list(tmp_path.iterdir()) == [path]


def test_never_overwrites(tmp_path):
    original = tmp_path / "a.txt"
    original.write_bytes(b"original")
    assert save_new_file(tmp_path, "a.txt", b"two").name == "a (2).txt"
    assert save_new_file(tmp_path, "a.txt", b"three").name == "a (3).txt"
    assert original.read_bytes() == b"original"


def test_simultaneous_saves_get_different_names(tmp_path):
    with ThreadPoolExecutor(8) as pool:
        paths = list(pool.map(lambda i: save_new_file(tmp_path, "a.txt", str(i).encode()), range(20)))
    assert len(set(paths)) == 20
    assert {p.read_bytes() for p in paths} == {str(i).encode() for i in range(20)}


def test_failed_save_leaves_nothing_behind(tmp_path, monkeypatch):
    def fail(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(safe_save.os, "replace", fail)
    with pytest.raises(AppError, match="No space left"):
        save_new_file(tmp_path, "a.txt", b"data")
    assert list(tmp_path.iterdir()) == []


def test_missing_folder_gives_clear_error(tmp_path):
    with pytest.raises(AppError, match="could not be saved"):
        save_new_file(tmp_path / "missing", "a.txt", b"data")


@pytest.mark.parametrize("name", ["", "../a.txt", "sub/a.txt"])
def test_name_cannot_point_to_another_folder(tmp_path, name):
    with pytest.raises(ValueError):
        save_new_file(tmp_path, name, b"data")


def test_very_long_name_is_shortened_and_keeps_its_end(tmp_path):
    name = "x" * 236 + ".jpg.enc"
    first, second = (save_new_file(tmp_path, name, b"data") for _ in range(2))
    assert first.read_bytes() == second.read_bytes() == b"data"
    assert first.name.endswith(".jpg.enc") and second.name.endswith(".jpg (2).enc")
