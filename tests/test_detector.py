import time

import pytest

from app.detector import DataType as T
from app.detector import Risk, detect, luhn_valid
from samples import make_samples as s


def found(text):
    return [(f.type, f.value) for f in detect(text)]


@pytest.mark.parametrize("data_type, value", [
    (T.EMAIL, "ali.test@example.com"),
    (T.EMAIL, "ali+work@mail.example.co.uk"),
    (T.EMAIL, "o'brien@example.com"),
    (T.PHONE, "0300-1234567"),
    (T.PHONE, "03001234567"),
    (T.PHONE, "0300 123 4567"),
    (T.PHONE, "+92 300 1234567"),
    (T.PHONE, "+92 (0)300 1234567"),
    (T.PHONE, "00923001234567"),
    (T.PHONE, "923001234567"),
    (T.PHONE, "042-35761234"),
    (T.PHONE, "(042) 35761234"),
    (T.PHONE, "051-111 222 333"),
    (T.PHONE, "0300 - 1234567"),
    (T.PHONE, "0300/1234567"),
    (T.PHONE, "0300-\n1234567"),                   # continues on the next line
    (T.PHONE, "+44 20 7946 0958"),
    (T.PHONE, "+1 (555) 123-4567"),
    (T.CNIC, "12345-1234567-1"),
    (T.CNIC, "12345 1234567 1"),
    (T.CNIC, "1234512345671"),
    (T.CNIC, "12345\u20131234567\u20131"),        # dashes as Word writes them
    (T.CNIC, "۱۲۳۴۵-۱۲۳۴۵۶۷-۱"),                  # Urdu digits
    (T.CNIC, "12345-\n1234567-1"),
    (T.CNIC, "12345\u200b-1234567-1"),             # an invisible character inside
    (T.EMAIL, "ali@\u200bexample.com"),
    (T.CARD, "4111 1111 1111 1111"),
    (T.CARD, "4111.1111.1111.1111"),
    (T.CARD, "4111  1111  1111  1111"),
    (T.CARD, "4111 1111\n1111 1111"),
    (T.CARD, "2223 0000 4841 0010"),              # newer Mastercard numbers
    (T.IBAN, "PK36SCBL00000011\n23456702"),
    (T.CARD, "4111-1111-1111-1111"),
    (T.CARD, "4111111111111111"),
    (T.CARD, "3782 822463 10005"),                # 15 digits
    (T.CARD, "3056 930902 5904"),                 # 14 digits
    (T.IBAN, "PK36SCBL0000001123456702"),
    (T.IBAN, "PK36 SCBL 0000 0011 2345 6702"),
    (T.IBAN, "pk36scbl0000001123456702"),
    (T.IBAN, "PK99ABCD1234567890123456"),         # Pakistani layout, wrong checksum
    (T.IBAN, "GB82 WEST 1234 5698 7654 32"),
    (T.IBAN, "DE89370400440532013000"),
])
def test_value_is_detected_exactly(data_type, value):
    assert found(f"Record: {value}, checked today") == [(data_type, value)]
    assert found(value) == [(data_type, value)]


@pytest.mark.parametrize("text, value", [
    ("Password: hunter", "hunter"),
    ("PASSWORD = Abc@123", "Abc@123"),
    ("db_password=abc", "abc"),
    ("pwd:abc", "abc"),
    ("PIN: 1234", "1234"),
    ("Password (temporary): abc", "abc"),
    ("Password for Gmail: abc", "abc"),
    ('{"password": "my secret", "id": 5}', '"my secret"'),
    ("The password is abc123", "abc123"),
    ("Password - abc123", "abc123"),
    ("Password\tabc123", "abc123"),
    ("Password:\nabc123", "abc123"),
    ("Username/Password: ali / abc123", "ali / abc123"),
    ("Password:" + " " * 30 + "abc", "abc"),
    ("pw: abc", "abc"),
    ("PW = Abc@99", "Abc@99"),
    ("Pass word: abc", "abc"),
    ("password \u2192 abc", "abc"),
    ("password => abc", "abc"),
    ("Password\uff1a abc", "abc"),
    ("Password :- abc", "abc"),
    ("My password was abc123", "abc123"),
    ("ATM PIN 4821", "4821"),
    ("Passcode 445566", "445566"),
    ("Wifi key: abc12345", "abc12345"),
    ("api_key=abc12345", "abc12345"),
    ("Secret: s3cr3tkey", "s3cr3tkey"),
    ("Passphrase: correct horse battery staple", "correct horse battery staple"),
])
def test_labelled_password_is_detected(text, value):
    assert found(text) == [(T.PASSWORD, value)]


def test_bracket_around_a_phone_number_is_not_included():
    assert found("Contact Ali (0300-1234567).") == [(T.PHONE, "0300-1234567")]


def test_labelled_phone_in_unusual_format():
    assert found("Phone: 555 123 4567") == [(T.PHONE, "555 123 4567")]
    assert found("Mobile No. 5551234567") == [(T.PHONE, "5551234567")]


@pytest.mark.parametrize("text", [
    s.HARMLESS,
    "",
    "Please choose a strong password.",
    "The password is required for login.",
    "Password: ********",
    "Password: ____________",
    "Email\tPassword\tPhone",
    "The passport office opens at 9.",
    "Card 4111 1111 1111 1112",                   # fails the Luhn check
    "Order 1234567890123452",                     # valid Luhn, but no card starts with 1
    "Table: 45 23 67 89 12 34 56 78 90",
    "GB83 WEST 1234 5698 7654 32",                # wrong checksum
    "ISBN 9781234567897",
    "12345-1234567-12",
    "Dates 2026-12-25, 25/12/2026 and 01-12-2026",
    "Server 192.168.100.200 version 10.0.26300",
    "user@localhost and @username",
    "Total Rs. 1,234,567.00",
    "Years 2021 2022 2023 2024 2025 2026 2027 2028 2029 2030",
    "4111\n1111\n1111\n1111",                     # one number per line is a list
    "Values 37198371019.888618 and 0.3689613327287886 and 7.3160351186001",
    "Secret: the recipe uses honey",
    "The password was changed in 2026.",
    "Press the pin 3 times",
    "Password: -",
    "Meeting 03/12/2026 10:30",
])
def test_harmless_text_is_not_flagged(text):
    assert found(text) == []


def test_every_type_in_the_sample_record():
    findings = detect("\n".join(s.LINES))
    assert [(f.type, f.value, f.risk, f.location) for f in findings] == [
        (T.EMAIL, s.EMAIL, Risk.LOW, "Line 2"),
        (T.PHONE, s.PHONE, Risk.MEDIUM, "Line 3"),
        (T.CNIC, s.CNIC, Risk.HIGH, "Line 4"),
        (T.CARD, s.CARD, Risk.HIGH, "Line 5"),
        (T.IBAN, s.IBAN, Risk.MEDIUM, "Line 6"),
        (T.PASSWORD, s.PASSWORD, Risk.HIGH, "Line 7"),
    ]
    assert [f.masked for f in findings] == [
        "a***@example.com",
        "****-****567",
        "*****-****567-1",
        "**** **** **** 1111",
        "********************6702",
        "********",
    ]


def test_location_includes_the_source():
    [finding] = detect(f"first line\n{s.EMAIL}", source="Page 2")
    assert finding.location == "Page 2, line 2"


def test_positions_match_the_original_text():
    text = f"ID \u2013 12345\u20131234567\u20131 / {s.EMAIL}"
    for finding in detect(text):
        assert text[finding.start:finding.end] == finding.value


def test_value_on_two_lines_is_shown_on_one():
    [finding] = detect("Card 4111 1111\n1111 1111")
    assert finding.masked == "**** **** **** 1111"


def test_card_followed_by_other_numbers():
    assert found("4111 1111 1111 1111 12/28 123") == [(T.CARD, s.CARD)]
    assert found("4111 1111 1111 1111 123") == [(T.CARD, s.CARD)]


def test_two_numbers_side_by_side():
    assert found("0300-1234567 0321-7654321") == [(T.PHONE, "0300-1234567"), (T.PHONE, "0321-7654321")]
    assert found(f"{s.CARD} 5555 5555 5555 4444") == [(T.CARD, s.CARD), (T.CARD, "5555 5555 5555 4444")]


def test_overlapping_matches_cover_the_whole_value():
    # The password rule alone stops at the first space.
    assert found("Password: 4111 1111 1111 1111") == [(T.PASSWORD, s.CARD)]


def test_real_value_is_hidden_when_a_finding_is_printed():
    [finding] = detect(f"CNIC {s.CNIC}")
    assert s.CNIC not in repr(finding)
    assert s.CNIC not in str(finding)


def test_luhn():
    assert luhn_valid("4111111111111111")
    assert not luhn_valid("4111111111111112")


@pytest.mark.parametrize("piece", ["1", "a", "a.", "123 ", "+1 ", "a@a.", "password ", "PK36 ", "password:\t", " ",
                                   "password" + " " * 2000, "password" + "\t" * 2000])
def test_unusual_text_does_not_freeze_the_scan(piece):
    started = time.perf_counter()
    detect(piece * (200_000 // len(piece)))
    assert time.perf_counter() - started < 5
