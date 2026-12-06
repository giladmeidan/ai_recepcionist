"""Builders for the hostile and odd files of T206's parsing tests: made in memory, so no
binary fixture is committed for a refusal. The readable Hebrew fixtures are in
`fixtures/documents/` (made by `make_fixtures.py` there)."""

import io
import zipfile

from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)

WORDS = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima "


def prose(characters: int) -> str:
    """Latin text of exactly this many characters, with spaces and no line break."""
    text = (WORDS * (characters // len(WORDS) + 1))[:characters]
    return text.rstrip() + "x" * (characters - len(text.rstrip()))


def pdf_with_text(pages: list[str]) -> bytes:
    """A PDF whose page n shows pages[n-1] in Helvetica ("" is a blank page)."""
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    for text in pages:
        page = writer.add_blank_page(width=595, height=842)
        stream = DecodedStreamObject()
        shown = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream.set_data(f"BT /F1 12 Tf 40 780 Td ({shown}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
    return _written(writer)


def scanned_pdf(page_count: int) -> bytes:
    """Pages that hold only a picture, as a scanner makes them: no text layer."""
    writer = PdfWriter()
    for _ in range(page_count):
        page = writer.add_blank_page(width=595, height=842)
        stream = DecodedStreamObject()
        stream.set_data(b"q 595 0 0 842 0 0 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q")
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/ProcSet"): ArrayObject([NameObject("/ImageB")])}
        )
        page[NameObject("/Rotate")] = NumberObject(0)
    return _written(writer)


def locked_pdf(pages: list[str], password: str) -> bytes:
    writer = PdfWriter(clone_from=io.BytesIO(pdf_with_text(pages)))
    writer.encrypt(user_password=password, owner_password="owner-pw")
    return _written(writer)


def _written(writer: PdfWriter) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


_CONTENT_TYPES = (
    '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
    '2006/content-types"><Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
    'relationships+xml"/><Override PartName="/word/document.xml" ContentType="'
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"'
    "/></Types>"
)
_RELS = (
    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
    'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
    'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
_BODY = (
    '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
    'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
)


def zip_of(entries: dict[str, bytes | str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return out.getvalue()


def docx_zip(body: str, extra: dict[str, bytes | str] | None = None) -> bytes:
    """A zip that holds the parts of a Word file, with this WordprocessingML body."""
    return zip_of(
        {
            "[Content_Types].xml": _CONTENT_TYPES,
            "_rels/.rels": _RELS,
            "word/document.xml": _BODY.format(body=body),
            **(extra or {}),
        }
    )


def xlsx_zip() -> bytes:
    return zip_of({"[Content_Types].xml": _CONTENT_TYPES, "xl/workbook.xml": "<x/>"})


JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 64
HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64
OLE_DOC = bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 512
EXE = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00" + bytes(range(256)) * 4
