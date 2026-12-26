"""The testing plan in section 11 of the requirements, done in the real window,
followed by the rules in section 6 that apply to the whole application."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pymupdf
from PIL import Image

from app.logger import read_log
from samples import make_samples as s
from tests.leak_check import assert_gone
from tests.test_interface import PASSWORD, copy, fill, open_file, shared_window, status, wait, window  # noqa: F401

PROJECT = Path(__file__).parent.parent
GPS, ROTATION = 0x8825, 0x0112


def press(window, button):
    button.invoke()
    wait(window)


def encrypt(window, path):
    screen = open_file(window, path, "Encrypt and decrypt")
    fill(screen, PASSWORD, PASSWORD)
    press(window, screen.run_button)
    return window.new_path


def decrypt(window, path, password):
    screen = open_file(window, path, "Encrypt and decrypt")
    fill(screen, password)
    window.new_path = None
    press(window, screen.run_button)
    return window.new_path


# --- Section 11: testing plan -------------------------------------------------------


def test_1_file_with_a_cnic_and_an_email_both_are_detected(window, tmp_path):
    path = tmp_path / "form.txt"
    path.write_text(f"CNIC: {s.CNIC}\nEmail: {s.EMAIL}\n", encoding="utf-8")
    screen = open_file(window, path)
    assert [(f.type.value, f.value) for f in screen.result.findings] == [("CNIC", s.CNIC), ("Email", s.EMAIL)]


def test_2_redacted_pdf_searched_for_the_value_not_found(window, copy):
    path = copy("personal.pdf")
    screen = open_file(window, path)
    screen.all_button.invoke()
    press(window, screen.redact_button)

    def hits(file, value):
        with pymupdf.open(file) as pdf:
            return sum(len(page.search_for(value)) for page in pdf)

    for value in (s.CNIC, s.EMAIL, s.PHONE, s.CARD, s.IBAN, s.PASSWORD):
        assert hits(path, value) > 0  # the search itself works
        assert hits(window.new_path, value) == 0
        assert_gone(window.new_path, value)  # nor anywhere else inside the file


def test_3_photo_with_gps_cleaned_no_gps_remains(window, copy):
    path = copy("photo.jpg")
    screen = open_file(window, path, "Metadata")
    press(window, screen.clean_button)
    with Image.open(path) as before, Image.open(window.new_path) as after:
        assert before.getexif().get_ifd(GPS)
        assert not after.getexif().get_ifd(GPS)
        assert set(after.getexif()) <= {ROTATION}  # kept so that the photo is not turned
        assert before.tobytes() == after.tobytes()


def test_4_encrypt_then_decrypt_matches_the_original(window, copy):
    for name in ("personal.docx", "personal.pdf", "photo.jpg"):
        path = copy(name)
        encrypted = encrypt(window, path)
        assert path.read_bytes() not in encrypted.read_bytes()
        decrypted = decrypt(window, encrypted, PASSWORD)
        assert decrypted != path and decrypted.read_bytes() == path.read_bytes()


def test_5_wrong_password_is_refused_with_a_message(window, copy):
    encrypted = encrypt(window, copy("personal.txt"))
    assert decrypt(window, encrypted, "not the password") is None
    assert status(window).startswith("Wrong password")


def test_6_altered_encrypted_file_is_reported_as_tampering(window, copy):
    encrypted = encrypt(window, copy("personal.txt"))
    data = bytearray(encrypted.read_bytes())
    data[-20] ^= 1  # a single bit
    encrypted.write_bytes(data)
    assert decrypt(window, encrypted, PASSWORD) is None
    assert "changed or damaged" in status(window)
    assert read_log()[-1]["result"] == "Failed"


# --- Section 6: privacy, security and safety ------------------------------------------

WHOLE_APP = '''
import sys
from pathlib import Path

NETWORK = ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname",
           "urllib.Request", "http.client.connect", "ftplib.connect", "smtplib.connect")
used = []
sys.addaudithook(lambda event, args: used.append(event) if event in NETWORK else None)

folder, password = Path(sys.argv[1]), sys.argv[2]
from app import interface, logger
logger.LOG_FILE = folder / "log" / "activity.log"

from app.encryption import decrypt_file, encrypt_file
from app.logger import Action, Result, log_action
from app.metadata_cleaner import clean_metadata, read_metadata
from app.redactor import redact_file
from app.report import export_report
from app.scanner import scan_file

for path in sorted(folder.glob("*.*")):
    if path.suffix in (".txt", ".docx", ".pdf"):
        result = scan_file(path)
        export_report(path, result)
        if result.findings:
            redact_file(path, result.findings)
    if path.suffix != ".txt":
        read_metadata(path)
        clean_metadata(path)
    decrypt_file(encrypt_file(path, password, password), password)
    log_action(Action.ENCRYPT, Result.SUCCESS, path)
print("network use:", used)
import socket
try:
    socket.create_connection(("127.0.0.1", 9), timeout=0.2)
except OSError:
    pass
print("the check works:", bool(used))
'''


def test_whole_app_is_offline_keeps_originals_and_never_saves_the_password(folder, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    names = ["harmless.txt", "personal.txt", "personal.docx", "personal.pdf", "photo.jpg", "picture.png", "scanned.pdf"]
    originals = {name: (folder / name).read_bytes() for name in names}
    for name, data in originals.items():
        (work / name).write_bytes(data)
    password = "Unusual-Pass-7391"

    done = subprocess.run(
        [sys.executable, "-c", WHOLE_APP, str(work), password],
        cwd=PROJECT, capture_output=True, text=True, timeout=50,
    )
    assert done.returncode == 0, done.stderr
    assert "network use: []" in done.stdout
    assert "the check works: True" in done.stdout

    for name, data in originals.items():
        assert (work / name).read_bytes() == data, f"{name} was changed"
    files = [p for p in work.rglob("*") if p.is_file()]
    assert len(files) > 25
    encrypted = [p.read_bytes() for p in files if p.suffix == ".enc"]
    assert len(encrypted) == len(names)
    for path in files:
        data = path.read_bytes()
        assert password.encode() not in data and password.encode("utf-16-le") not in data
    log = (work / "log" / "activity.log").read_text(encoding="utf-8")
    assert not any(value in log for value in (*names, s.EMAIL, s.CNIC, password))


def test_key_is_not_stored_in_the_encrypted_file(window, copy):
    data = encrypt(window, copy("personal.txt")).read_bytes()
    keys = hashlib.scrypt(PASSWORD.encode(), salt=data[8:24], n=2 ** 17, r=8, p=1, maxmem=2 ** 28, dklen=64)
    assert keys[:32] not in data and keys[32:] not in data
