"""Creates sample files for testing and the demonstration.

All personal data here is fake: placeholder numbers, example.com addresses, a
published test card number and a published example IBAN.
"""

from datetime import datetime
from pathlib import Path

import docx
import pymupdf
from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo

EMAIL = "ali.test@example.com"
PHONE = "0300-1234567"
CNIC = "12345-1234567-1"
CARD = "4111 1111 1111 1111"
IBAN = "PK36SCBL0000001123456702"
PASSWORD = "FakePass#2026"
AUTHOR = "Fake Author"

LINES = [
    "Sample record (fake data)",
    f"Email: {EMAIL}",
    f"Phone: {PHONE}",
    f"CNIC: {CNIC}",
    f"Card: {CARD}",
    f"IBAN: {IBAN}",
    f"Password: {PASSWORD}",
]

# Looks a little like private data, but nothing here should be detected.
HARMLESS = """Meeting notes
Order number: 1234567890123456
Invoice total: 45,000 on 2026-12-01
Remember to choose a strong password.
Version 10.2.33 was released to 1200 users.
"""


def make_txt(folder):
    (folder / "personal.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
    (folder / "harmless.txt").write_text(HARMLESS, encoding="utf-8")


def make_docx(folder):
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = f"Contact: {EMAIL}"
    document.sections[0].footer.paragraphs[0].text = f"Phone: {PHONE}"
    document.add_paragraph(LINES[0])

    # Word often splits one value into differently formatted pieces.
    paragraph = document.add_paragraph("CNIC: ")
    paragraph.add_run(CNIC[:8]).bold = True
    paragraph.add_run(CNIC[8:])

    table = document.add_table(rows=0, cols=2)
    for label, value in (("Card", CARD), ("IBAN", IBAN)):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, value
    document.add_paragraph(LINES[6])

    properties = document.core_properties
    properties.author = AUTHOR
    properties.last_modified_by = AUTHOR
    properties.title = "Fake personal record"
    properties.created = datetime(2026, 1, 15, 9, 30)
    document.save(folder / "personal.docx")


def make_pdfs(folder):
    metadata = {"author": AUTHOR, "title": "Fake personal record"}

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), LINES, fontsize=12)
        pdf.set_metadata(metadata)
        pdf.save(folder / "personal.pdf")
        picture = page.get_pixmap(dpi=100).tobytes("png")

    # A picture of a page: no readable text, so the app must warn about it.
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_image(page.rect, stream=picture)
        pdf.set_metadata(metadata)
        pdf.save(folder / "scanned.pdf", deflate=True)


def make_images(folder):
    picture = Image.new("RGB", (640, 400), "steelblue")
    ImageDraw.Draw(picture).text((40, 40), "Fake sample photo", fill="white")

    exif = Image.Exif()
    exif[0x010F] = "Fake Camera"           # Make
    exif[0x0112] = 6                       # Orientation: shown rotated
    exif[0x013B] = AUTHOR                  # Artist
    exif[0x0132] = "2026:01:15 09:30:00"   # DateTime
    exif[0x8825] = {                       # GPS position of a public landmark in Lahore
        1: "N", 2: (31.0, 35.0, 33.0),
        3: "E", 4: (74.0, 18.0, 34.0),
    }
    picture.save(folder / "photo.jpg", exif=exif)

    info = PngInfo()
    info.add_text("Author", AUTHOR)
    info.add_text("Comment", "Fake private comment")
    picture.save(folder / "picture.png", pnginfo=info)


def make_all(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    make_txt(folder)
    make_docx(folder)
    make_pdfs(folder)
    make_images(folder)


if __name__ == "__main__":
    output = Path(__file__).parent / "files"
    make_all(output)
    print(f"Sample files created in {output}")
