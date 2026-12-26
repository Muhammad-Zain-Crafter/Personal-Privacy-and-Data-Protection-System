import hashlib
import hmac
import tracemalloc

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import encryption
from app.encryption import CHUNK_SIZE, HEADER_SIZE, decrypt_file, encrypt_file
from app.errors import AppError
from samples import make_samples as s

PASSWORD = "correct horse 42"


@pytest.fixture(scope="module")
def encrypted(tmp_path_factory):
    """An encrypted file as bytes, made once because Scrypt is slow on purpose."""
    path = tmp_path_factory.mktemp("encrypted") / "a.txt"
    path.write_bytes(b"private text " * 50)
    return encrypt_file(path, PASSWORD, PASSWORD).read_bytes()


def assert_refused(tmp_path, data, password, message):
    path = tmp_path / "a.txt.enc"
    path.write_bytes(data)
    with pytest.raises(AppError, match=message):
        decrypt_file(path, password)
    assert list(tmp_path.iterdir()) == [path]  # nothing was saved


@pytest.mark.parametrize("size", [0, 1, CHUNK_SIZE, 2 * CHUNK_SIZE + 5])
def test_decrypted_file_matches_the_original(tmp_path, size):
    original = tmp_path / "data.bin"
    content = hashlib.shake_256(b"x").digest(size)
    original.write_bytes(content)
    locked = encrypt_file(original, PASSWORD, PASSWORD)
    assert locked.name == "data.bin.enc"
    opened = decrypt_file(locked, PASSWORD)
    assert opened.name == "data_decrypted.bin"
    assert opened.read_bytes() == original.read_bytes() == content


@pytest.mark.parametrize("name", ["personal.txt", "personal.docx", "personal.pdf", "photo.jpg", "picture.png"])
def test_sample_files(folder, tmp_path, name):
    locked = encrypt_file(folder / name, PASSWORD, PASSWORD, tmp_path)
    content = locked.read_bytes()
    for secret in (s.EMAIL, s.CNIC, s.AUTHOR, PASSWORD):
        assert secret.encode() not in content
    assert decrypt_file(locked, PASSWORD).read_bytes() == (folder / name).read_bytes()


def test_format_is_real_aes_256_gcm_and_scrypt(encrypted):
    """Decrypt with other code, following only the documented layout."""
    salt, nonce, check = encrypted[8:24], encrypted[24:36], encrypted[36:68]
    keys = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2 ** 17, r=8, p=1, maxmem=2 ** 28, dklen=64)
    assert check == hmac.digest(keys[32:], encrypted[:36], "sha256")
    assert AESGCM(keys[:32]).decrypt(nonce, encrypted[68:], encrypted[:68]) == b"private text " * 50


def test_same_file_and_password_give_a_different_result_each_time(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(b"same content" * 10)
    first = encrypt_file(path, PASSWORD, PASSWORD).read_bytes()
    second = encrypt_file(path, PASSWORD, PASSWORD).read_bytes()
    assert first[8:24] != second[8:24]        # salt
    assert first[24:36] != second[24:36]      # nonce
    assert first[HEADER_SIZE:] != second[HEADER_SIZE:]


@pytest.mark.parametrize("password", ["", "wrong", "Correct horse 42", PASSWORD + " "])
def test_wrong_password(tmp_path, encrypted, password):
    assert_refused(tmp_path, encrypted, password, "Wrong password")


@pytest.mark.parametrize("position", [HEADER_SIZE, HEADER_SIZE + 300, -17, -16, -1])
def test_changed_content_is_reported_as_tampering(tmp_path, encrypted, position):
    changed = bytearray(encrypted)
    changed[position] ^= 1
    assert_refused(tmp_path, bytes(changed), PASSWORD, "changed or damaged")


@pytest.mark.parametrize("change", [lambda d: d[:-1], lambda d: d + b"x", lambda d: d[:100], lambda d: d[:84]])
def test_shortened_or_extended_file_is_reported_as_tampering(tmp_path, encrypted, change):
    assert_refused(tmp_path, change(encrypted), PASSWORD, "changed or damaged")


@pytest.mark.parametrize("position", [8, 30, 40])
def test_changed_header_is_refused(tmp_path, encrypted, position):
    changed = bytearray(encrypted)
    changed[position] ^= 1
    assert_refused(tmp_path, bytes(changed), PASSWORD, "the file is damaged")


@pytest.mark.parametrize("data", [b"", b"ordinary text", b"PPDPENC\x01", b"PPDPENC\x02" + bytes(200)])
def test_other_files_are_refused(tmp_path, data):
    assert_refused(tmp_path, data, PASSWORD, "not encrypted with this application")


def test_password_rules(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(b"x")
    with pytest.raises(AppError, match="at least 8"):
        encrypt_file(path, "short", "short")
    with pytest.raises(AppError, match="not the same"):
        encrypt_file(path, PASSWORD, PASSWORD + "x")
    assert list(tmp_path.iterdir()) == [path]


def test_same_letters_typed_on_different_keyboards(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(b"x")
    locked = encrypt_file(path, "caf\u00e9 \u0639\u0644\u06cc 1", "caf\u00e9 \u0639\u0644\u06cc 1")
    assert decrypt_file(locked, "cafe\u0301 \u0639\u0644\u06cc 1").read_bytes() == b"x"


def test_missing_file_and_folder(tmp_path):
    with pytest.raises(AppError, match="could not be found"):
        encrypt_file(tmp_path / "missing", PASSWORD, PASSWORD)
    with pytest.raises(AppError, match="could not be found"):
        decrypt_file(tmp_path / "missing.enc", PASSWORD)
    with pytest.raises(AppError, match="could not be opened"):
        encrypt_file(tmp_path, PASSWORD, PASSWORD)


def test_read_error_during_encryption_leaves_nothing(tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    path.write_bytes(b"x")

    def fail(file, size):
        raise AppError("The file could not be read: Device error.")

    monkeypatch.setattr(encryption, "_read", fail)
    with pytest.raises(AppError, match="could not be read"):
        encrypt_file(path, PASSWORD, PASSWORD)
    assert list(tmp_path.iterdir()) == [path]


def test_large_file_is_not_loaded_into_memory(tmp_path):
    path = tmp_path / "video.mp4"
    with open(path, "wb") as f:
        f.truncate(60 * CHUNK_SIZE)
    tracemalloc.start()
    opened = decrypt_file(encrypt_file(path, PASSWORD, PASSWORD), PASSWORD)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert opened.stat().st_size == 60 * CHUNK_SIZE
    assert peak < 10 * CHUNK_SIZE
