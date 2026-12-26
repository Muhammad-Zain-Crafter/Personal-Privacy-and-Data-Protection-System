"""Finds passwords in tables, where the label is a heading and not beside the value.

    Name    Password
    Ali     abc123

Each function returns the (start, end) positions of the passwords in the text.
"""

import re

import pymupdf

from app.detector import BLANK

LABEL = re.compile(
    r"(?i)(?:(?:[\w-]+[ _-])?(?:password|pass word|passcode|passwd|passphrase)|pwd|pw|pass|pin|pin code)s?"
    r"(?: ?\([^)]*\))?:?"
)
HEADING = re.compile(
    r"(?i)(?:full |user ?|first |last |login |account )?(?:name|user|e-?mail|email address|login|account|id|no\.?|number"
    r"|#|site|website|service|app|system|url|link|phone|mobile|role|notes?|date|status|department):?"
)
NO_VALUE = re.compile(r"(?i)yes|no|n/?a|none|nil")
SEPARATORS = ("\t", "|", ";", ",", "  ")


def heading_columns(cells):
    """Which columns hold passwords, if these cells are the headings of a table."""
    cells = [cell.strip(" \t\r\n\"'") for cell in cells]
    labels = [number for number, cell in enumerate(cells) if LABEL.fullmatch(cell)]
    others = [cell for cell in cells if cell and not LABEL.fullmatch(cell)]
    if any(re.search(r"[0-9@]", cell) for cell in others):
        return []  # a row of values, not headings
    if len(others) >= 2 or any(HEADING.fullmatch(cell) for cell in others):
        return labels
    return []


def value_columns(cells, columns):
    """Which of these cells are passwords, given the password columns of the table."""
    if not columns and len(cells) == 2 and LABEL.fullmatch(cells[0].strip()) and not HEADING.fullmatch(cells[1].strip()):
        columns = [1]  # a form: the label is in the first cell and the value in the second
    return [
        n for n in columns
        if n < len(cells) and cells[n].strip() and not any(p.fullmatch(cells[n].strip()) for p in (BLANK, NO_VALUE, LABEL))
    ]


def trim(text, start, end):
    """Leave out spaces around the value."""
    value = text[start:end]
    return start + len(value) - len(value.lstrip()), start + len(value.rstrip())


# --- Text files: a heading line, then lines with the same separator ----------


def in_text(text):
    spans = []
    done = 0
    for heading in re.finditer(r"(?im)^[^\n]*(?:pass|pwd|pin|pw)[^\n]*$", text):
        if heading.start() < done or len(heading.group()) > 2000:
            continue
        for separator in SEPARATORS:
            cells = _split(heading.group(), separator)
            columns = heading_columns([heading.group()[a:b] for a, b in cells])
            if columns:
                done = _read_rows(text, heading.end() + 1, separator, len(cells), columns, spans)
                break
    return spans


def _read_rows(text, position, separator, count, columns, spans):
    """Read lines until an empty one and return where the table ended."""
    while position < len(text):
        end = text.find("\n", position)
        end = len(text) if end < 0 else end
        line = text[position:end]
        if not line.strip():
            break
        cells = _split(line, separator)
        if len(cells) == count:
            for n in value_columns([line[a:b] for a, b in cells], columns):
                spans.append(trim(text, position + cells[n][0], position + cells[n][1]))
        position = end + 1
    return position


def _split(line, separator):
    """Cell positions. A separator inside double quotes belongs to the value."""
    if separator == "  ":
        gaps = [m.span() for m in re.finditer(r" {2,}", line.rstrip())]
    else:
        gaps, quoted = [], False
        for position, c in enumerate(line):
            if c == '"':
                quoted = not quoted
            elif c == separator and not quoted:
                gaps.append((position, position + 1))
        if quoted:  # a lone quote is just a character
            gaps = [(p, p + 1) for p, c in enumerate(line) if c == separator]
    starts = [0, *(end for _, end in gaps)]
    ends = [*(start for start, _ in gaps), len(line)]
    return list(zip(starts, ends))


# --- PDF pages: a PDF has no real tables, only text at certain positions ------


def on_page(text, boxes):
    """boxes holds one rectangle per character, or None for the end of a line."""
    if not re.search(r"(?i)pass|pwd|pin|pw", text):
        return []
    lines = []  # (start, end, rectangle)
    for match in re.finditer(r"[^\n]+", text):
        rectangle = pymupdf.Rect()
        for box in boxes[match.start():match.end()]:
            rectangle |= box
        if match.group().strip():
            lines.append((*match.span(), rectangle))

    spans = set()
    for label in lines:
        if LABEL.fullmatch(text[label[0]:label[1]].strip()):
            spans.update(_under_or_beside(text, lines, label))
    return [trim(text, start, end) for start, end in sorted(spans)]


def _under_or_beside(text, lines, label):
    def texts(row):
        return [text[start:end] for start, end, _ in row]

    row = _same_row(lines, label)
    columns = heading_columns(texts(row))
    if row.index(label) not in columns:
        return [row[n][:2] for n in value_columns(texts(row), [])]

    place = row.index(label)
    left = row[place - 1][2].x1 if place else float("-inf")
    right = row[place + 1][2].x0 if place + 1 < len(row) else float("inf")
    found, bottom, height = [], label[2].y1, label[2].height
    for line in sorted(lines, key=lambda item: item[2].y0):
        box = line[2]
        if box.y0 < bottom - height / 2 or not (left <= box.x0 < right):
            continue
        if box.y0 - bottom > 3 * height or len(_same_row(lines, line)) < 2:
            break  # below the table
        bottom = box.y1
        if value_columns([text[line[0]:line[1]]], [0]):
            found.append(line[:2])
    return found


def _same_row(lines, line):
    middle = (line[2].y0 + line[2].y1) / 2
    return sorted((other for other in lines if other[2].y0 < middle < other[2].y1), key=lambda item: item[2].x0)
