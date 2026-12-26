"""Encrypts and decrypts files with a password, using AES-256-GCM and Scrypt.

Layout of an encrypted file:

    8 bytes   file mark and format version
    16 bytes  random salt, so the same password gives a different key each time
    12 bytes  random nonce
    32 bytes  password check
    ...       encrypted content, the same length as the original
    16 bytes  GCM tag, which reveals any change to the file

GCM reports a wrong password and a changed file in the same way. The password
check is made with a second, separate key and lets the two be told apart. It does
not make guessing easier, because a guess can be tested against the tag anyway.

Passwords and keys are only ever held in memory.
"""

import hmac
import os
import unicodedata
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from app.errors import AppError
from app.safe_save import save_new_file, tagged_name

ENDING = ".enc"
MIN_PASSWORD_LENGTH = 8

MARK = b"PPDPENC\x01"  # the last byte is the format version
SALT_SIZE, NONCE_SIZE, CHECK_SIZE, TAG_SIZE = 16, 12, 32, 16
HEADER_SIZE = len(MARK) + SALT_SIZE + NONCE_SIZE + CHECK_SIZE

# Scrypt needs 128 MB of memory for each guess, which makes guessing slow.
# Changing these numbers requires a new format version.
SCRYPT = {"n": 2 ** 17, "r": 8, "p": 1}

CHUNK_SIZE = 1024 * 1024
MAX_SIZE = 2 ** 36 - 32  # GCM is only safe up to about 64 GB per file


def encrypt_file(path, password, repeated, folder=None):
    """Save an encrypted copy as name.enc and return its path.

    The original file is left as it is, so the user must be told that it is
    still readable.
    """
    path = Path(path)
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError(f"The password must have at least {MIN_PASSWORD_LENGTH} characters.")
    if password != repeated:
        raise AppError("The two passwords are not the same.")

    with _open(path) as file:
        if _size(file) > MAX_SIZE:
            raise AppError("The file is too large to encrypt. The limit is 64 GB.")
        start = MARK + os.urandom(SALT_SIZE + NONCE_SIZE)
        key, check = _derive(password, start)
        return save_new_file(folder or path.parent, path.name + ENDING, _encrypt(file, key, start + check))


def decrypt_file(path, password, folder=None):
    """Save a decrypted copy and return its path.

    The copy gets its final name only after the whole file has passed the
    tamper check. Otherwise it is deleted.
    """
    path = Path(path)
    with _open(path) as file:
        length = _size(file) - HEADER_SIZE - TAG_SIZE
        header = _read(file, HEADER_SIZE)
        if length < 0 or not header.startswith(MARK):
            raise AppError("This file was not encrypted with this application, or it is damaged.")
        start, check = header[:-CHECK_SIZE], header[-CHECK_SIZE:]
        key, expected = _derive(password, start)
        if not hmac.compare_digest(check, expected):
            raise AppError("Wrong password. If you are sure it is correct, the file is damaged.")

        name = path.name[:-len(ENDING)] if path.name.lower().endswith(ENDING) else path.name
        name = tagged_name(name or "file", "decrypted")
        return save_new_file(folder or path.parent, name, _decrypt(file, key, header, length))


def _derive(password, start):
    """Return (encryption key, password check) for a password.

    start is the beginning of the header. The check covers all of it.
    """
    # The same letter can be stored in two ways, depending on the keyboard.
    password = unicodedata.normalize("NFC", password).encode("utf-8", "surrogatepass")
    salt = start[len(MARK):len(MARK) + SALT_SIZE]
    try:
        keys = Scrypt(salt=salt, length=64, **SCRYPT).derive(password)
    except MemoryError:
        raise AppError("There is not enough free memory. Close other programs and try again.") from None
    return keys[:32], hmac.digest(keys[32:], start, "sha256")


def _encrypt(file, key, header):
    encryptor = Cipher(algorithms.AES256(key), modes.GCM(_nonce(header))).encryptor()
    encryptor.authenticate_additional_data(header)
    yield header
    while chunk := _read(file, CHUNK_SIZE):
        yield encryptor.update(chunk)
    yield encryptor.finalize() + encryptor.tag


def _decrypt(file, key, header, length):
    decryptor = Cipher(algorithms.AES256(key), modes.GCM(_nonce(header))).decryptor()
    decryptor.authenticate_additional_data(header)
    while length > 0 and (chunk := _read(file, min(CHUNK_SIZE, length))):
        length -= len(chunk)
        yield decryptor.update(chunk)
    try:
        yield decryptor.finalize_with_tag(_read(file, TAG_SIZE))
    except (InvalidTag, ValueError):
        raise AppError("The encrypted file has been changed or damaged, so it was not decrypted.") from None


def _nonce(header):
    return header[len(MARK) + SALT_SIZE:][:NONCE_SIZE]


def _open(path):
    try:
        return open(path, "rb")
    except FileNotFoundError:
        raise AppError("The file could not be found.") from None
    except OSError as error:
        raise AppError(f"The file could not be opened: {error.strerror}.") from error


def _read(file, size):
    try:
        return file.read(size)
    except OSError as error:
        raise AppError(f"The file could not be read: {error.strerror}.") from error


def _size(file):
    return os.fstat(file.fileno()).st_size
