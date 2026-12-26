import io
import struct
import zlib

import docx
import pymupdf
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Inches
from PIL import Image, ImageOps

from app import metadata_cleaner
from app.errors import AppError
from app.metadata_cleaner import clean_metadata, read_metadata
from samples import make_samples as s
from tests.leak_check import assert_gone

# The fake photo has a deliberately broken "extra pictures" section.
pytestmark = pytest.mark.filterwarnings("ignore:Image appears to be a malformed MPO")

SAMPLES = ["photo.jpg", "picture.png", "personal.docx", "personal.pdf", "scanned.pdf"]


def shown(path):
    return {item.name: item.value for item in read_metadata(path).items}


def save(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    return tmp_path / name


# --- All formats ----------------------------------------------------------------


@pytest.mark.parametrize("name", SAMPLES)
def test_metadata_is_shown_and_removed(folder, tmp_path, name):
    original = (folder / name).read_bytes()
    assert s.AUTHOR in shown(folder / name).values()
    result = clean_metadata(folder / name, tmp_path)
    assert result.path.name == name.replace(".", "_cleaned.")
    assert result.removed == len(read_metadata(folder / name).items) > 0
    assert read_metadata(result.path).items == []
    assert s.AUTHOR.encode() not in result.path.read_bytes()
    if name.endswith((".pdf", ".docx")):
        assert_gone(result.path, s.AUTHOR)
    assert (folder / name).read_bytes() == original


@pytest.mark.parametrize("name", SAMPLES)
def test_copy_is_not_saved_if_metadata_is_left(folder, tmp_path, monkeypatch, name):
    suffix = "." + name.split(".")[1]
    split = metadata_cleaner.SPLITTERS[suffix]
    monkeypatch.setitem(metadata_cleaner.SPLITTERS, suffix, lambda data: (split(data)[0], data, []))
    with pytest.raises(AppError, match="no copy was saved"):
        clean_metadata(folder / name, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name, data, message", [
    ("a.txt", b"text", "DOCX, PDF, JPG and PNG files only"),
    ("a.jpg", b"", "damaged"),
    ("a.jpg", b"\xff\xd8\xff\xe1\x00", "damaged"),
    ("a.png", b"\x89PNG\r\n\x1a\n\x00\x00", "damaged"),
    ("a.png", b"not a picture", "damaged"),
    ("a.docx", b"not a word file", "damaged"),
    ("a.pdf", b"not a pdf", "damaged"),
])
def test_unreadable_files_give_clear_errors(tmp_path, name, data, message):
    with pytest.raises(AppError, match=message):
        read_metadata(save(tmp_path, name, data))


@pytest.mark.parametrize("name", ["photo.jpg", "picture.png"])
def test_cut_off_picture_gives_a_clear_error(folder, tmp_path, name):
    data = (folder / name).read_bytes()
    with pytest.raises(AppError, match="damaged"):
        clean_metadata(save(tmp_path, name, data[:len(data) // 2]))


# --- JPG ------------------------------------------------------------------------


def make_photo(orientation=1, **options):
    """A photo with the kinds of hidden data phones and editors really add."""
    picture = Image.effect_noise((160, 100), 80).convert("RGB")
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "Fake Camera"
    exif[0x9C9D] = "Fake Windows Author".encode("utf-16-le")
    exif[0x8769] = {0x9003: "2026:01:15 09:30:00", 0xA431: "SERIAL-123", 0x927C: b"SECRETMAKER"}
    exif[0x8825] = {1: "S", 2: (31.0, 30.0, 0.0), 3: "W", 4: (74.0, 15.0, 0.0), 29: "2026:01:15"}
    file = io.BytesIO()
    picture.save(file, "JPEG", exif=exif, comment=b"SECRETCOMMENT", **options)
    data = file.getvalue()

    def section(marker, body):
        return b"\xff" + bytes([marker]) + struct.pack(">H", len(body) + 2) + body

    extra = (
        section(0xE1, b"http://ns.adobe.com/xap/1.0/\0<x>SECRETXMP</x>")
        + section(0xED, b"Photoshop 3.0\0SECRETIPTC")
        + section(0xE2, b"MPF\0SECRETMPF")
        + section(0xE5, b"SECRETOTHER")
    )
    end_of_first = 4 + struct.unpack(">H", data[4:6])[0]
    return data[:end_of_first] + extra + data[end_of_first:] + b"SECRETVIDEO"


@pytest.mark.parametrize("options", [{}, {"progressive": True}, {"quality": 100, "subsampling": 0}])
def test_jpg_every_kind_of_hidden_data(tmp_path, options):
    path = save(tmp_path, "a.jpg", make_photo(**options))
    found = shown(path)
    assert found["GPS location"] == "-31.50000, -74.25000"
    assert found["Camera serial number"] == "SERIAL-123"
    assert found["Date taken"] == "2026:01:15 09:30:00"
    assert found["Author (Windows)"] == "Fake Windows Author"
    assert found["Comment"] == "SECRETCOMMENT"
    assert {"XMP data", "Photoshop and caption data (IPTC)", "Extra embedded pictures",
            "Other hidden data", "Extra data after the picture", "Camera maker data"} <= set(found)

    cleaned = clean_metadata(path).path.read_bytes()
    for secret in (b"SECRET", b"SERIAL", b"Fake", b"2026:", "Fake".encode("utf-16-le"), b"Exif"):
        assert secret not in cleaned


def test_photo_with_gps_has_none_after_cleaning(folder, tmp_path):
    with Image.open(folder / "photo.jpg") as photo:
        assert photo.getexif().get_ifd(0x8825)
    with Image.open(clean_metadata(folder / "photo.jpg", tmp_path).path) as photo:
        assert not photo.getexif().get_ifd(0x8825)
        assert set(photo.getexif()) <= {0x0112}  # only which way up it is


@pytest.mark.parametrize("orientation", range(1, 9))
def test_jpg_keeps_its_quality_and_stays_the_right_way_up(tmp_path, orientation):
    path = save(tmp_path, "a.jpg", make_photo(orientation))
    with Image.open(path) as before, Image.open(clean_metadata(path).path) as after:
        before, after = ImageOps.exif_transpose(before), ImageOps.exif_transpose(after)
        assert before.size == after.size
        assert before.tobytes() == after.tobytes()


def test_jpg_colour_profile_and_cmyk_are_kept(tmp_path):
    file = io.BytesIO()
    Image.new("CMYK", (40, 40), (10, 200, 30, 5)).save(file, "JPEG", icc_profile=b"fake profile", comment=b"x")
    path = save(tmp_path, "a.jpeg", file.getvalue())
    with Image.open(path) as before, Image.open(clean_metadata(path).path) as after:
        assert after.info["icc_profile"] == b"fake profile"
        assert before.tobytes() == after.tobytes()


def test_damaged_exif_is_still_removed(tmp_path):
    file = io.BytesIO()
    Image.new("RGB", (40, 40)).save(file, "JPEG", exif=b"Exif\0\0SECRET not really exif")
    path = save(tmp_path, "a.jpg", file.getvalue())
    assert list(shown(path)) == ["EXIF data"]
    assert b"SECRET" not in clean_metadata(path).path.read_bytes()


# --- PNG ------------------------------------------------------------------------


def test_png_every_kind_of_hidden_data(tmp_path):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    exif = Image.Exif()
    exif[0x0112], exif[0x013B] = 6, "SECRETARTIST"
    file = io.BytesIO()
    picture = Image.effect_noise((60, 40), 80).convert("RGBA")
    picture.save(file, "PNG", dpi=(300, 300), exif=exif)
    data = file.getvalue()
    extra = (
        chunk(b"tEXt", b"Author\0SECRETAUTHOR")
        + chunk(b"zTXt", b"Note\0\0" + zlib.compress(b"SECRETNOTE"))
        + chunk(b"iTXt", b"Place\0\0\0en\0Ort\0SECRETPLACE")
        + chunk(b"iTXt", b"XML:com.adobe.xmp\0\0\0\0\0<x>SECRETXMP</x>")
        + chunk(b"tIME", struct.pack(">H5B", 2026, 1, 15, 9, 30, 0))
        + chunk(b"prVt", b"SECRETPRIVATE")
    )
    path = save(tmp_path, "a.png", data[:33] + extra + data[33:] + b"SECRETTRAILER")
    found = shown(path)
    assert found["Note"] == "SECRETNOTE"
    assert found["Place"] == "SECRETPLACE"
    assert found["Last changed"] == "2026-01-15 09:30:00"
    assert {"Author", "XMP data", "Other hidden data", "Extra data after the picture"} <= set(found)

    cleaned = clean_metadata(path).path
    for kind in (b"SECRET", b"tEXt", b"zTXt", b"iTXt", b"tIME"):
        assert kind not in cleaned.read_bytes()
    with Image.open(cleaned) as after:
        assert after.convert("RGBA").tobytes() == picture.tobytes()
        assert round(after.info["dpi"][0]) == 300
        assert after.getexif()[0x0112] == 6


# --- DOCX -----------------------------------------------------------------------


def make_word(tmp_path):
    document = docx.Document()
    body = document.element.body
    w = nsdecls("w")
    body.insert(0, parse_xml(
        f'<w:p {w} w:rsidR="00AB12CD"><w:ins w:id="1" w:author="Reviewer One" w:date="2026-01-15T09:30:00Z">'
        "<w:r><w:t>Inserted text</w:t></w:r></w:ins></w:p>"
    ))
    # A title control tied to the document properties, as on Word's cover pages.
    body.insert(1, parse_xml(
        f'<w:sdt {w}><w:sdtPr><w:dataBinding w:xpath="/x" w:storeItemID="{{1}}"/><w:text/></w:sdtPr>'
        "<w:sdtContent><w:p><w:r><w:t>Cover title</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    ))
    paragraph = document.add_paragraph("Visible text")
    document.add_comment(paragraph.runs, text="A comment", author="Reviewer Two", initials="RT")
    document.add_picture(io.BytesIO(make_photo()), width=Inches(1))

    def attach(source, uri, content_type, data, link):
        source.relate_to(Part(PackURI(uri), content_type, data, document.part.package), link)

    office = "http://schemas.openxmlformats.org/officeDocument/2006/"
    attach(document.part.package, "/docProps/custom.xml", "application/x+xml",
           b'<Properties xmlns="p"><property name="Client"><v>SECRETCLIENT</v></property></Properties>',
           office + "relationships/custom-properties")
    attach(document.part, "/customXml/item99.xml", "application/xml", b"<data>SECRETDATA</data>", RT.CUSTOM_XML)
    attach(document.part, "/word/people.xml", "application/x+xml",
           b'<w15:people xmlns:w15="w"><w15:person w15:author="SECRETPERSON"/></w15:people>',
           "http://schemas.microsoft.com/office/2011/relationships/people")

    settings = document.part._settings_part
    template = settings.relate_to("file:///C:/Users/SECRETUSER/a.dotm", office + "relationships/attachedTemplate", True)
    settings.element.append(parse_xml(f'<w:attachedTemplate {nsdecls("w", "r")} r:id="{template}"/>'))
    settings.element.append(parse_xml(
        f'<w:docVars {w}><w:docVar w:name="Case" w:val="SECRETCASE"/></w:docVars>'))
    path = tmp_path / "a.docx"
    document.save(path)
    return path


def test_word_every_kind_of_hidden_data(tmp_path):
    path = make_word(tmp_path)
    metadata = read_metadata(path)
    found = {(item.name, item.value) for item in metadata.items}
    assert metadata.warnings == []
    assert {
        ("Client", "SECRETCLIENT"), ("Case", "SECRETCASE"), ("Reviewer", "Reviewer One"),
        ("Reviewer", "Reviewer Two"), ("Reviewer", "SECRETPERSON"),
        ("Template location", "file:///C:/Users/SECRETUSER/a.dotm"),
        ("Picture 1: GPS location", "-31.50000, -74.25000"),
    } <= found
    assert "Custom data" in {name for name, _ in found}

    cleaned = clean_metadata(path).path
    assert_gone(cleaned, "SECRET", "Reviewer", "2026-01-15", "rsid", "dataBinding", "attachedTemplate", "SERIAL")

    document = docx.Document(cleaned)  # the content itself is unchanged
    texts = ["".join(t.text for t in p._p.iter("{%s}t" % p._p.nsmap["w"])) for p in document.paragraphs]
    assert "Inserted text" in texts and "Visible text" in texts
    assert "Cover title" in "".join(document.element.body.itertext())
    assert [c.text for c in document.comments] == ["A comment"]
    assert len(document.inline_shapes) == 1


def test_word_warns_about_pictures_it_cannot_check(tmp_path):
    file = io.BytesIO()
    Image.new("RGB", (20, 20)).save(file, "GIF")
    document = docx.Document()
    document.add_picture(file)
    document.save(tmp_path / "a.docx")
    assert "could not be checked" in read_metadata(tmp_path / "a.docx").warnings[0]


# --- PDF ------------------------------------------------------------------------


def test_pdf_every_kind_of_hidden_data(tmp_path):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 300), "Visible text")
        page.insert_image(pymupdf.Rect(0, 0, 160, 100), stream=make_photo())
        note = page.add_text_annot((300, 300), "A comment")
        note.set_info(title="SECRETREVIEWER", modDate="D:20260115093000")
        field = pymupdf.Widget()
        field.field_name, field.field_type = "city", pymupdf.PDF_WIDGET_TYPE_TEXT
        field.rect, field.field_value = pymupdf.Rect(72, 400, 300, 420), "Lahore"
        page.add_widget(field)
        pdf.set_metadata({"author": "SECRETOLD", "creationDate": "D:20260115093000+05'00'"})
        pdf.set_xml_metadata("<x>SECRETXMP</x>")
        pdf.xref_set_key(page.xref, "PieceInfo", "<</App<</Private(SECRETPIECE)>>>>")
        pdf.save(path)
    with pymupdf.open(path) as pdf:  # a second version, with a property of its own
        info = int(pdf.xref_get_key(-1, "Info")[1].split()[0])
        pdf.xref_set_key(info, "Company", "(SECRETCOMPANY)")
        pdf.saveIncr()

    found = {(item.name, item.value) for item in read_metadata(path).items}
    assert {
        ("Company", "SECRETCOMPANY"), ("Date created", "2026-01-15 09:30"), ("Reviewer", "SECRETREVIEWER"),
        ("Picture 1: GPS location", "-31.50000, -74.25000"),
    } <= found
    assert {"XMP data", "Private program data", "Dates of comments"} <= {name for name, _ in found}

    with pymupdf.open(path) as pdf:
        before = pdf[0].get_pixmap().samples
    cleaned = clean_metadata(path).path
    assert_gone(cleaned, "SECRET", "SERIAL", "20260115", "2026:01")
    with pymupdf.open(cleaned) as pdf:
        assert pdf[0].get_pixmap().samples == before  # looks exactly the same
        assert [a.info["content"] for a in pdf[0].annots()] == ["A comment"]
        assert [(f.field_name, f.field_value) for f in pdf[0].widgets()] == [("city", "Lahore")]


def test_pdf_with_password_or_attachment(tmp_path):
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
        pdf.embfile_add("file.txt", b"data")
        pdf.save(tmp_path / "attached.pdf")
    with pytest.raises(AppError, match="password-protected"):
        read_metadata(tmp_path / "locked.pdf")
    assert "attached" in read_metadata(tmp_path / "attached.pdf").warnings[0]
