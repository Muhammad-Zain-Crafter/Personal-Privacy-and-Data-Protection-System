"""Drives the real window, kept hidden, the way a user would."""

import shutil
import threading
import time
import tkinter
from pathlib import Path

import pytest

from app import interface, logger, screens
from app.home import CARDS
from app.interface import MainWindow
from app.logger import Action, read_log
from samples import make_samples as s

PASSWORD = "correct horse 42"


@pytest.fixture(scope="module")
def shared_window():
    try:
        window = MainWindow()
    except tkinter.TclError:
        pytest.skip("no screen available")
    window.withdraw()
    yield window
    window.destroy()


@pytest.fixture
def window(shared_window, tmp_path, monkeypatch):
    monkeypatch.setattr(logger, "LOG_FILE", tmp_path / "log" / "activity.log")
    shared_window.path = None
    shared_window.show_screen("Scan and redact")
    for name in ("Scan and redact", "Metadata"):
        shared_window.screens[name].file_changed()
    return shared_window


@pytest.fixture
def copy(folder, tmp_path):
    def copy(name):
        return Path(shutil.copy(folder / name, tmp_path / name))
    return copy


def wait(window):
    end = time.time() + 20
    while window.busy and time.time() < end:
        window.update()
        time.sleep(0.005)
    assert not window.busy
    window.update()


def open_file(window, path, screen="Scan and redact"):
    window.show_screen(screen)
    window.set_file(path)
    wait(window)
    return window.screens[screen]


def status(window):
    return window.status.cget("text")


def is_on(button):
    return button.cget("state") == "normal"


def cells(screen, row):
    item = screen.table.view.item(str(row))
    return [item["text"].strip(), *map(str, item["values"])]


# --- Home ---------------------------------------------------------------------------


def test_window_opens_on_the_home_page_inside_the_screen():
    opened = MainWindow()
    opened.update()
    left, top, right, bottom = opened._free_area()
    assert opened.current == "Home"
    assert left <= opened.winfo_rootx() and opened.winfo_rootx() + opened.winfo_width() <= right
    assert top <= opened.winfo_rooty() and opened.winfo_rooty() + opened.winfo_height() <= bottom
    opened.destroy()


def test_clicking_a_home_card_opens_its_tool(window):
    window.deiconify()  # a hidden window gets no mouse events
    try:
        for number, (name, _) in enumerate(CARDS):
            window.show_screen("Home")
            window.update()
            assert "never changed" in status(window)
            canvas = window.screens["Home"].canvas
            place = {"x": canvas.winfo_width() * (2 * number + 1) // 6, "y": canvas.winfo_height() - 60}
            canvas.event_generate("<Motion>", **place)
            assert canvas.cget("cursor") == "hand2"
            canvas.event_generate("<ButtonPress-1>", **place)
            canvas.event_generate("<ButtonRelease-1>", **place)
            assert window.current == name
            assert status(window) == ""
    finally:
        window.withdraw()


@pytest.mark.parametrize("name, screen", [
    ("personal.pdf", "Scan and redact"),
    ("photo.jpg", "Metadata"),
    ("personal.txt.enc", "Encrypt and decrypt"),
])
def test_file_chosen_at_home_opens_the_right_tool(window, copy, tmp_path, monkeypatch, name, screen):
    path = tmp_path / name
    if name.endswith(".enc"):
        path.write_bytes(b"data")
    else:
        copy(name)
    monkeypatch.setattr(interface.filedialog, "askopenfilename", lambda **options: str(path))
    window.show_screen("Home")
    window.screens["Home"].start_button.invoke()
    wait(window)
    assert window.current == screen and window.path == path
    if name.endswith(".enc"):
        assert window.screens[screen].mode.get() == "Decrypt"


def test_empty_pages_explain_themselves_until_there_are_results(window, copy):
    for name in ("Scan and redact", "Metadata", "Activity log"):
        window.show_screen(name)
        assert window.screens[name].table.guide, name
    scan = open_file(window, copy("personal.txt"))
    assert scan.table.guide is None
    assert open_file(window, copy("harmless.txt")).table.guide  # lists what was checked
    assert open_file(window, copy("scanned.pdf")).table.guide is None  # not everything was checked


# --- Scan and redact --------------------------------------------------------------


def test_scan_select_and_redact(window, copy):
    path = copy("personal.docx")
    screen = open_file(window, path)
    assert screen.headline == "Scan complete 6 findings"
    assert [(tile[0], tile[1]) for tile in screen.hero.tiles] == [
        ("3", "High risk"), ("2", "Medium risk"), ("1", "Low risk"),
    ]
    assert cells(screen, 0) == ["High", "CNIC", "Paragraph 2", "*****-****567-1"]
    assert not is_on(screen.redact_button)

    screen.toggle("0")
    assert set(cells(screen, 0)[3]) == {"\u2588"}  # inked out
    assert is_on(screen.redact_button)
    screen.redact_button.invoke()
    wait(window)
    assert status(window) == (
        "Saved personal_redacted.docx with 1 place removed. The original still contains everything."
    )

    window.continue_button.invoke()  # carry on with the new file
    wait(window)
    assert window.path.name == "personal_redacted.docx"
    assert len(screen.result.findings) == 5
    assert screen.ticked == set()


def test_copies_of_a_value_are_ticked_together(window, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("0300-1234567\n+92 300 1234567\n0321-7654321", encoding="utf-8")
    screen = open_file(window, path)
    screen.toggle("1")
    assert screen.ticked == {0, 1}
    screen.toggle("0")
    assert screen.ticked == set()


def test_select_all_and_clear(window, copy):
    screen = open_file(window, copy("personal.txt"))
    screen.all_button.invoke()
    assert len(screen.ticked) == 6 and screen.all_button.cget("text") == "CLEAR SELECTION"
    screen.all_button.invoke()
    assert screen.ticked == set() and screen.all_button.cget("text") == "SELECT ALL"


def test_real_values_never_appear_in_the_window(window, copy):
    screen = open_file(window, copy("personal.txt"))
    shown = " ".join(" ".join(cells(screen, n)) for n in range(6))
    for value in (s.EMAIL, s.PHONE, s.CNIC, s.CARD, s.IBAN, s.PASSWORD):
        assert value not in shown


def test_scanned_page_is_not_called_safe(window, copy):
    screen = open_file(window, copy("scanned.pdf"))
    assert screen.headline == "Not everything could be checked"
    assert "not checked: page 1" in screen.warning.cget("text")
    screen = open_file(window, copy("harmless.txt"))  # the warning goes away again
    assert screen.headline == "Scan complete No private information found"
    assert screen.hero.tiles == []
    assert screen.warning.cget("text") == "" and not screen.warning.grid_info()


def test_export_report(window, copy, tmp_path):
    screen = open_file(window, copy("personal.pdf"))
    screen.report_button.invoke()
    wait(window)
    assert (tmp_path / "personal_report.html").exists()
    assert "personal_report.html" in status(window)
    assert not window.continue_button.grid_info()  # a report is not a file to work on


# --- Metadata ---------------------------------------------------------------------


def test_view_and_clean_metadata(window, copy):
    screen = open_file(window, copy("photo.jpg"), "Metadata")
    assert screen.headline == "Metadata checked 4 hidden details found"
    assert ["GPS location", "31.59250, 74.30944"] in [cells(screen, n) for n in range(4)]
    screen.clean_button.invoke()
    wait(window)
    assert "Saved photo_cleaned.jpg without 4 hidden details" in status(window)
    window.continue_button.invoke()
    wait(window)
    assert screen.headline == "Metadata checked No hidden details found"
    assert not is_on(screen.clean_button)


# --- Encryption -------------------------------------------------------------------


def fill(screen, password, repeated=""):
    screen.password.delete(0, "end")
    screen.repeated.delete(0, "end")
    screen.password.insert(0, password)
    screen.repeated.insert(0, repeated)
    screen.update_controls()


def test_encrypt_then_decrypt(window, copy):
    path = copy("personal.txt")
    screen = open_file(window, path, "Encrypt and decrypt")
    assert screen.mode.get() == "Encrypt" and not is_on(screen.run_button)
    fill(screen, PASSWORD, PASSWORD)
    screen.run_button.invoke()
    wait(window)
    assert "The original can still be opened by anyone" in status(window)
    assert screen.password.get() == screen.repeated.get() == ""

    window.continue_button.invoke()
    assert screen.mode.get() == "Decrypt"  # chosen because the file ends with .enc
    fill(screen, "wrong password")
    screen.run_button.invoke()
    wait(window)
    assert status(window).startswith("Wrong password")
    assert not window.folder_button.grid_info()

    fill(screen, PASSWORD)
    screen.run_button.invoke()
    wait(window)
    assert window.new_path.read_bytes() == path.read_bytes()


@pytest.mark.parametrize("password, repeated, message", [
    ("short", "short", "at least 8"),
    (PASSWORD, PASSWORD + "x", "not the same"),
])
def test_password_problems_are_explained(window, copy, password, repeated, message):
    screen = open_file(window, copy("personal.txt"), "Encrypt and decrypt")
    fill(screen, password, repeated)
    screen.run_button.invoke()
    wait(window)
    assert message in status(window)


def test_passwords_do_not_stay_in_the_window(window, copy):
    screen = open_file(window, copy("personal.txt"), "Encrypt and decrypt")
    for leave in (
        lambda: window.show_screen("Activity log"),
        lambda: window.set_file(copy("photo.jpg")),
        lambda: screen.set_mode("Decrypt"),
    ):
        window.show_screen("Encrypt and decrypt")
        fill(screen, PASSWORD, PASSWORD)
        screen.show_password.select()
        leave()
        assert screen.password.get() == screen.repeated.get() == ""
        assert not screen.show_password.get()


# --- Files that cannot be used ------------------------------------------------------


def test_unsupported_type_is_explained_and_can_still_be_encrypted(window, tmp_path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"data")
    assert "cannot be scanned" in open_file(window, path).headline
    window.show_screen("Metadata")
    assert "no metadata to show" in window.screens["Metadata"].headline
    window.show_screen("Encrypt and decrypt")
    screen = window.screens["Encrypt and decrypt"]
    fill(screen, PASSWORD, PASSWORD)
    assert is_on(screen.run_button)


def test_damaged_and_deleted_files(window, copy, tmp_path):
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"not a pdf")
    screen = open_file(window, path)
    assert "damaged" in status(window)
    assert not is_on(screen.redact_button) and not is_on(screen.report_button)
    assert screen.headline == "This file could not be scanned"
    window.show_screen("Metadata")
    wait(window)
    assert window.screens["Metadata"].headline == "This file could not be read"

    path = copy("personal.txt")
    screen = open_file(window, path)
    screen.toggle_all()
    path.unlink()
    screen.redact_button.invoke()
    wait(window)
    assert "could not be found" in status(window)


def test_unexpected_problem_does_not_reveal_details(window, copy, monkeypatch):
    def fail(path):
        raise RuntimeError(f"secret {s.CNIC}")

    monkeypatch.setattr(screens, "scan_file", fail)
    open_file(window, copy("personal.txt"))
    assert "RuntimeError" in status(window) and s.CNIC not in status(window)


# --- Window behaviour ---------------------------------------------------------------


def test_window_waits_for_a_running_task(window, copy):
    path = copy("personal.txt")
    screen = open_file(window, path)
    release = threading.Event()
    window.run_task("Saving", Action.REDACT, lambda: release.wait(10), lambda result: None, saving=True)
    assert not is_on(window.choose_button) and not is_on(screen.report_button)
    window.show_screen("Metadata")
    window.set_file("other.txt")
    window.close()
    assert window.winfo_exists()  # not closed while a file is being saved
    assert window.current == "Scan and redact" and window.path == path
    release.set()
    wait(window)
    assert is_on(window.choose_button)


def test_choosing_a_file(window, copy, monkeypatch):
    path = copy("personal.txt")
    monkeypatch.setattr(interface.filedialog, "askopenfilename", lambda **options: "")
    window.choose_button.invoke()
    assert window.path is None  # cancelled
    monkeypatch.setattr(interface.filedialog, "askopenfilename", lambda **options: str(path))
    window.choose_button.invoke()
    wait(window)
    assert window.path == path
    assert window.screens["Scan and redact"].hero.label == "personal.txt"

    window.show_screen("Activity log")  # choosing a file there goes back to scanning
    window.choose_button.invoke()
    wait(window)
    assert window.current == "Scan and redact"


def test_activity_log_shows_every_action_without_private_data(window, copy, tmp_path):
    screen = open_file(window, copy("personal.txt"))
    screen.toggle_all()
    screen.redact_button.invoke()
    wait(window)
    encrypt = open_file(window, copy("personal.txt"), "Encrypt and decrypt")
    fill(encrypt, PASSWORD, "different")
    encrypt.run_button.invoke()
    wait(window)

    assert [(e["action"], e["result"], e.get("count")) for e in read_log()] == [
        ("Scan", "Success", 6), ("Redact", "Success", 6), ("Encrypt", "Failed", None),
    ]
    window.show_screen("Activity log")
    log = window.screens["Activity log"]
    assert cells(log, 0)[1:4] == ["Encrypt", "Failed", ".txt"]  # newest first
    text = logger.LOG_FILE.read_text(encoding="utf-8")
    for secret in ("personal", PASSWORD, s.CNIC, s.EMAIL):
        assert secret not in text
