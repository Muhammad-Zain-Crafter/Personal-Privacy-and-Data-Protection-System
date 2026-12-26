"""Passwords in tables, where only the heading says that they are passwords."""

import docx
import pymupdf
import pytest

from app.detector import DataType as T
from app.redactor import redact_file
from app.scanner import scan_file
from tests.leak_check import assert_gone, everything_in

ROWS = [("Name", "Password", "City"), ("Ali", "sunshine", "Lahore"), ("Sara", "blue-7-sky", "Karachi")]


def passwords(path):
    return [f.value for f in scan_file(path).findings if f.type is T.PASSWORD]


def make_word(path, rows):
    document = docx.Document()
    table = document.add_table(len(rows), len(rows[0]))
    for row, values in zip(table.rows, rows):
        for cell, value in zip(row.cells, values):
            cell.text = value
    document.save(path)
    return path


def make_pdf(path, rows, width=130):
    pdf = pymupdf.open()
    page = pdf.new_page()
    for y, values in enumerate(rows):
        for x, value in enumerate(values):
            page.insert_text((72 + x * width, 100 + y * 20), value)
    page.insert_text((72, 100 + len(rows) * 20 + 5), "This sentence is below the table and is not a password.")
    pdf.save(path)
    return path


def make_text(path, rows, separator):
    path.write_text("\n".join(separator.join(r) for r in rows) + "\n\nBelow, the, table\n", encoding="utf-8")
    return path


def every_kind(tmp_path, rows):
    yield make_word(tmp_path / "a.docx", rows)
    yield make_pdf(tmp_path / "a.pdf", rows)
    for number, separator in enumerate(["\t", ",", ";", " | ", "     "]):
        yield make_text(tmp_path / f"{number}.txt", rows, separator)


def test_password_column_is_found_and_redacted(tmp_path):
    for path in every_kind(tmp_path, ROWS):
        assert passwords(path) == ["sunshine", "blue-7-sky"], path.name
        copy = redact_file(path, scan_file(path).findings).path
        assert_gone(copy, "sunshine", "blue-7-sky")
        assert passwords(copy) == []
        assert "Karachi" in everything_in(copy)


def test_first_cell_may_be_empty(tmp_path):
    rows = [("", "User", "Password"), ("", "ali", "sunshine")]
    assert passwords(make_word(tmp_path / "a.docx", rows)) == ["sunshine"]


def test_form_with_labels_in_the_first_column(tmp_path):
    rows = [("Password", "sunshine"), ("Email", "ali@example.com"), ("City", "Lahore")]
    assert passwords(make_word(tmp_path / "a.docx", rows)) == ["sunshine"]
    assert passwords(make_pdf(tmp_path / "a.pdf", rows)) == ["sunshine"]


def test_quoted_value_with_a_comma(tmp_path):
    rows = [("name", "password"), ("ali", '"a,b"'), ("sara", 'c"d')]
    assert passwords(make_text(tmp_path / "a.txt", rows, ",")) == ['"a,b"', 'c"d']


@pytest.mark.parametrize("rows", [
    [("Name", "Password", "City"), ("Ali", "********", "Lahore"), ("Sara", "", "Karachi")],
    [("Rule", "Password", "Notes"), ("Required", "yes", "always")],
    [("Topic", "Passport", "City"), ("Travel", "needed", "Lahore")],
])
def test_tables_without_real_passwords(tmp_path, rows):
    for path in every_kind(tmp_path, rows):
        assert passwords(path) == [], path.name
