"""The later phases rely on these samples, so check they contain what they should."""

import docx
import pymupdf
from PIL import Image

from samples import make_samples as s


def test_txt(folder):
    text = (folder / "personal.txt").read_text(encoding="utf-8")
    for value in (s.EMAIL, s.PHONE, s.CNIC, s.CARD, s.IBAN, s.PASSWORD):
        assert value in text


def test_docx(folder):
    document = docx.Document(folder / "personal.docx")
    cnic = next(p for p in document.paragraphs if s.CNIC in p.text)
    assert all(s.CNIC not in run.text for run in cnic.runs)  # split across pieces
    assert document.tables[0].cell(0, 1).text == s.CARD
    assert s.EMAIL in document.sections[0].header.paragraphs[0].text
    assert document.core_properties.author == s.AUTHOR


def test_text_pdf(folder):
    with pymupdf.open(folder / "personal.pdf") as pdf:
        text = pdf[0].get_text()
        for value in (s.EMAIL, s.PHONE, s.CNIC, s.CARD, s.IBAN, s.PASSWORD):
            assert value in text
        assert pdf.metadata["author"] == s.AUTHOR


def test_scanned_pdf_has_a_picture_but_no_text(folder):
    with pymupdf.open(folder / "scanned.pdf") as pdf:
        assert pdf[0].get_text().strip() == ""
        assert pdf[0].get_images()


def test_images_have_metadata(folder):
    with Image.open(folder / "photo.jpg") as photo:
        gps = photo.getexif().get_ifd(0x8825)
        assert gps[1] == "N" and gps[3] == "E"
    with Image.open(folder / "picture.png") as picture:
        assert picture.text["Author"] == s.AUTHOR
