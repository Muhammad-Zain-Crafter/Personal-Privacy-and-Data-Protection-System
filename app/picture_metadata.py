"""Finds and removes metadata in JPG and PNG pictures.

The picture itself is not compressed again, so no quality is lost: the file is
split into its sections and only those needed to show the picture are kept.
"""

import hashlib
import io
import re
import struct
import zlib
from dataclasses import dataclass, field

from PIL import ExifTags, Image

from app.errors import AppError

ORIENTATION = 0x0112
EXIF_HEADER = b"Exif\0\0"
JPEG_START = b"\xff\xd8"
PNG_START = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class MetadataItem:
    name: str
    value: str = field(repr=False)  # may be private: show it, but never log it


def split_picture(data):
    """Return (metadata items, the same picture without them)."""
    try:
        if data.startswith(JPEG_START):
            return _split_jpeg(data)
        if data.startswith(PNG_START):
            return _split_png(data)
    except (struct.error, IndexError):
        pass
    raise AppError("The picture is damaged or not a real JPG or PNG file.")


def check_same_picture(before, after):
    """Make sure that cleaning changed nothing you can see."""
    if _fingerprint(before) != _fingerprint(after):
        raise AppError("The picture could not be cleaned safely, so no copy was saved.")


def _fingerprint(data):
    try:
        with Image.open(io.BytesIO(data)) as picture:
            turned = picture.getexif().get(ORIENTATION, 1)
            return picture.size, picture.mode, turned, hashlib.sha256(picture.tobytes()).digest()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise AppError("The picture is damaged or too large to open.") from None


# --- JPG ----------------------------------------------------------------------

JPEG_NAMES = [  # how each kind of extra section starts
    (b"http://ns.adobe.com/", "XMP data"),
    (b"Photoshop 3.0", "Photoshop and caption data (IPTC)"),
    (b"MPF\0", "Extra embedded pictures"),
]


def _split_jpeg(data):
    kept, items, orientation = [JPEG_START], [], 1
    position = 2
    while True:
        while data[position] == 0xFF and data[position + 1] == 0xFF:  # filler
            position += 1
        if data[position] != 0xFF:
            raise IndexError
        marker = data[position + 1]
        if marker == 0xD9:  # end of the picture
            break
        length = struct.unpack(">H", data[position + 2:position + 4])[0]
        end = position + 2 + length
        body = data[position + 4:end]
        if length < 2 or len(body) != length - 2:
            raise IndexError

        if marker == 0xFE:
            items.append(MetadataItem("Comment", _readable(body)))
        elif marker == 0xE1 and body.startswith(EXIF_HEADER):
            found, turned = _read_exif(body[len(EXIF_HEADER):])
            items += found
            orientation = turned if orientation == 1 else orientation
        elif marker == 0xE0 and body.startswith(b"JFIF\0"):
            if any(body[12:14]):
                items.append(MetadataItem("Preview picture", _size(body)))
            kept.append(b"\xff\xe0\x00\x10" + body[:12] + b"\0\0")
        elif 0xE0 <= marker <= 0xEF and not (
            marker == 0xEE and body.startswith(b"Adobe")  # needed for correct colours
            or marker == 0xE2 and body.startswith(b"ICC_PROFILE\0")
        ):
            name = next((n for start, n in JPEG_NAMES if body.startswith(start)), "Other hidden data")
            items.append(MetadataItem(name, _size(body)))
        else:
            kept.append(data[position:end])

        if marker == 0xDA:  # the picture data runs until the next real marker
            following = re.compile(rb"\xff+[^\x00\xff\xd0-\xd7]").search(data, end)
            if following is None:
                raise IndexError
            kept.append(data[end:following.start()])
            end = following.start()
        position = end

    kept.append(b"\xff\xd9")
    extra = data[position + 2:]
    if extra.strip(b"\0"):  # phones hide video clips and depth maps here
        items.append(MetadataItem("Extra data after the picture", _size(extra)))
    if orientation != 1:
        exif = EXIF_HEADER + _orientation_only(orientation)
        # After the JFIF section, which must come first.
        place = 2 if len(kept) > 1 and kept[1].startswith(b"\xff\xe0") else 1
        kept.insert(place, b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif)
    return items, b"".join(kept)


# --- PNG ----------------------------------------------------------------------

PNG_NEEDED = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS",
    b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"cICP", b"sBIT", b"bKGD", b"pHYs",  # colours and size
    b"acTL", b"fcTL", b"fdAT",  # animation
}


def _split_png(data):
    kept, items, orientation = [PNG_START], [], 1
    position = len(PNG_START)
    kind = None
    while kind != b"IEND":
        length, kind = struct.unpack(">I4s", data[position:position + 8])
        end = position + 12 + length
        body = data[position + 8:end - 4]
        if end > len(data):
            raise IndexError
        if kind in PNG_NEEDED:
            kept.append(data[position:end])
        elif kind in (b"tEXt", b"zTXt", b"iTXt"):
            items.append(_read_png_text(kind, body))
        elif kind == b"eXIf":
            found, orientation = _read_exif(body)
            items += found
        elif kind == b"tIME" and length == 7:
            items.append(MetadataItem("Last changed", "%04d-%02d-%02d %02d:%02d:%02d" % struct.unpack(">H5B", body)))
        else:
            items.append(MetadataItem("Other hidden data", _size(body)))
        position = end
    if data[position:].strip(b"\0"):
        items.append(MetadataItem("Extra data after the picture", _size(data[position:])))
    if orientation != 1:
        body = b"eXIf" + _orientation_only(orientation)
        kept.insert(2, struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body)))
    return items, b"".join(kept)


def _read_png_text(kind, body):
    name, _, rest = body.partition(b"\0")
    name = _readable(name) or "Text"
    if name.startswith("XML:com.adobe.xmp"):
        return MetadataItem("XMP data", _size(rest))
    compressed = kind == b"zTXt" or (kind == b"iTXt" and rest[:1] == b"\1")
    if kind == b"zTXt":
        rest = rest[1:]
    elif kind == b"iTXt":
        rest = rest[2:].split(b"\0", 2)[-1]  # skip the language and translated name
    if compressed:
        try:
            rest = zlib.decompressobj().decompress(rest, 10_000)  # enough to show
        except zlib.error:
            return MetadataItem(name, _size(rest))
    return MetadataItem(name, _readable(rest))


# --- EXIF: the details cameras and phones store ----------------------------------

EXIF_NAMES = {
    "Artist": "Author", "Make": "Camera maker", "Model": "Camera model", "DateTime": "Date changed",
    "DateTimeOriginal": "Date taken", "DateTimeDigitized": "Date digitised",
    "ImageDescription": "Description", "XPAuthor": "Author (Windows)", "XPTitle": "Title (Windows)",
    "XPComment": "Comment (Windows)", "XPKeywords": "Keywords (Windows)", "XPSubject": "Subject (Windows)",
    "BodySerialNumber": "Camera serial number", "CameraOwnerName": "Camera owner",
    "UserComment": "Comment", "MakerNote": "Camera maker data",
}


def _orientation_only(orientation):
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    return exif.tobytes().removeprefix(EXIF_HEADER)


def _read_exif(body):
    """Return (metadata items, orientation). Orientation alone is not private."""
    try:
        exif = Image.Exif()
        exif.load(EXIF_HEADER + body)
        orientation = exif.get(ORIENTATION, 1)
        if orientation not in range(1, 9):
            orientation = 1
        if body == _orientation_only(orientation):
            return [], orientation

        details = exif.get_ifd(ExifTags.IFD.Exif)
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        preview = exif.get_ifd(ExifTags.IFD.IFD1)
        links = {ORIENTATION, *map(int, ExifTags.IFD)}
        items = [
            _exif_item(ExifTags.TAGS, tag, value)
            for tag, value in [*exif.items(), *details.items()]
            if tag not in links or tag == ExifTags.IFD.MakerNote
        ]
        items += _read_gps(gps)
        if preview:
            items.append(MetadataItem("Preview picture", "A small copy of the picture"))
        return items or [MetadataItem("EXIF data", _size(body))], orientation
    except Exception:  # damaged EXIF fails in many ways; it is removed all the same
        return [MetadataItem("EXIF data", _size(body))], 1


def _exif_item(names, tag, value):
    name = names.get(tag, f"Tag {tag}")
    if isinstance(value, bytes):
        if name.startswith("XP"):
            value = value.decode("utf-16-le", "replace")
        elif name == "UserComment":
            value = value[8:]  # the first 8 bytes name the character set
        elif name == "MakerNote":
            value = _size(value)
    return MetadataItem(EXIF_NAMES.get(name, name), _readable(value))


def _read_gps(gps):
    items = []
    try:
        latitude, longitude = (
            sum(float(part) / 60 ** n for n, part in enumerate(gps[tag])) * (-1 if gps.get(tag - 1) in ("S", "W") else 1)
            for tag in (2, 4)
        )
        items.append(MetadataItem("GPS location", f"{latitude:.5f}, {longitude:.5f}"))
        gps = {tag: value for tag, value in gps.items() if tag not in (1, 2, 3, 4)}
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass  # incomplete position: show the separate values instead
    return items + [_exif_item(ExifTags.GPSTAGS, tag, value) for tag, value in gps.items()]


def _readable(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = "".join(c if c.isprintable() else " " for c in str(value)).strip()
    return text if len(text) <= 200 else text[:200] + "..."


def _size(data):
    return f"{len(data):,} bytes"
