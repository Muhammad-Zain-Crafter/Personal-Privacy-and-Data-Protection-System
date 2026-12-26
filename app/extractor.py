"""Reads text from TXT, DOCX and text-based PDF files.

Each file is split into blocks, such as a paragraph, a table row or a page. A
block also remembers which part of the file each piece of its text came from, so
the redactor can remove exactly that part.

Pictures are not read, because OCR is out of scope. The user is warned instead.
"""

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import docx
import pymupdf
from docx.oxml.parser import parse_xml
from lxml import etree

from app import password_tables
from app.errors import AppError, explain_damage

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


@dataclass
class Block:
    text: str = ""
    source: str = ""
    show_line: bool = False
    parts: list = field(default_factory=list, repr=False)  # where the text came from
    # Only findings touching these spans are new; None means the whole block.
    only: list | None = None
    owner: Any = field(default=None, repr=False)
    passwords: list = field(default_factory=list, repr=False)  # positions known from the layout


def open_document(path, data=None):
    """Read a supported file into memory. The file itself is never kept open."""
    path = Path(path)
    kind = KINDS.get(path.suffix.lower())
    if kind is None:
        raise AppError("Only TXT, DOCX and PDF files can be scanned.")
    return kind(read_file(path) if data is None else data)


def read_file(path):
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        raise AppError("The file could not be found.") from None
    except OSError as error:
        raise AppError(f"The file could not be opened: {error.strerror}.") from error


# --- TXT --------------------------------------------------------------------


class TextFile:
    def __init__(self, data):
        self.text, self.encoding = _decode(data)
        self.blocks = [Block(self.text, show_line=True, passwords=password_tables.in_text(self.text))]
        self.warnings = [] if self.text.strip("\ufeff \t\r\n") else ["The file contains no text."]


def _decode(data):
    """Find an encoding that can also turn the text back into the same bytes."""
    if data.startswith(b"\xff\xfe"):
        encodings = ["utf-16-le"]
    elif data.startswith(b"\xfe\xff"):
        encodings = ["utf-16-be"]
    else:
        encodings = ["utf-8", "cp1252", "latin-1"]
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" in text:
            break
        return text, encoding
    raise AppError("This does not look like a text file, or it is damaged.")


# --- DOCX -------------------------------------------------------------------

AREAS = {
    "header": "Header",
    "footer": "Footer",
    "footnotes": "Footnote",
    "endnotes": "Endnote",
    "comments": "Comment",
}


class WordPackage:
    """A Word file is a package of many XML parts; this opens and saves them all."""

    def __init__(self, data):
        with explain_damage("The Word file is damaged, password-protected or not a real DOCX file."):
            self.document = docx.Document(io.BytesIO(data))
            self.package = self.document.part.package
            self.roots = {}  # package part -> its XML
            for part in self.package.iter_parts():
                if hasattr(part, "element"):
                    self.roots[part] = part.element
                elif part.content_type.endswith("xml") and part.blob:
                    self.roots[part] = parse_xml(part.blob)

    def drop_links(self, source, *endings):
        """Remove the parts or addresses that source links to, by type of link."""
        for link in list(source.rels.values()):
            if link.reltype.endswith(endings):
                del source.rels[link.rId]

    def to_bytes(self):
        for part, root in self.roots.items():
            if not hasattr(part, "element"):
                part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        output = io.BytesIO()
        self.document.save(output)
        return output.getvalue()


class WordFile(WordPackage):
    """Reads every part of a Word file, not only the main text.

    A part of a block is (start, end, element, attribute). The attribute is None
    when the text is the element's own text or stands for a tab or line break.
    """

    def __init__(self, data):
        super().__init__(data)
        self.blocks = []
        self.counts = {}
        for part, root in self.roots.items():
            name = Path(str(part.partname)).stem.rstrip("0123456789")
            is_main = part is self.document.part
            self._collect(root, "" if is_main else AREAS.get(name, "Other text"))
        self._collect_links()
        self.warnings = self._find_warnings()

    def _collect(self, element, area):
        for child in element:
            name = local_name(child)
            if name == "p":
                self._add_blocks(child, area, "paragraph")
            elif name == "tbl":
                self._count(area, "table")
                self.counts[area, "row"] = 0
                headings = None
                for row in _own_rows(child):
                    self._count(area, "row")
                    if headings is None:
                        headings = _TextReader("visible").read(row).cells
                    self._add_blocks(row, area, "row", headings)
            elif name and name != "Fallback":  # Fallback repeats the text for old programs
                self._collect(child, area)

    def _count(self, area, kind):
        self.counts[area, kind] = self.counts.get((area, kind), 0) + 1

    def _add_blocks(self, element, area, kind, headings=()):
        visible = _TextReader("visible").read(element)
        if kind == "paragraph":
            if visible.text.strip():
                self._count(area, "paragraph")
            source = f"paragraph {self.counts.get((area, 'paragraph'), 0) or 1}"
        else:
            source = f"table {self.counts[area, 'table']}, row {self.counts[area, 'row']}"
        source = f"{area}, {source}" if area else source.capitalize()

        self._add(visible, source, headings=headings)
        if visible.found_deleted:
            original = _TextReader("original").read(element)
            self._add(original, f"{source} (deleted text)", only=original.deleted, headings=headings)
        self._add(_TextReader("field").read(element), f"{source} (hidden code)")
        for picture in visible.pictures:
            for attribute in ("title", "descr"):
                text = picture.get(attribute, "")
                self._add_text(text, f"{source} (picture description)", [(0, len(text), picture, attribute)])
        for box in visible.boxes:
            self._collect(box, f"{area}, text box" if area else "Text box")

    def _add(self, reader, source, only=None, headings=()):
        cells = reader.cells
        columns = password_tables.heading_columns(headings) if len(headings) == len(cells) else []
        passwords = [
            password_tables.trim(reader.text, *reader.cell_spans[n])
            for n in password_tables.value_columns(cells, columns)
        ]
        self._add_text(reader.text, source, reader.parts, only, passwords=passwords)

    def _add_text(self, text, source, parts, only=None, owner=None, passwords=()):
        if text.strip():
            self.blocks.append(Block(text, source, parts=parts, only=only, owner=owner, passwords=list(passwords)))

    def _collect_links(self):
        """Link addresses such as mailto:name@example.com are stored separately."""
        for source in [self.package, *self.roots]:
            for link in source.rels.values():
                if link.is_external:
                    self._add_text(unquote(link.target_ref), "Link address", [], owner=link)

    def _find_warnings(self):
        names = [str(p.partname) for p in self.package.iter_parts()]
        warnings = []
        if not any(b.text.strip() for b in self.blocks):
            warnings.append("The file contains no readable text.")
        if any(name.startswith("/word/media/") for name in names):
            warnings.append("Text inside pictures was not checked.")
        if any(name.startswith("/word/embeddings/") for name in names):
            warnings.append("Other files embedded in this document were not checked.")
        return warnings


class _TextReader:
    """Joins the text of a paragraph or table row, which Word splits into pieces.

    Tracked changes give two versions of a sentence, so they are read separately:
    "visible" leaves out deleted text and "original" leaves out inserted text.
    "field" reads the hidden codes behind links and other fields.
    """

    def __init__(self, mode):
        self.mode = mode
        self.pieces, self.parts, self.length = [], [], 0
        self.deleted, self.found_deleted = [], False
        self.pictures, self.boxes = [], []
        self.cell_spans, self.in_cell = [], False

    @property
    def text(self):
        return "".join(self.pieces)

    @property
    def cells(self):
        text = self.text
        return [text[start:end] for start, end in self.cell_spans]

    def read(self, element):
        for child in element:
            name = local_name(child)
            if name == "docPr":
                self.pictures.append(child)
            elif not name or name == "Fallback" or name.endswith("Pr"):
                continue
            elif name == "txbxContent":
                self.boxes.append(child)
            elif name in ("del", "moveFrom"):
                self.found_deleted = True
                if self.mode == "original":
                    start = self.length
                    self.read(child)
                    self.deleted.append((start, self.length))
            elif name in ("ins", "moveTo"):
                if self.mode != "original":
                    self.read(child)
            elif name in ("instrText", "delInstrText"):
                if self.mode == "field":
                    self._add(child.text or "", child)
            elif name in ("t", "delText"):
                self._add_visible(child.text or "", child)
            elif name in SYMBOLS:
                self._add_visible(SYMBOLS[name], child)
            else:
                if name == "tc" and self.length:
                    self._add_visible("\t")
                elif name in ("p", "tr") and self.length and self.pieces[-1] not in "\t\n":
                    self._add_visible("\n")
                if name == "tc" and not self.in_cell:  # not a table inside a cell
                    self.in_cell, start = True, self.length
                    self.read(child)
                    self.in_cell = False
                    self.cell_spans.append((start, self.length))
                else:
                    self.read(child)
        return self

    def _add_visible(self, text, element=None):
        if self.mode != "field":
            self._add(text, element)

    def _add(self, text, element):
        if text:
            if element is not None:
                self.parts.append((self.length, self.length + len(text), element, None))
            self.pieces.append(text)
            self.length += len(text)


SYMBOLS = {"tab": "\t", "ptab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-", "softHyphen": "\u00ad"}


def local_name(element):
    """The tag without its namespace; empty for XML comments."""
    return element.tag.rpartition("}")[2] if isinstance(element.tag, str) else ""


def _own_rows(table):
    """The rows of a table, leaving out rows of tables nested in its cells."""
    for child in table:
        name = local_name(child)
        if name == "tr":
            yield child
        elif name and name != "tbl":
            yield from _own_rows(child)


# --- PDF --------------------------------------------------------------------

TEXT_FLAGS = (
    pymupdf.TEXTFLAGS_RAWDICT
    & ~pymupdf.TEXT_PRESERVE_IMAGES
    & ~pymupdf.TEXT_MEDIABOX_CLIP  # also read text placed outside the visible page
)


DAMAGED_PDF = "The PDF file is damaged and could not be read."


def open_pdf(data):
    with explain_damage("The PDF file is damaged or not a real PDF file."):
        pdf = pymupdf.open(stream=data, filetype="pdf")
    if pdf.needs_pass:
        raise AppError("The PDF file is password-protected. Remove its password first.")
    with explain_damage(DAMAGED_PDF):
        if not pdf.is_pdf or len(pdf) == 0:
            raise AppError("The PDF file is damaged or has no pages.")
    return pdf


class PdfFile:
    """Reads page text, comments, form fields, bookmarks and link addresses.

    For page text, parts holds one rectangle per character (None for line ends).
    """

    def __init__(self, data):
        self.pdf = open_pdf(data)
        self.blocks, self.warnings = [], []
        unread, has_pictures = [], False
        with explain_damage(DAMAGED_PDF):
            self._show_hidden_layers()
            for page in self.pdf:
                text = self._read_page(page)
                has_pictures = has_pictures or bool(page.get_images())
                if not text.strip():
                    if page.get_images() or page.get_drawings():
                        unread.append(page.number + 1)
                elif text.count("\ufffd") > len(text) / 10:
                    unread.append(page.number + 1)
            for _, title, _ in self.pdf.get_toc():
                self.blocks.append(Block(title, "Bookmark"))
            has_attachments = self.pdf.embfile_count() > 0

        if unread:
            pages = ", ".join(map(str, unread))
            self.warnings.append(f"No readable text, so not checked: page {pages}. It may be a scanned picture.")
        if has_pictures:
            self.warnings.append("Text inside pictures was not checked.")
        if has_attachments:
            self.warnings.append("Other files attached to this PDF were not checked.")

    def _show_hidden_layers(self):
        """Text on a switched-off layer is still in the file, so switch all on."""
        self.layer_settings = {}
        catalog = self.pdf.pdf_catalog()
        for key, shown in (("OCProperties/D/OFF", "[]"), ("OCProperties/D/BaseState", "/ON")):
            kind, value = self.pdf.xref_get_key(catalog, key)
            if kind != "null":
                self.layer_settings[key] = value
                self.pdf.xref_set_key(catalog, key, shown)

    def restore_hidden_layers(self):
        for key, value in self.layer_settings.items():
            self.pdf.xref_set_key(self.pdf.pdf_catalog(), key, value)

    def _read_page(self, page):
        rotation = page.rotation
        page.set_rotation(0)  # so that text positions and redaction boxes agree
        characters = read_characters(page)
        page.set_rotation(rotation)

        source = f"Page {page.number + 1}"
        text = "".join(c for c, _ in characters)
        boxes = [box for _, box in characters]
        self.blocks.append(Block(text, source, show_line=True, parts=boxes, owner=page.number,
                                 passwords=password_tables.on_page(text, boxes)))
        for note in page.annots() or []:
            for value in (note.info.get("content"), note.info.get("subject"), note.info.get("title")):
                if value and value not in text:
                    self.blocks.append(Block(value, f"{source}, comment"))
        for box in page.widgets() or []:
            if isinstance(box.field_value, str) and box.field_value and box.field_value not in text:
                self.blocks.append(Block(box.field_value, f"{source}, form field"))
        for link in page.get_links():
            if link.get("uri"):
                self.blocks.append(Block(unquote(link["uri"]), f"{source}, link address"))
        return text


def read_characters(page):
    """Return (character, rectangle) pairs in reading order."""
    characters = []
    content = page.get_text("rawdict", flags=TEXT_FLAGS, clip=pymupdf.INFINITE_RECT())
    for block in content["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for c in span["chars"]:
                    box = pymupdf.Rect(c["bbox"])
                    characters += [(letter, box) for letter in c["c"]]
            characters.append(("\n", None))
    return characters


KINDS = {".txt": TextFile, ".docx": WordFile, ".pdf": PdfFile}
