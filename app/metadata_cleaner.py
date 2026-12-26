"""Shows and strips metadata from DOCX, PDF, JPG and PNG files.

Each file type has one function that returns both the metadata it found and a
copy without it. Showing and cleaning therefore always agree. The finished copy
is checked again, and it is saved only if no metadata is left.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from app.errors import AppError, explain_damage
from app.extractor import DAMAGED_PDF, WordPackage, local_name, open_pdf, read_file
from app.picture_metadata import MetadataItem, check_same_picture, split_picture
from app.safe_save import save_new_file, tagged_name


@dataclass(frozen=True)
class Metadata:
    items: list
    warnings: list  # what was not checked; always show these to the user


@dataclass(frozen=True)
class CleanResult:
    path: Path
    removed: int
    warnings: list


def read_metadata(path):
    items, _, warnings = _split(path, read_file(path))
    return Metadata(items, warnings)


def clean_metadata(path, folder=None):
    """Save a copy of the file without its metadata."""
    path = Path(path)
    data = read_file(path)
    items, cleaned, warnings = _split(path, data)
    if path.suffix.lower() in PICTURE_TYPES:
        check_same_picture(data, cleaned)
    left, _, _ = _split(path, cleaned)
    if left:
        raise AppError("Some metadata could not be removed from this file, so no copy was saved.")
    new_path = save_new_file(folder or path.parent, tagged_name(path, "cleaned"), cleaned)
    return CleanResult(new_path, len(items), warnings)


def _split(path, data):
    """Return (metadata items, the file without them, warnings)."""
    split = SPLITTERS.get(Path(path).suffix.lower())
    if split is None:
        raise AppError("Metadata can be cleaned in DOCX, PDF, JPG and PNG files only.")
    return split(data)


def _split_picture_file(data):
    return *split_picture(data), []


def _clean_inner_picture(data, name):
    """Clean a photo stored inside a document. Returns (items, cleaned data)."""
    items, cleaned = split_picture(data)
    if items:
        check_same_picture(data, cleaned)
    return [MetadataItem(f"{name}: {item.name}", item.value) for item in items], cleaned


INNER_PICTURE_WARNING = "A picture inside this file could not be checked for metadata."


# --- DOCX ---------------------------------------------------------------------

WORD_NAMES = {
    "creator": "Author", "lastModifiedBy": "Last changed by", "created": "Date created",
    "modified": "Date changed", "lastPrinted": "Date printed", "description": "Comments",
    "revision": "Number of saves", "contentStatus": "Status", "Application": "Program",
    "AppVersion": "Program version", "TotalTime": "Editing time (minutes)",
}
# Removed as well, but too technical to be worth showing.
WORD_NOT_SHOWN = {
    "DocSecurity", "ScaleCrop", "HeadingPairs", "TitlesOfParts", "LinksUpToDate", "SharedDoc",
    "HyperlinksChanged", "Pages", "Words", "Characters", "CharactersWithSpaces", "Lines", "Paragraphs",
}
# Links to parts that hold only metadata.
WORD_METADATA_LINKS = (
    "/metadata/core-properties", "/extended-properties", "/custom-properties", "/metadata/thumbnail",
    "/digital-signature/origin",  # no longer valid once the file changes
)
# Links from the document itself, with the element that uses each one.
WORD_DOCUMENT_LINKS = {
    "/attachedTemplate": ("attachedTemplate", "Template location"),
    "/mailMergeSource": ("mailMerge", "Mail merge source"),
    "/mailMergeHeaderSource": ("mailMerge", "Mail merge source"),
    "/printerSettings": ("printerSettings", "Printer settings"),
}
NOBODY = "Author"  # the neutral name that Word itself uses for removed names


def _split_word(data):
    package = WordPackage(data)
    items, warnings = [], []
    _clean_word_properties(package, items)
    for part, root in list(package.roots.items()):
        _clean_word_links(package, part, root, items)
    _clean_word_people(package, items)
    _clean_word_leftovers(package, items)

    pictures = [p for p in package.package.iter_parts() if p.content_type.startswith("image/")]
    for number, part in enumerate(pictures, 1):
        try:
            found, part._blob = _clean_inner_picture(part.blob, f"Picture {number}")
            items += found
        except AppError:
            warnings.append(INNER_PICTURE_WARNING)
    if any(str(p.partname).startswith("/word/embeddings/") for p in package.package.iter_parts()):
        warnings.append("Other files embedded in this document were not checked for metadata.")
    return items, package.to_bytes(), list(dict.fromkeys(warnings))


def _clean_word_properties(package, items):
    """Author, company, dates and similar, plus a preview of the first page."""
    for link in list(package.package.rels.values()):
        if link.is_external or not link.reltype.endswith(WORD_METADATA_LINKS):
            continue
        root = package.roots.get(link.target_part)
        if link.reltype.endswith("/thumbnail"):
            items.append(MetadataItem("Preview picture", "A small copy of the first page"))
        elif link.reltype.endswith("/origin"):
            items.append(MetadataItem("Digital signature", "Names the person who signed"))
        elif root is not None:
            for element in root:
                value = " ".join("".join(element.itertext()).split())
                name = local_name(element)
                if name == "property":  # added by the user or their company
                    name = element.get("name", name)
                if value and name not in WORD_NOT_SHOWN:
                    items.append(MetadataItem(WORD_NAMES.get(name, name[:1].upper() + name[1:]), value[:200]))
    package.drop_links(package.package, *WORD_METADATA_LINKS)


def _clean_word_links(package, part, root, items):
    for ending, (tag, name) in WORD_DOCUMENT_LINKS.items():
        for link in part.rels.values():
            if link.reltype.endswith(ending):
                items.append(MetadataItem(name, link.target_ref))
                _remove_elements(root, tag)
        package.drop_links(part, ending)

    for link in list(part.rels.values()):
        if not link.is_external and link.reltype.endswith("/customXml"):
            data = package.roots.get(link.target_part)
            # The list of book sources is part of the user's work, so it stays.
            if data is None or not str(data.tag).endswith("/bibliography}Sources"):
                items.append(MetadataItem("Custom data", f"{len(link.target_part.blob):,} bytes"))
                del part.rels[link.rId]


def _clean_word_people(package, items):
    """Names and dates stored with comments and tracked changes."""
    names, dates = set(), 0
    for part, root in package.roots.items():
        for link in part.rels.values():
            if link.reltype.endswith("/people") and link.target_part in package.roots:
                for person in package.roots[link.target_part].iter():
                    names.update(v for k, v in person.attrib.items() if k.endswith("}author"))
        package.drop_links(part, "/people")
        for element in root.iter():
            for key, value in list(element.attrib.items()):
                name = key.rpartition("}")[2]
                if name == "author" and value != NOBODY:
                    names.add(value)
                    element.set(key, NOBODY)
                elif name == "initials" and value != NOBODY[0]:
                    element.set(key, NOBODY[0])
                elif name in ("date", "dateUtc"):
                    dates += 1
                    del element.attrib[key]
    items += [MetadataItem("Reviewer", name or "(no name)") for name in sorted(names - {NOBODY})]
    if dates:
        items.append(MetadataItem("Dates of comments and changes", f"{dates} found"))


def _clean_word_leftovers(package, items):
    """Editing numbers that can show two files came from the same document."""
    numbers = 0
    for root in package.roots.values():
        numbers += _remove_elements(root, "rsids") + _remove_elements(root, "rsid")
        # These tie text on the page to the properties. Word would empty that text.
        _remove_elements(root, "dataBinding")
        for variable in [e for e in root.iter() if local_name(e) == "docVar"]:
            values = {k.rpartition("}")[2]: v for k, v in variable.attrib.items()}
            items.append(MetadataItem(values.get("name", "Variable"), values.get("val", "")[:200]))
        _remove_elements(root, "docVars")
        for element in root.iter():
            for key in [k for k in element.attrib if k.rpartition("}")[2].startswith("rsid")]:
                del element.attrib[key]
                numbers += 1
    if numbers:
        items.append(MetadataItem("Editing history numbers", f"{numbers} found"))


def _remove_elements(root, tag):
    found = [e for e in root.iter() if local_name(e) == tag]
    for element in found:
        if element.getparent() is not None:
            element.getparent().remove(element)
    return len(found)


# --- PDF ----------------------------------------------------------------------

PDF_NAMES = {
    "Creator": "Program", "Producer": "PDF maker", "CreationDate": "Date created", "ModDate": "Date changed",
}
PDF_HIDDEN = {  # keys that may appear on any object in the file
    "Metadata": "XMP data", "PieceInfo": "Private program data", "LastModified": "Date changed",
    "Thumb": "Preview picture",
}


def _split_pdf(data):
    pdf = open_pdf(data)
    items, warnings = [], []
    with explain_damage(DAMAGED_PDF):
        _clean_pdf_properties(pdf, items)
        _clean_pdf_comments(pdf, items)
        _clean_pdf_objects(pdf, items, warnings)
        if pdf.embfile_count():
            warnings.append("Other files attached to this PDF were not checked for metadata.")
        if pdf.get_sigflags() > 0:
            warnings.append("This PDF is digitally signed. The signature is not valid in a cleaned copy.")
        # A full rewrite, so that no earlier version stays in the file.
        return items, pdf.tobytes(garbage=4, deflate=True), list(dict.fromkeys(warnings))


def _clean_pdf_properties(pdf, items):
    kind, value = pdf.xref_get_key(-1, "Info")
    if kind == "xref":
        info = int(value.split()[0])
        for key in pdf.xref_get_keys(info):
            text = pdf.xref_get_key(info, key)[1].strip()
            if text and key != "Trapped":
                items.append(MetadataItem(PDF_NAMES.get(key, key), _pdf_date(text)[:200]))
    if kind != "null":
        pdf.xref_set_key(-1, "Info", "null")


def _pdf_date(text):
    match = re.match(r"D:(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)", text)
    return "{}-{}-{} {}:{}".format(*match.groups()) if match else text


def _clean_pdf_comments(pdf, items):
    names, dates = set(), 0
    for page in pdf:
        for xref in [note.xref for note in page.annots() or []]:
            for key in ("T", "M", "CreationDate"):
                kind, value = pdf.xref_get_key(xref, key)
                if kind == "null":
                    continue
                if key == "T":
                    names.add(value)
                else:
                    dates += 1
                pdf.xref_set_key(xref, key, "null")
    items += [MetadataItem("Reviewer", name) for name in sorted(names) if name]
    if dates:
        items.append(MetadataItem("Dates of comments", f"{dates} found"))


def _clean_pdf_objects(pdf, items, warnings):
    pictures = 0
    for xref in range(1, pdf.xref_length()):
        for key in pdf.xref_get_keys(xref):
            if key in PDF_HIDDEN and pdf.xref_get_key(xref, key)[0] != "null":
                items.append(MetadataItem(PDF_HIDDEN[key], "Stored in the file"))
                pdf.xref_set_key(xref, key, "null")
        # Photos are stored as complete JPG files, including their GPS location.
        old_filter = pdf.xref_get_key(xref, "Filter")[1]
        if old_filter.strip("[] ") == "/DCTDecode":
            pictures += 1
            try:
                found, cleaned = _clean_inner_picture(pdf.xref_stream_raw(xref), f"Picture {pictures}")
            except AppError:
                warnings.append(INNER_PICTURE_WARNING)
                continue
            if found:
                items += found
                pdf.update_stream(xref, cleaned, compress=False)
                pdf.xref_set_key(xref, "Filter", old_filter)  # update_stream removes it
        elif "DCTDecode" in old_filter or "JPXDecode" in old_filter:  # rarer ways to store photos
            warnings.append(INNER_PICTURE_WARNING)


PICTURE_TYPES = (".jpg", ".jpeg", ".png")
SPLITTERS = {".docx": _split_word, ".pdf": _split_pdf, **dict.fromkeys(PICTURE_TYPES, _split_picture_file)}
