"""Reading, scanning and redacting whole files.

Redacted files are checked by searching everything stored in them, not by using
the app's own reader, because a leak it cannot see is the most dangerous kind.
"""

import time

import docx
import pymupdf
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app import redactor
from app.detector import DataType as T
from app.errors import AppError
from app.extractor import open_document
from app.redactor import redact_file
from app.scanner import scan_file
from samples import make_samples as s
from tests.leak_check import assert_gone

ALL_VALUES = [s.EMAIL, s.PHONE, s.CNIC, s.CARD, s.IBAN, s.PASSWORD]


@pytest.mark.parametrize("name", ["personal.txt", "personal.docx", "personal.pdf"])
def test_the_leak_check_itself_works(folder, name):
    for value in ALL_VALUES:
        with pytest.raises(AssertionError):
            assert_gone(folder / name, value)


# --- All formats ------------------------------------------------------------


@pytest.mark.parametrize("name", ["personal.txt", "personal.docx", "personal.pdf"])
def test_everything_is_found_and_redacted(folder, tmp_path, name):
    original = (folder / name).read_bytes()
    result = scan_file(folder / name)
    assert {f.value for f in result.findings} == set(ALL_VALUES)
    assert result.warnings == []

    done = redact_file(folder / name, result.findings, tmp_path)
    assert done.path.name == name.replace("personal", "personal_redacted")
    assert done.removed == 6
    assert_gone(done.path, *ALL_VALUES)
    assert scan_file(done.path).findings == []
    assert (folder / name).read_bytes() == original


@pytest.mark.parametrize("name", ["personal.txt", "personal.docx", "personal.pdf"])
def test_only_selected_findings_are_redacted(folder, tmp_path, name):
    findings = scan_file(folder / name).findings
    done = redact_file(folder / name, [f for f in findings if f.type is T.CNIC], tmp_path)
    assert_gone(done.path, s.CNIC)
    assert {f.value for f in scan_file(done.path).findings} == set(ALL_VALUES) - {s.CNIC}


def test_locations(folder):
    def places(name):
        return {f.type: f.location for f in scan_file(folder / name).findings}

    assert places("personal.txt")[T.CNIC] == "Line 4"
    assert places("personal.pdf")[T.CNIC] == "Page 1, line 4"
    word = places("personal.docx")
    assert word[T.CNIC] == "Paragraph 2"
    assert word[T.IBAN] == "Table 1, row 2"
    assert word[T.EMAIL] == "Header, paragraph 1"


def test_redacted_copy_goes_next_to_the_original_by_default(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text(s.EMAIL, encoding="utf-8")
    findings = scan_file(path).findings
    assert redact_file(path, findings).path == tmp_path / "a_redacted.txt"
    assert redact_file(path, findings).path == tmp_path / "a_redacted (2).txt"
    assert path.read_text(encoding="utf-8") == s.EMAIL


def test_nothing_selected(folder):
    with pytest.raises(AppError, match="Select at least one"):
        redact_file(folder / "personal.txt", [])


def test_file_changed_after_the_scan(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text(f"Email {s.EMAIL}", encoding="utf-8")
    findings = scan_file(path).findings
    path.write_text(f"New first line\nEmail {s.EMAIL}", encoding="utf-8")
    with pytest.raises(AppError, match="scan it again"):
        redact_file(path, findings)


@pytest.mark.parametrize("name", ["personal.txt", "personal.docx", "personal.pdf"])
def test_copy_is_not_saved_if_a_value_is_left(folder, tmp_path, monkeypatch, name):
    kind = type(redactor.open_document(folder / name))
    monkeypatch.setitem(redactor._REDACT, kind, lambda *args: (folder / name).read_bytes())
    with pytest.raises(AppError, match="no copy was saved"):
        redact_file(folder / name, scan_file(folder / name).findings, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name, data, message", [
    ("a.docx", b"not a word file", "damaged"),
    ("a.docx", b"", "damaged"),
    ("a.pdf", b"not a pdf", "damaged"),
    ("a.pdf", b"", "damaged"),
    ("a.txt", b"\x00\x01\x02binary", "not look like a text file"),
    ("a.xlsx", b"data", "Only TXT, DOCX and PDF"),
])
def test_unreadable_files_give_clear_errors(tmp_path, name, data, message):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(AppError, match=message):
        scan_file(tmp_path / name)


def test_damaged_zip_and_missing_file(folder, tmp_path):
    data = (folder / "personal.docx").read_bytes()
    (tmp_path / "cut.docx").write_bytes(data[:len(data) // 2])
    with pytest.raises(AppError, match="damaged"):
        scan_file(tmp_path / "cut.docx")
    with pytest.raises(AppError, match="could not be found"):
        scan_file(tmp_path / "missing.txt")


# --- TXT ----------------------------------------------------------------------


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_txt_encoding_and_line_endings_are_kept(tmp_path, encoding):
    path = tmp_path / "a.txt"
    path.write_bytes(f"Café\r\nCNIC {s.CNIC}\nend\r\n".encode(encoding))
    done = redact_file(path, scan_file(path).findings)
    assert done.path.read_bytes() == "Café\r\nCNIC [REDACTED]\nend\r\n".encode(encoding)


def test_other_copies_of_a_selected_value_are_removed(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text(
        f"Password: {s.PASSWORD}\nLog in with {s.PASSWORD} today\n"
        "Call 0300-1234567 or +92 300 1234567 or 0321-7654321\n",
        encoding="utf-8",
    )
    findings = scan_file(path).findings
    done = redact_file(path, findings[:2])  # the password and the first phone number
    assert done.path.read_text(encoding="utf-8") == (
        "Password: [REDACTED]\nLog in with [REDACTED] today\n"
        "Call [REDACTED] or [REDACTED] or 0321-7654321\n"
    )
    assert done.removed == 4


def test_plain_word_password_does_not_damage_other_text(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("Password: sunday\nClosed on sunday. PIN: 2026\nYear 2026", encoding="utf-8")
    done = redact_file(path, scan_file(path).findings)
    assert done.path.read_text(encoding="utf-8") == (
        "Password: [REDACTED]\nClosed on sunday. PIN: [REDACTED]\nYear 2026"
    )


# --- DOCX: places where private data hides ------------------------------------

W = nsdecls("w")


def word_with(tmp_path, *xml, setup=None):
    document = docx.Document()
    for piece in xml:
        document.element.body.insert(0, parse_xml(piece))
    if setup:
        setup(document)
    path = tmp_path / "a.docx"
    document.save(path)
    return path


def redact_all(path):
    findings = scan_file(path).findings
    assert findings
    return redact_file(path, findings).path


def test_word_tracked_changes(tmp_path):
    # 0300-1111111 was changed to 0300-1234567; both versions are in the file.
    path = word_with(tmp_path, f"""<w:p {W}><w:r><w:t>Phone 0300-</w:t></w:r>
        <w:del w:id="1" w:author="x"><w:r><w:delText>1111111</w:delText></w:r></w:del>
        <w:ins w:id="2" w:author="x"><w:r><w:t>1234567</w:t></w:r></w:ins></w:p>""")
    found = [(f.value, f.location) for f in scan_file(path).findings]
    assert found == [("0300-1234567", "Paragraph 1"), ("0300-1111111", "Paragraph 1 (deleted text)")]
    assert_gone(redact_all(path), "1111111", "1234567")


def test_word_link_and_field_code(tmp_path):
    def add_link(document):
        document.part.relate_to(f"mailto:{s.EMAIL}", RELATIONSHIP_TYPE.HYPERLINK, is_external=True)

    path = word_with(tmp_path, f"""<w:p {W}>
        <w:r><w:instrText> HYPERLINK "mailto:ali.</w:instrText></w:r>
        <w:r><w:instrText>test@example.com" </w:instrText></w:r>
        <w:r><w:t>Write to {s.EMAIL}</w:t></w:r></w:p>""", setup=add_link)
    findings = scan_file(path).findings
    assert [f.location for f in findings] == ["Paragraph 1", "Paragraph 1 (hidden code)", "Link address"]
    done = redact_file(path, findings[:1])  # selecting the visible one removes all three
    assert done.removed == 3
    assert_gone(done.path, s.EMAIL, "test@example.com")


def test_word_text_box(tmp_path):
    box = f"<w:txbxContent><w:p><w:r><w:t>CNIC {s.CNIC}</w:t></w:r></w:p></w:txbxContent>"
    path = word_with(tmp_path, f"""<w:p {W}
        xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
        xmlns:v="urn:schemas-microsoft-com:vml"><w:r><w:t>Before </w:t><mc:AlternateContent>
        <mc:Choice Requires="wps"><w:drawing>{box}</w:drawing></mc:Choice>
        <mc:Fallback><w:pict><v:textbox>{box}</v:textbox></w:pict></mc:Fallback>
        </mc:AlternateContent></w:r></w:p>""")
    assert [f.location for f in scan_file(path).findings] == ["Text box, paragraph 1"]
    assert_gone(redact_all(path), s.CNIC)


def test_word_comment_properties_and_custom_data(tmp_path):
    def setup(document):
        paragraph = document.add_paragraph(f"CNIC {s.CNIC}")
        document.add_comment(paragraph.runs, text=f"Old email {s.EMAIL}", author="x")
        document.core_properties.title = f"Record of {s.CNIC}"
        data = f'<record cnic="{s.CNIC}">{s.CNIC}</record>'.encode()
        part = Part(PackURI("/customXml/item99.xml"), "application/xml", data, document.part.package)
        document.part.relate_to(part, RELATIONSHIP_TYPE.CUSTOM_XML)

    path = word_with(tmp_path, setup=setup)
    assert "Comment, paragraph 1" in [f.location for f in scan_file(path).findings]
    assert_gone(redact_all(path), s.CNIC, s.EMAIL)


def test_word_label_and_value_in_separate_cells_and_nested_table(tmp_path):
    def setup(document):
        cells = document.add_table(1, 2).rows[0].cells
        cells[0].text, cells[1].text = "Password:", "hunter"
        nested = document.add_table(1, 1).cell(0, 0).add_table(1, 2).rows[0].cells
        nested[0].text, nested[1].text = "Phone", s.PHONE

    path = word_with(tmp_path, setup=setup)
    found = [(f.value, f.location) for f in scan_file(path).findings]
    assert found == [("hunter", "Table 1, row 1"), (s.PHONE, "Table 2, row 1")]
    done = redact_all(path)
    assert_gone(done, "hunter", s.PHONE)
    assert docx.Document(done).tables[0].cell(0, 0).text == "Password:"


def test_word_special_dash_and_formatting(tmp_path):
    path = word_with(tmp_path, f"""<w:p {W}><w:r><w:t>ID 12345</w:t><w:noBreakHyphen/>
        <w:t>1234567</w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>-1 end</w:t></w:r></w:p>""")
    done = redact_all(path)
    assert docx.Document(done).paragraphs[0].text == "ID [REDACTED] end"
    assert_gone(done, "1234567")


def test_word_warns_about_pictures(folder, tmp_path):
    path = word_with(tmp_path, setup=lambda d: d.add_picture(str(folder / "picture.png")))
    assert "Text inside pictures was not checked." in scan_file(path).warnings


# --- PDF: places where private data hides ---------------------------------------


def pdf_with(tmp_path, setup, **save):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Visible page")
        setup(pdf, page)
        pdf.save(path, **save)
    return path


def test_pdf_lines_above_and_below_are_kept(tmp_path):
    lines = ["Above 1111 text", f"Middle {s.CNIC} text", "Below 2222 text"]
    path = pdf_with(tmp_path, lambda pdf, page: page.insert_text((72, 100), lines, lineheight=0.9))
    with pymupdf.open(redact_all(path)) as pdf:
        text = pdf[0].get_text()
    assert "Above 1111 text" in text and "Below 2222 text" in text
    assert "Middle" in text and s.CNIC not in text


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_pdf_rotated_pages(tmp_path, rotation):
    def setup(pdf, page):
        page.insert_text((72, 100), f"CNIC {s.CNIC} end")
        page.insert_text((300, 500), f"Mail {s.EMAIL}", rotate=90)
        page.set_rotation(rotation)

    done = redact_all(pdf_with(tmp_path, setup))
    assert_gone(done, s.CNIC, s.EMAIL)
    with pymupdf.open(done) as pdf:
        assert pdf[0].rotation == rotation
        assert "Visible page" in pdf[0].get_text()


def test_pdf_slanted_text(tmp_path):
    def setup(pdf, page):
        point = pymupdf.Point(100, 500)
        page.insert_text(point, f"CNIC {s.CNIC} end", morph=(point, pymupdf.Matrix(30)))
        page.insert_text((160, 500), "Below the slope")

    done = redact_all(pdf_with(tmp_path, setup))
    assert_gone(done, s.CNIC)
    with pymupdf.open(done) as pdf:
        assert "Below the slope" in pdf[0].get_text()


def test_pdf_form_field_text_box_note_link_and_bookmark(tmp_path):
    def setup(pdf, page):
        field = pymupdf.Widget()
        field.field_name, field.field_type = "f", pymupdf.PDF_WIDGET_TYPE_TEXT
        field.rect, field.field_value = pymupdf.Rect(72, 200, 300, 220), "field@example.com"
        page.add_widget(field)
        page.add_freetext_annot(pymupdf.Rect(72, 240, 300, 260), "box@example.com")
        page.add_text_annot((400, 100), "note@example.com")
        page.add_text_annot((400, 200), "harmless note")
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 60, 200, 75),
                          "uri": "mailto:link@example.com"})
        pdf.set_toc([[1, "Write to mark@example.com", 1]])

    path = pdf_with(tmp_path, setup)
    found = {f.value for f in scan_file(path).findings}
    names = ["field", "box", "note", "link", "mark"]
    assert found == {f"{n}@example.com" for n in names}
    done = redact_all(path)
    assert_gone(done, *found)
    with pymupdf.open(done) as pdf:
        assert "Visible page" in pdf[0].get_text()
        assert [a.info["content"] for a in pdf[0].annots()] == ["harmless note"]
        assert pdf.get_toc()[0][1] == "Write to [REDACTED]"


def test_pdf_hidden_text(tmp_path):
    def setup(pdf, page):
        page.insert_text((-300, 300), "off@example.com")
        page.insert_text((72, 300), "invisible@example.com", render_mode=3)
        page.insert_text((72, 400), "layer@example.com", oc=pdf.add_ocg("Hidden", on=False))

    path = pdf_with(tmp_path, setup)
    found = {f.value for f in scan_file(path).findings}
    assert found == {"off@example.com", "invisible@example.com", "layer@example.com"}
    done = redact_all(path)
    assert_gone(done, *found)
    with pymupdf.open(done) as pdf:  # the layer is still hidden
        assert [g["on"] for g in pdf.get_ocgs().values()] == [False]


def test_pdf_title_and_earlier_versions(tmp_path):
    path = pdf_with(tmp_path, lambda pdf, page: page.insert_text((72, 100), f"CNIC {s.CNIC}"))
    with pymupdf.open(path) as pdf:  # adds a second version to the end of the file
        pdf.set_metadata({"title": f"Record \u2013 {s.CNIC}"})
        pdf.saveIncr()
    done = redact_all(path)
    assert_gone(done, s.CNIC)
    assert done.read_bytes().count(b"%%EOF") == 1


def test_pdf_picture_behind_the_text_is_erased(tmp_path):
    # A scan with a readable text layer: the picture shows the number as well.
    def setup(pdf, page):
        grey = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 595, 842))
        grey.clear_with(200)
        page.insert_image(page.rect, pixmap=grey)
        page.insert_text((72, 100), s.CNIC, render_mode=3)

    path = pdf_with(tmp_path, setup)
    with pymupdf.open(path) as pdf:
        box = pdf[0].search_for(s.CNIC)[0]
    with pymupdf.open(redact_all(path)) as pdf:
        assert pdf[0].get_pixmap().pixel(int(box.x0 + 20), int(box.y0 + 5)) == (0, 0, 0)
        picture = pymupdf.Pixmap(pdf, pdf[0].get_images()[0][0])
        x = int((box.x0 + 20) * picture.width / 595)
        y = int((box.y0 + box.height / 2) * picture.height / 842)
        assert picture.pixel(x, y) != (200, 200, 200)
        assert picture.pixel(5, 5) == (200, 200, 200)


def test_scanned_pdf_is_never_reported_as_safe(folder):
    result = scan_file(folder / "scanned.pdf")
    assert result.findings == []
    assert "not checked: page 1" in result.warnings[0]


def test_password_protected_pdf(tmp_path):
    path = pdf_with(tmp_path, lambda pdf, page: None,
                    encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(AppError, match="password-protected"):
        scan_file(path)


# --- Speed ----------------------------------------------------------------------


def test_twenty_page_files_scan_in_under_ten_seconds(tmp_path):
    lines = [f"{n}. Ordinary text on this line, mail {s.EMAIL} or call {s.PHONE}" for n in range(45)]
    pdf = pymupdf.open()
    word = docx.Document()
    for _ in range(20):
        pdf.new_page().insert_text((50, 50), lines, fontsize=11)
        for line in lines:
            word.add_paragraph(line)
    pdf.save(tmp_path / "a.pdf")
    word.save(tmp_path / "a.docx")
    for name in ("a.pdf", "a.docx"):
        started = time.perf_counter()
        findings = scan_file(tmp_path / name).findings
        assert len(findings) == 20 * 45 * 2
        assert time.perf_counter() - started < 10
        # The 10-second target covers scanning. This only makes sure that redacting
        # an extreme number of findings (1,800) does not hang.
        started = time.perf_counter()
        assert redact_file(tmp_path / name, findings).removed == len(findings)
        assert time.perf_counter() - started < 40


def test_values_that_continue_on_the_next_line(tmp_path):
    lines = ["CNIC 12345-", "1234567-1 keep-one", "Card 4111 1111", "1111 1111 keep-two"]
    text = tmp_path / "a.txt"
    text.write_text("\r\n".join(lines), encoding="utf-8", newline="")
    paths = [text, pdf_with(tmp_path, lambda pdf, page: page.insert_text((72, 72), lines))]
    for path in paths:
        result = scan_file(path)
        assert [f.type for f in result.findings] == [T.CNIC, T.CARD]
        copy = redact_file(path, result.findings).path
        assert_gone(copy, "12345-", "1234567-1", "4111 1111", "1111 1111")
        left = "".join(b.text for b in open_document(copy).blocks)
        assert "keep-one" in left and "keep-two" in left
