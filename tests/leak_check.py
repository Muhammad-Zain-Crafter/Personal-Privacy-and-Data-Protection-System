"""Searches everything stored in a file, without using the app's own reader."""

import io
import zipfile

import pymupdf
from docx.oxml import parse_xml


def everything_in(path):
    """All text stored anywhere in a file, including places not shown."""
    data = path.read_bytes()
    if path.suffix == ".docx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            raw = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
        joined = "\n".join("".join(e.itertext()) for e in _xml_roots(data))
        return raw + joined
    if path.suffix == ".pdf":
        with pymupdf.open(path) as pdf:
            found = [data.decode("latin-1"), pdf.get_xml_metadata(), str(pdf.metadata), str(pdf.get_toc())]
            for xref in range(1, pdf.xref_length()):
                found.append(pdf.xref_object(xref))
                found += [pdf.xref_get_key(xref, key)[1] for key in pdf.xref_get_keys(xref)]
                if pdf.xref_is_stream(xref):
                    found.append(pdf.xref_stream(xref).decode("latin-1"))
            found += [page.get_text(clip=pymupdf.INFINITE_RECT(), flags=0) for page in pdf]
            return "\n".join(found)
    return data.decode("utf-8")


def _xml_roots(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return [parse_xml(z.read(n)) for n in z.namelist() if n.endswith((".xml", ".rels"))]


def hex_of(value):
    return value.encode("latin-1").hex()


def assert_gone(path, *values):
    content = everything_in(path)
    for value in values:
        assert value not in content
        assert hex_of(value) not in content.lower()
