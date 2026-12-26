"""Finds sensitive data in text, assigns a risk level and masks the value.

Pattern matching can miss data or flag harmless text, so the user should always
review the results. Where a rule had to lean one way, it leans towards flagging.
"""

import re
from dataclasses import dataclass, field
from enum import Enum


class Risk(Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class DataType(Enum):
    PASSWORD = "Password"
    IBAN = "IBAN"
    CARD = "Card number"
    CNIC = "CNIC"
    EMAIL = "Email"
    PHONE = "Phone number"


RISK = {
    DataType.PASSWORD: Risk.HIGH,
    DataType.CARD: Risk.HIGH,
    DataType.CNIC: Risk.HIGH,
    DataType.IBAN: Risk.MEDIUM,
    DataType.PHONE: Risk.MEDIUM,
    DataType.EMAIL: Risk.LOW,
}

# When matches overlap, the type listed first in DataType names the finding.
PRIORITY = {data_type: number for number, data_type in enumerate(DataType)}


@dataclass(frozen=True)
class Finding:
    type: DataType
    risk: Risk
    location: str
    masked: str
    start: int
    end: int
    value: str = field(repr=False)  # the real value: never show, log or export it
    block: int = 0  # which piece of the file it is in; used by the redactor


def detect(text, source="", show_line=True, block=0, passwords=()):
    """Return the findings in text, in reading order.

    source says where the text came from, such as "Page 2". The start and end
    positions refer to the text exactly as it was given. passwords holds the
    positions of passwords already known from the layout, such as a table column.
    """
    clean = text.translate(LOOKALIKES)  # same length, so positions still fit
    positions = None
    if INVISIBLE.search(clean):
        positions = [n for n, c in enumerate(clean) if not INVISIBLE.match(c)]
        clean = "".join(clean[n] for n in positions)
    matches = []
    for data_type, find in RULES.items():
        matches += [(start, end, data_type) for start, end in find(clean)]
    if positions:
        matches = [(positions[start], positions[end - 1] + 1, data_type) for start, end, data_type in matches]
    matches += [(start, end, DataType.PASSWORD) for start, end in passwords]

    findings = []
    line_number, counted_to = 1, 0
    for start, end, data_type in _merge_overlaps(matches):
        line_number += text.count("\n", counted_to, start)
        counted_to = start
        location = f"line {line_number}" if show_line or not source else ""
        value = text[start:end]
        findings.append(Finding(
            type=data_type,
            risk=RISK[data_type],
            location=", ".join(filter(None, [source, location])) if source else location.capitalize(),
            masked=mask(data_type, value),
            start=start,
            end=end,
            value=value,
            block=block,
        ))
    return findings


def mask(data_type, value):
    """Hide most of a value, leaving just enough for the user to recognise it."""
    if data_type is DataType.PASSWORD:
        return "********"  # fixed length, so not even the length is revealed
    value = " ".join(INVISIBLE.sub("", value).split())  # it may run over two lines
    if data_type is DataType.EMAIL:
        name, _, domain = value.rpartition("@")
        return f"{name[:1]}***@{domain}"
    keep = 3 if data_type is DataType.PHONE else 4
    hidden = sum(c.isalnum() for c in value) - keep
    result = ""
    for c in value:
        if c.isalnum() and hidden > 0:
            result += "*"
            hidden -= 1
        else:
            result += c
    return result


def _merge_overlaps(matches):
    """Join overlapping matches into one that covers all of them.

    Dropping one of them could leave part of a private value unredacted.
    """
    merged = []
    for start, end, data_type in sorted(matches, key=lambda m: m[:2]):
        if merged and start < merged[-1][1]:
            old_start, old_end, old_type = merged[-1]
            best = min(old_type, data_type, key=PRIORITY.get)
            merged[-1] = (old_start, max(old_end, end), best)
        else:
            merged.append((start, end, data_type))
    return merged


# Word and PDF files often use special dashes and spaces, and Urdu text may use
# its own digits. Each is swapped for one plain character before matching.
LOOKALIKES = {
    **dict.fromkeys(map(ord, "\u00ad\u2010\u2011\u2012\u2013\u2014\u2212"), "-"),
    **dict.fromkeys(map(ord, "\u00a0\u2007\u2009\u202f"), " "),
    0xFF1A: ":", 0xFF1D: "=", 0xFF20: "@",
    **{first + n: str(n) for first in (0x0660, 0x06F0, 0xFF10) for n in range(10)},
}
# Characters that take no space on the screen but would break up a value. They come
# from web pages, and from chats that mix Urdu and English.
INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")

# A long value may continue on the next line, which is common in PDF files.
NEXT_LINE = r"[ -]?\r?\n ?"


# --- Emails ---------------------------------------------------------------

EMAIL = re.compile(
    r"(?<!\w)\w[\w.%+'&-]{0,63}@(?:[\w-]{1,63}\.){1,8}[^\W\d_]{2,24}"
)


def find_emails(text):
    return [m.span() for m in EMAIL.finditer(text)]


# --- Phone numbers --------------------------------------------------------

_GAP = r"[ .()-]{0,2}"
PHONES = [
    # Pakistani mobile: 0300-1234567, +92 300 1234567, 923001234567, 0300 / 1234567
    re.compile(
        rf"(?<![0-9+])(?:\(?(?:\+|00)?92\)?{_GAP}(?:\(0\) ?)?|\(?0)3(?:{_GAP}[0-9]){{2}}"
        rf"(?:{_GAP}| ?[/-] ?|{NEXT_LINE})[0-9](?:{_GAP}[0-9]){{6}}(?![0-9])"
    ),
    # Landline with a gap after the area code: 042-35761234, (051) 111 222 333
    re.compile(r"(?<![0-9+])\(?0[1-9][0-9]{1,3}(?:\)[ .-]?|[ .-]{1,2})[0-9](?:[ .-]?[0-9]){5,8}(?![0-9])"),
    # International: +44 20 7946 0958
    re.compile(rf"(?<![0-9+])\(?\+[1-9](?:{_GAP}[0-9]){{7,14}}(?![0-9])"),
    # Any other number after a label: "Phone: 555 123 4567"
    re.compile(
        r"(?i)(?<![a-z])(?:telephone|phone|mobile|cell|tel|whatsapp|fax)[ \t]*"
        r"(?:(?:no\b\.?|number|#)[ \t]*[:=]?|[:=])[ \t]*"
        rf"(?P<value>\(?[0-9](?:{_GAP}[0-9]){{6,14}})(?![0-9])"
    ),
]


def find_phones(text):
    spans = []
    for pattern in PHONES:
        for m in pattern.finditer(text):
            start, end = m.span("value" if "value" in pattern.groupindex else 0)
            if text[start] == "(" and ")" not in text[start:end]:
                start += 1  # the bracket belongs to the sentence, not the number
            spans.append((start, end))
    return spans


# --- CNIC numbers ---------------------------------------------------------

# 5-7-1 digits. Without separators the first digit must be 1 to 8, which are the
# province codes; this avoids book barcodes, which start with 9.
CNIC = re.compile(
    rf"(?<![0-9])(?:[1-9][0-9]{{4}}(?:[ -]{{1,3}}|{NEXT_LINE})[0-9]{{7}}(?:[ -]{{1,3}}|{NEXT_LINE})[0-9]"
    r"|(?<![0-9]\.)[1-8][0-9]{4}-?[0-9]{7}-?[0-9])(?![0-9])"  # and not the end of a decimal number
)


def find_cnics(text):
    return [m.span() for m in CNIC.finditer(text)]


# --- Card numbers ---------------------------------------------------------

DIGIT_GROUPS = re.compile(rf"[0-9]+(?:(?:[ .-]{{1,3}}|{NEXT_LINE})[0-9]+)*")
CARD_LENGTHS = (16, 15, 14, 19, 18, 17)  # most common first


def luhn_valid(digits):
    total = 0
    for position, digit in enumerate(reversed(digits)):
        number = int(digit)
        if position % 2 == 1:
            number = number * 2 - 9 if number > 4 else number * 2
        total += number
    return total % 10 == 0


def find_cards(text):
    """Look for whole groups of digits that together form a valid card number.

    Working in groups means "4111 1111 1111 1111 123" is still recognised when
    a security code or date follows the card number.
    """
    spans = []
    for run in DIGIT_GROUPS.finditer(text):
        groups = [m.span() for m in re.finditer(r"[0-9]+", run.group())]
        i = 0
        while i < len(groups):
            count = _card_group_count(run.group(), groups, i)
            if count:
                first, last = groups[i], groups[i + count - 1]
                spans.append((run.start() + first[0], run.start() + last[1]))
            i += count or 1
    return spans


def _card_group_count(run, groups, first):
    """How many groups, starting at first, form a card number (0 if none)."""
    if run[groups[first][0]] not in "23456":  # first digits used by card networks
        return 0
    digits, candidates = "", {}
    for count, (start, end) in enumerate(groups[first:first + 6], 1):
        if run.count("\n", groups[first][0], start) > 1:
            break  # one number per line is a list, not a card
        # Cards are never printed in groups of 1 or 2, but number tables often are.
        if end - start < 3 or len(digits) + end - start > max(CARD_LENGTHS):
            break
        digits += run[start:end]
        candidates[len(digits)] = (count, digits)
    for length in CARD_LENGTHS:
        if length in candidates and luhn_valid(candidates[length][1]):
            count = candidates[length][0]
            # Cards starting with 2 use only this range, so lists of years do not match.
            if digits[0] == "2" and not 2221 <= int(digits[:4]) <= 2720:
                continue
            if not _is_decimal(run, groups[first:first + count]):
                return count
    return 0


def _is_decimal(run, groups):
    """Tell 37198371019.888618 from a card written as 4111.1111.1111.1111."""
    start, end = groups[0][0], groups[-1][1]
    if len(groups) == 1:
        return run[start - 1:start] == "."
    return "." in run[start:end] and any(b - a != 4 for a, b in groups)


# --- IBANs ----------------------------------------------------------------

IBAN_START = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}[0-9]{2}")
PAKISTANI_IBAN = re.compile(r"PK[0-9]{2}[A-Z]{4}[0-9]{16}")
IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22,
    "BH": 22, "BR": 29, "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22,
    "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18, "FO": 18, "FR": 27,
    "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28,
    "IE": 22, "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20,
    "LB": 28, "LC": 32, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "LY": 25, "MC": 27,
    "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15,
    "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24,
    "SC": 31, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "ST": 25, "SV": 28, "TL": 23,
    "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}


def iban_checksum_valid(iban):
    """The standard check: letters become 10 to 35 and the remainder must be 1."""
    moved = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def find_ibans(text):
    spans = []
    for m in IBAN_START.finditer(text):
        length = IBAN_LENGTHS.get(m.group()[:2].upper())
        if length is None:
            continue
        rest = re.compile(r"(?:(?:[ -]|%s)?[A-Za-z0-9]){%d}(?![A-Za-z0-9])" % (NEXT_LINE, length - 4))
        tail = rest.match(text, m.end())
        if tail is None:
            continue
        iban = re.sub(r"[\s-]", "", text[m.start():tail.end()]).upper()
        # The Pakistani layout is distinctive enough to accept with a typing mistake.
        if iban_checksum_valid(iban) or PAKISTANI_IBAN.fullmatch(iban):
            spans.append((m.start(), tail.end()))
    return spans


# --- Labelled passwords ---------------------------------------------------

# Gaps are limited to 50 characters, because unlimited ones make the search very slow
# on text with long runs of spaces or tabs.
PASSWORD = re.compile(
    r"""(?ix)
    (?: password | pass[ ]word | passcode | passwd | (?<![a-z])(?:pwd|pw|pass|pin) )
    (?: GAP? \([^)\n]{1,30}\) | GAP [0-9]{1,2} | GAP for GAP [\w .-]{1,30} )?
    ["']?
    (?:
        GAP? SIGN GAP?                    # Password: value
      |                                   # weaker signs need a digit in the value:
        (?: GAP (?:is|was) GAP? :? GAP    #   the password is value
          | GAP - GAP                     #   Password - value
          | [ ]{0,50} \t GAP?             #   two table cells
          | GAP? SIGN GAP? \r?\n GAP?     #   value on the next line
        ) (?=\S*[0-9])
    )
    (?P<value> "[^"\n]+" | '[^'\n]+' | \S+ (?: GAP / GAP \S+ )? )  # or: name / password
    """.replace("GAP?", r"[ \t]{0,50}").replace("GAP", r"[ \t]{1,50}")
    .replace("SIGN", r"(?:=>|->|→|[:=](?:-(?=[ \t]))?)")  # ":-" is a common way to write ":"
)
PIN = re.compile(r"(?i)(?<![a-z])(?:pin|passcode)(?: code)?[ \t]{1,50}(?P<value>[0-9]{4,8})(?![\w-])")
# These words often mean something else, so the value must contain a digit.
KEY = re.compile(
    r"(?i)(?<![a-z])(?:wi-?fi[ _]key|api[ _-]?key|secret(?:[ _]key)?|access[ _](?:key|code))[\"']?"
    r"[ \t]{0,50}[:=][ \t]{0,50}(?P<value>(?=\S*[0-9])\S{4,})"
)
# A passphrase contains spaces, so everything up to the end of the line or table cell counts.
PASSPHRASE = re.compile(r"(?i)passphrase[\"']?[ \t]{0,50}[:=][ \t]{0,50}(?P<value>\S[^\r\n\t]*)")
REDACTED = "[REDACTED]"  # what the redactor puts in place of a removed value
# "Password: ********", an empty form line, or a value that was already redacted
BLANK = re.compile(r"""["']?(?:[*•●_.xX-]+|\[REDACTED\]\S*)["']?""")


def find_passwords(text):
    return [
        m.span("value")
        for pattern in (PASSWORD, PASSPHRASE, PIN, KEY)
        for m in pattern.finditer(text)
        if not BLANK.fullmatch(m["value"])
    ]


RULES = {
    DataType.PASSWORD: find_passwords,
    DataType.IBAN: find_ibans,
    DataType.CARD: find_cards,
    DataType.CNIC: find_cnics,
    DataType.EMAIL: find_emails,
    DataType.PHONE: find_phones,
}
