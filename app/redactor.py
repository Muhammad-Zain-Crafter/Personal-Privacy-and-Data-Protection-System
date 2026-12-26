"""Removes selected findings from a copy of a file.

The text itself is deleted, not covered. A file often holds the same value more
than once, for example as visible text and again in a link address, so every
copy of a selected value is removed. The finished copy is then opened and
checked again, and it is saved only if none of the selected values are left.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import pymupdf
from lxml import etree

from app.detector import INVISIBLE, LOOKALIKES, REDACTED, DataType
from app.errors import AppError, explain_damage
from app.extractor import PdfFile, TextFile, WordFile, local_name, open_document
from app.safe_save import save_new_file, tagged_name
from app.scanner import find_in_blocks


@dataclass(frozen=True)
class RedactionResult:
    path: Path
    removed: int  # places removed, including extra copies of a selected value


def redact_file(path, selected, folder=None):
    """Save a copy of the file without the selected findings from scan_file."""
    path = Path(path)
    if not selected:
        raise AppError("Select at least one finding to redact.")

    document = open_document(path)
    if not set(selected) <= set(find_in_blocks(document.blocks)):
        raise AppError("The file has changed since it was scanned. Please scan it again.")

    keys = {value_key(f) for f in selected}
    copies = _copies_pattern(document.blocks, keys)
    spans = _find_spans(document.blocks, keys, copies)
    with explain_damage("The file is damaged, so a redacted copy could not be made."):
        data = _REDACT[type(document)](document, spans, copies)

    _check(path, data, keys, copies)
    new_path = save_new_file(folder or path.parent, tagged_name(path, "redacted"), data)
    return RedactionResult(new_path, sum(map(len, spans.values())))


def _check(path, data, keys, copies):
    """Open the finished copy and make sure the selected values are gone."""
    document = open_document(path, data)
    left = _find_spans(document.blocks, keys, copies)
    if isinstance(document, WordFile):
        left = left or _clean_xml(document, copies)
    elif isinstance(document, PdfFile):
        with explain_damage("The redacted copy could not be checked, so it was not saved."):
            left = left or _clean_pdf_strings(document.pdf, copies)
    if left:
        raise AppError("Some selected data could not be removed from this file, so no copy was saved.")


# --- Which text to remove ---------------------------------------------------


def value_key(finding):
    """Equal for two ways of writing one value: 0300-1234567 and +923001234567."""
    value = INVISIBLE.sub("", finding.value.translate(LOOKALIKES))
    if finding.type is DataType.PASSWORD:
        return finding.type, value.strip("\"'").rstrip(".,;")
    if finding.type is DataType.EMAIL:
        return finding.type, value.lower()
    value = "".join(c for c in value if c.isalnum()).upper()
    return finding.type, value[-10:] if finding.type is DataType.PHONE else value


def _copies_pattern(blocks, keys):
    """Matches the selected values anywhere, even where no rule detects them.

    An example is a password repeated later without its label. Short or plain
    passwords such as "1234" or "sunday" are left out, because removing every
    such word would damage the rest of the document.
    """
    values = set()
    for finding in find_in_blocks(blocks):
        if value_key(finding) not in keys:
            continue
        if finding.type is DataType.PASSWORD:
            for word in [value_key(finding)[1], *re.split(r"[ \t]+/[ \t]+", value_key(finding)[1])]:
                if len(word) >= 6 and not word.isalpha():
                    values.add(word)
        else:
            values.add(finding.value)
    if not values:
        return re.compile(r"(?!)")  # matches nothing
    longest_first = sorted(values, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(map(re.escape, longest_first)), re.IGNORECASE)


def _find_spans(blocks, keys, copies):
    """Return {block number: [(start, end), ...]} with overlaps joined."""
    spans = {}
    for finding in find_in_blocks(blocks):
        if value_key(finding) in keys:
            spans.setdefault(finding.block, []).append((finding.start, finding.end))
    for number, block in enumerate(blocks):
        for match in copies.finditer(block.text):
            spans.setdefault(number, []).append(match.span())
    return {number: _join(found) for number, found in spans.items()}


def _join(spans):
    joined = []
    for start, end in sorted(spans):
        if joined and start < joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return joined


def _replace(text, spans):
    for start, end in reversed(spans):
        text = text[:start] + REDACTED + text[end:]
    return text


# --- TXT --------------------------------------------------------------------


def _redact_text(document, spans, copies):
    return _replace(document.text, spans.get(0, [])).encode(document.encoding)


# --- DOCX -------------------------------------------------------------------

# python-docx changes what "text" means on some elements; this is the plain XML text.
RAW_TEXT = etree._Element.text


def _redact_word(document, spans, copies):
    edits = {}  # (element, attribute) -> [(start, end, starts here), ...]
    for number, found in spans.items():
        block = document.blocks[number]
        if block.owner is not None:
            block.owner._target = "about:blank"  # a link address
            continue
        for start, end in found:
            for part_start, part_end, element, attribute in block.parts:
                if part_start < end and start < part_end:
                    edits.setdefault((element, attribute), []).append((
                        max(start, part_start) - part_start,
                        min(end, part_end) - part_start,
                        start >= part_start,
                    ))
    for (element, attribute), found in edits.items():
        _edit_element(element, attribute, found)

    _clean_xml(document, copies)

    # The preview picture of the first page would still show the old text.
    document.drop_links(document.package, "/metadata/thumbnail")
    return document.to_bytes()


def _edit_element(element, attribute, found):
    text = element.get(attribute) if attribute else element.text
    if not attribute and local_name(element) not in ("t", "delText", "instrText", "delInstrText"):
        element.getparent().remove(element)  # a tab, line break or special dash
        return
    # A value split over several pieces gets one marker, in its first piece.
    for start, end, starts_here in sorted(found, reverse=True):
        text = text[:start] + (REDACTED if starts_here else "") + text[end:]
    if attribute:
        element.set(attribute, text)
    else:
        element.text = text
        element.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _clean_xml(document, copies):
    """Remove copies kept in places Word does not show. Returns how many."""
    count = 0
    for root in document.roots.values():
        for repeat in [e for e in root.iter() if local_name(e) == "Fallback"]:
            repeat.getparent().remove(repeat)
        for element in root.iter():
            text = RAW_TEXT.__get__(element)
            if text:
                new_text, n = copies.subn(REDACTED, text)
                if n:
                    RAW_TEXT.__set__(element, new_text)
                    count += n
            for name, value in element.attrib.items():
                new_value, n = copies.subn("REDACTED", value)
                if n:
                    element.set(name, new_value)
                    count += n
    return count


# --- PDF --------------------------------------------------------------------


def _redact_pdf(document, spans, copies):
    pdf = document.pdf
    for number, found in spans.items():
        block = document.blocks[number]
        if block.parts:
            boxes = [[box for box in block.parts[start:end] if box] for start, end in found]
            _redact_page(pdf[block.owner], boxes)
    for page in pdf:
        _remove_extras(page, document, spans)
        if pdf.xref_get_key(page.xref, "Thumb")[0] != "null":
            pdf.xref_set_key(page.xref, "Thumb", "null")  # preview picture
    _clean_pdf_strings(pdf, copies)
    if copies.search(pdf.get_xml_metadata()):
        pdf.del_xml_metadata()
    document.restore_hidden_layers()
    # A full rewrite, so that no earlier version of the text stays in the file.
    return pdf.tobytes(garbage=4, deflate=True)


def _redact_page(page, findings):
    rotation = page.rotation
    page.set_rotation(0)

    # Filled-in fields and text boxes are drawn over the page, so remove them whole.
    centres = [(b.tl + b.br) / 2 for boxes in findings for b in boxes]
    for field in list(page.widgets() or []):
        if any(c in field.rect for c in centres):
            page.delete_widget(field)
    for note in list(page.annots(types=[pymupdf.PDF_ANNOT_FREE_TEXT, pymupdf.PDF_ANNOT_STAMP]) or []):
        if any(c in note.rect for c in centres):
            page.delete_annot(note)

    # First delete the characters. Only a strip through their middle is marked,
    # because a full-size box could touch and delete the lines above and below.
    strips = [strip for boxes in findings for strip in _join_straight_text(boxes)]
    for strip in strips:
        left, right, height = strip[0], strip[-1], strip[0].height
        page.add_redact_annot(pymupdf.Rect(
            left.x0 + left.width / 4, left.y0 + height / 4,
            right.x1 - right.width / 4, left.y1 - height / 4,
        ), fill=False)
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )

    # Then draw the black boxes and erase any picture behind them, such as the
    # scan under a page whose text was added by another program.
    for strip in strips:
        page.add_redact_annot(pymupdf.Rect(strip[0]) | strip[-1], fill=(0, 0, 0))
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
        text=pymupdf.PDF_REDACT_TEXT_NONE,
    )
    page.set_rotation(rotation)


def _join_straight_text(boxes):
    """Group neighbouring characters on one horizontal line.

    One mark per group is much faster than one per character. Slanted or
    vertical text stays in single characters, so nothing beside it is touched.
    """
    strips = []
    for box in boxes:
        last = strips[-1][-1] if strips else None
        if (
            last
            and abs(box.y0 - last.y0) + abs(box.y1 - last.y1) < last.height / 20
            and last.x0 <= box.x0 <= last.x1 + last.height
        ):
            strips[-1].append(box)
        else:
            strips.append([box])
    return strips


def _remove_extras(page, document, spans):
    """Delete comments, form fields and links that hold a selected value."""
    source = f"Page {page.number + 1}, "
    texts = {
        document.blocks[number].text
        for number in spans
        if document.blocks[number].source.startswith(source)
    }
    if not texts:
        return
    for note in list(page.annots() or []):
        if texts & {note.info.get("content"), note.info.get("subject"), note.info.get("title")}:
            page.delete_annot(note)
    for field in list(page.widgets() or []):
        if field.field_value in texts:
            page.delete_widget(field)
    for link in page.get_links():
        if link.get("uri") and unquote(link["uri"]) in texts:
            page.delete_link(link)


def _clean_pdf_strings(pdf, copies):
    """Remove copies from bookmarks, titles, form data and similar. Returns how many."""
    count = 0
    for xref in [*range(1, pdf.xref_length()), -1]:
        for key in pdf.xref_get_keys(xref):
            kind, value = pdf.xref_get_key(xref, key)
            if kind == "string" and copies.search(value):
                pdf.xref_set_key(xref, key, pymupdf.get_pdf_str(copies.sub(REDACTED, value)))
                count += 1
    return count


_REDACT = {TextFile: _redact_text, WordFile: _redact_word, PdfFile: _redact_pdf}
