"""Reading an uploaded document's text, by type, in reading order, page by page (T206
step 1, KA-3). Pure: bytes in, a `ParsedDocument` out or a `DocumentRefused` with a
code.

The type is read from the bytes, never from a name or the browser's word. Text from a
file is data, never instructions (invariant 9): it is cleaned of control and invisible
marks here, and everything after this treats it as quoted material."""

import asyncio
import concurrent.futures
import csv
import io
import re
import threading
import unicodedata
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import docx
import pypdf
from bidi import get_display  # type: ignore[import-untyped]  # no stubs
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTTextContainer
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage

from aibos_api.modules.sources.limits import (
    MAX_BYTES,
    MAX_CHARACTERS,
    MAX_DOCX_PARTS,
    MAX_DOCX_UNPACKED_BYTES,
    MAX_NAME_CHARACTERS,
    MAX_PDF_PAGES,
    MIN_LETTERS_PER_PAGE,
    PARSE_TIMEOUT_SECONDS,
    PARSE_WORKERS,
    DocumentRefused,
    Refusal,
)


class DocumentKind(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    CSV = "csv"


@dataclass(frozen=True)
class Page:
    number: int  # from 1
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    kind: DocumentKind
    pages: tuple[Page, ...]
    # PDF pages with fewer than 20 letters (a read PDF may have some).
    pages_without_text: int

    @property
    def characters(self) -> int:
        return sum(len(page.text) for page in self.pages)


class ParserBusy(Exception):
    """Every parser thread is taken: the caller answers 503 at once, it never waits."""


class ParseGate:
    """A dedicated, bounded pool for parsing (review S1). A hostile file keeps its
    thread
    past the 20 s limit (threads cannot be killed), so parsing never shares the event
    loop's default pool, which the token check of every request also uses, and no more
    than `workers` parses run at all. A slot is given back when its THREAD ends, not
    when
    the request gives up, so a stuck parse keeps its slot and the others get
    `ParserBusy`
    instead of queueing behind it."""

    def __init__(self, workers: int = PARSE_WORKERS) -> None:
        self._workers = workers
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=workers, thread_name_prefix="aibos-parse"
        )
        self._busy = 0
        self._lock = threading.Lock()

    def submit(self, data: bytes) -> "concurrent.futures.Future[ParsedDocument]":
        with self._lock:
            if self._busy >= self._workers:
                raise ParserBusy
            self._busy += 1
        try:
            future = self._executor.submit(parse_document, data)
        except BaseException:
            self._release()
            raise
        future.add_done_callback(lambda _: self._release())
        return future

    def _release(self) -> None:
        with self._lock:
            self._busy -= 1

    @property
    def busy(self) -> int:
        with self._lock:
            return self._busy


PARSER = ParseGate()


async def read_document(
    data: bytes,
    *,
    timeout_seconds: float = PARSE_TIMEOUT_SECONDS,
    gate: ParseGate | None = None,
) -> ParsedDocument:
    """`parse_document` on the parse pool (off the event loop), given up on after
    `timeout_seconds`, which start when its thread does: a slot is taken first or
    `ParserBusy` is raised at once. The thread cannot be killed: a hostile file can keep
    it busy past the limit (a separate process is BEFORE_PILOT)."""
    future = (gate or PARSER).submit(data)
    try:
        return await asyncio.wait_for(asyncio.wrap_future(future), timeout_seconds)
    except TimeoutError:
        raise DocumentRefused(Refusal.FILE_UNREADABLE) from None


def parse_document(data: bytes) -> ParsedDocument:
    if len(data) > MAX_BYTES:
        raise DocumentRefused(Refusal.FILE_TOO_LARGE)  # and read no further
    if not data:
        raise DocumentRefused(Refusal.FILE_EMPTY)
    sniffed = _sniff(data)
    try:
        if sniffed is _Sniffed.PDF:
            document = _read_pdf(data)
        elif sniffed is _Sniffed.DOCX:
            document = _read_docx(data)
        else:
            document = _read_text(data)
    except DocumentRefused:
        raise
    except Exception:  # noqa: BLE001 - a hostile or broken file can raise anything
        raise DocumentRefused(Refusal.FILE_UNREADABLE) from None
    if document.characters == 0:
        raise DocumentRefused(Refusal.FILE_EMPTY)
    return document


# --- the type, from the bytes --------------------------------------------------------


class _Sniffed(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    TEXT = "text"


_IMAGE_STARTS = (
    b"\xff\xd8\xff",  # JPEG
    b"\x89PNG\r\n\x1a\n",
    b"GIF87a",
    b"GIF89a",
    b"BM",  # BMP
    b"II*\x00",  # TIFF
    b"MM\x00*",
)
_HEIF_BRANDS = {
    b"heic",
    b"heix",
    b"hevc",
    b"hevx",
    b"heim",
    b"heis",
    b"hevm",
    b"hevs",
    b"mif1",
    b"msf1",
    b"avif",
}
_OLE = bytes.fromhex("D0CF11E0A1B11AE1")
_OLE_ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")


def _sniff(data: bytes) -> _Sniffed:
    """What the bytes are, or a refusal for what they are and we do not read."""
    head = data[:1024]
    if b"%PDF-" in head:
        return _Sniffed.PDF
    if data.startswith(_IMAGE_STARTS) and not data.startswith(b"BM\x00\x00\x00\x00"):
        raise DocumentRefused(Refusal.FILE_IS_IMAGE)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        raise DocumentRefused(Refusal.FILE_IS_IMAGE)
    if data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        raise DocumentRefused(Refusal.FILE_IS_IMAGE)
    if data.startswith(_OLE):
        # Word's own password protection wraps the package in an OLE file.
        if _OLE_ENCRYPTED_PACKAGE in data:
            raise DocumentRefused(Refusal.FILE_ENCRYPTED)
        raise DocumentRefused(Refusal.FILE_TYPE_UNSUPPORTED)  # .doc, .xls, ...
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _sniff_zip(data)
    return _Sniffed.TEXT


def _sniff_zip(data: bytes) -> _Sniffed:
    try:
        names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
    except zipfile.BadZipFile:
        raise DocumentRefused(Refusal.FILE_UNREADABLE) from None
    if "word/document.xml" in names and "[Content_Types].xml" in names:
        return _Sniffed.DOCX
    raise DocumentRefused(Refusal.FILE_TYPE_UNSUPPORTED)  # xlsx, pptx, odt, any zip


# --- cleaning what was read ----------------------------------------------------------

_BLANK_LINES = re.compile(r"\n{3,}")
_TRAILING_SPACE = re.compile(r"[ \t]+\n")


def clean_text(raw: str) -> str:
    """NFC, `\\n` line ends, no control, invisible, bidi or surrogate marks (the
    categories C*, bar tab and line feed), no trailing spaces, no blank-line runs. What
    a person cannot see cannot hide an instruction or break a quote."""
    text = unicodedata.normalize("NFC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n")
    text = "".join(
        c for c in text if c in "\n\t" or not unicodedata.category(c).startswith("C")
    )
    text = _TRAILING_SPACE.sub("\n", text)
    return _BLANK_LINES.sub("\n\n", text).strip()


def clean_file_name(raw: str) -> str:
    """A name safe to show and to keep: no path, control or bidi marks, one normal form,
    one space between words, at most 200 characters (the extension kept)."""
    name = re.split(r"[\\/]", raw)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C"))
    name = " ".join(name.split()).strip(" .")
    if not name:
        return "document"
    if len(name) > MAX_NAME_CHARACTERS:
        stem, dot, extension = name.rpartition(".")
        if dot and 0 < len(extension) <= 10 and stem:
            keep = MAX_NAME_CHARACTERS - len(extension) - 1
            return f"{stem[:keep]}.{extension}"
        return name[:MAX_NAME_CHARACTERS]
    return name


def _too_long_check(characters: int) -> None:
    if characters > MAX_CHARACTERS:
        raise DocumentRefused(Refusal.FILE_TOO_LONG)


# --- PDF -----------------------------------------------------------------------------


_HEBREW = re.compile("[\u0590-\u05ff\ufb1d-\ufb4f]")
_OPENING = "([{<"
_CLOSING = ")]}>"
_SWAPPED = str.maketrans(_OPENING + _CLOSING, _CLOSING + _OPENING)


def _brackets_balanced(line: str) -> bool:
    depth: list[str] = []
    for c in line:
        if c in _OPENING:
            depth.append(_CLOSING[_OPENING.index(c)])
        elif c in _CLOSING and (not depth or depth.pop() != c):
            return False
    return not depth


def reorder_line(line: str) -> str:
    """One line of a PDF as pdfminer gives it (left to right as seen, a Hebrew word's
    letters backwards) in logical, reading order. Producers differ in what they store
    (T206 step 1): the bidirectional reordering of a right-to-left line undoes them all,
    and a bracket pair it leaves reversed (the producer stored the mirrored glyph, so
    the reordering mirrors it twice) is put right when that makes the line balanced.
    A line without Hebrew is left as it is: a left-to-right document needs no change."""
    if not _HEBREW.search(line):
        return line
    ordered: str = get_display(line, base_dir="R")
    if not _brackets_balanced(ordered):
        swapped = ordered.translate(_SWAPPED)
        if _brackets_balanced(swapped):
            return swapped
    return ordered


# Text a person cannot see cannot be allowed to speak for the page (review N2, like the
# DOCX's hidden text): render mode 3 (invisible), a white fill, and a size under this
# many points once the page's own scale is applied are all left out of the page.
_MIN_VISIBLE_POINTS = 2.0
_INVISIBLE_RENDER_MODES = (3,)


def _is_white(graphicstate: Any) -> bool:
    colour = getattr(graphicstate, "ncolor", None)
    if colour is None:
        return False
    parts = list(colour) if isinstance(colour, (list, tuple)) else [colour]
    if not parts or not all(isinstance(part, (int, float)) for part in parts):
        return False
    if len(parts) == 4:  # CMYK: no ink at all is white
        return all(part <= 0.02 for part in parts)
    return all(part >= 0.98 for part in parts)


class _VisibleText(PDFPageAggregator):
    """pdfminer's page reader without the text a reader cannot see."""

    _invisible = False

    def render_string(
        self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any
    ) -> None:
        self._invisible = textstate.render in _INVISIBLE_RENDER_MODES
        super().render_string(textstate, seq, ncs, graphicstate)

    def render_char(self, *args: Any, **kwargs: Any) -> float:
        advance: float = super().render_char(*args, **kwargs)
        item = self.cur_item._objs[-1] if self.cur_item._objs else None
        if item is not None and (
            self._invisible
            or _is_white(args[-1])
            or getattr(item, "size", _MIN_VISIBLE_POINTS) < _MIN_VISIBLE_POINTS
        ):
            self.cur_item._objs.pop()
        return advance


def _visible_pages(data: bytes, maxpages: int) -> Any:
    manager = PDFResourceManager()
    device = _VisibleText(manager, laparams=LAParams())
    interpreter = PDFPageInterpreter(manager, device)
    for page in PDFPage.get_pages(io.BytesIO(data), maxpages=maxpages):
        interpreter.process_page(page)
        yield device.get_result()


def _read_pdf(data: bytes) -> ParsedDocument:
    # pypdf only opens the file: the password and the page count are known before the
    # slower text extraction starts, and it is not fooled by an owner-only restriction.
    reader = pypdf.PdfReader(io.BytesIO(data))
    # An empty user password opens a file whose owner only restricted editing.
    if reader.is_encrypted and reader.decrypt("") == pypdf.PasswordType.NOT_DECRYPTED:
        raise DocumentRefused(Refusal.FILE_ENCRYPTED)
    page_count = len(reader.pages)
    if page_count > MAX_PDF_PAGES:
        raise DocumentRefused(Refusal.FILE_TOO_LONG)
    pages: list[Page] = []
    total = 0
    without_text = 0
    for number, layout in enumerate(_visible_pages(data, page_count), start=1):
        raw = "".join(
            element.get_text()
            for element in layout
            if isinstance(element, LTTextContainer)
        )
        text = clean_text("\n".join(reorder_line(line) for line in raw.split("\n")))
        total += len(text)
        _too_long_check(total)
        if sum(1 for c in text if c.isalpha()) < MIN_LETTERS_PER_PAGE:
            without_text += 1
        pages.append(Page(number=number, text=text))
    if len(pages) != page_count:
        raise DocumentRefused(Refusal.FILE_UNREADABLE)
    if without_text == len(pages):
        raise DocumentRefused(Refusal.FILE_NO_TEXT)
    return ParsedDocument(DocumentKind.PDF, tuple(pages), without_text)


# --- DOCX ----------------------------------------------------------------------------

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_FALSE = {"0", "false", "off"}
# A WordprocessingML element is an lxml element, which has no type stubs here: `Any`.


def _w(tag: str) -> str:
    return f"{{{_W}}}{tag}"


def _is_on(element: Any) -> bool:
    """A WordprocessingML on/off element (`<w:vanish/>`): present and not turned off."""
    if element is None:
        return False
    return (element.get(_w("val")) or "true").lower() not in _FALSE


def _paragraph_tokens(paragraph: Any) -> Iterator[str | None]:
    """The text of a paragraph's visible runs, and None where a page break falls."""
    for run in paragraph.iter(_w("r")):
        if _is_on(run.find(f"{_w('rPr')}/{_w('vanish')}")):
            continue
        for child in run:
            if child.tag == _w("t"):
                yield child.text or ""
            elif child.tag == _w("tab"):
                yield "\t"
            elif child.tag == _w("br"):
                yield None if child.get(_w("type")) == "page" else "\n"
            elif child.tag in (_w("cr"), _w("noBreakHyphen")):
                yield "\n" if child.tag == _w("cr") else "-"


def _read_docx(data: bytes) -> ParsedDocument:
    archive = zipfile.ZipFile(io.BytesIO(data))
    parts = archive.infolist()
    if (
        len(parts) > MAX_DOCX_PARTS
        or sum(part.file_size for part in parts) > MAX_DOCX_UNPACKED_BYTES
    ):
        raise DocumentRefused(Refusal.FILE_UNREADABLE)
    body = docx.Document(io.BytesIO(data)).element.body
    pages: list[list[str]] = [[]]
    for block in body.iterchildren():
        if block.tag == _w("p"):
            before = block.find(f"{_w('pPr')}/{_w('pageBreakBefore')}")
            if _is_on(before) and pages[-1]:
                pages.append([])
            line = ""
            for token in _paragraph_tokens(block):
                if token is None:
                    pages[-1].append(line)
                    pages.append([])
                    line = ""
                else:
                    line += token
            pages[-1].append(line)
        elif block.tag == _w("tbl"):
            for row in block.iter(_w("tr")):
                cells = []
                for cell in row.iterchildren(_w("tc")):
                    text = " ".join(
                        "".join(t for t in _paragraph_tokens(p) if t is not None)
                        for p in cell.iter(_w("p"))
                    )
                    if text.strip():
                        cells.append(" ".join(text.split()))
                if cells:
                    pages[-1].append(" | ".join(cells))
    result: list[Page] = []
    total = 0
    for number, lines in enumerate(pages, start=1):
        text = clean_text("\n".join(lines))
        total += len(text)
        _too_long_check(total)
        result.append(Page(number=number, text=text))
    return ParsedDocument(DocumentKind.DOCX, tuple(result), 0)


# --- TXT and CSV ---------------------------------------------------------------------


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1255")  # Windows Hebrew, what Notepad saved for years
    except UnicodeDecodeError:
        raise DocumentRefused(Refusal.FILE_TYPE_UNSUPPORTED) from None


def _looks_binary(text: str) -> bool:
    controls = sum(1 for c in text if c not in "\n\r\t\x0c" and ord(c) < 32)
    return controls > 0 and controls * 100 > len(text)


def _is_csv(text: str) -> bool:
    """Several rows that all split into the same, at least two, fields by one delimiter.
    Prose has no such rhythm. (Decided by the content: a name or a browser may lie.)"""
    rows = [line for line in text.splitlines() if line.strip()][:50]
    if len(rows) < 2:
        return False
    for delimiter in (",", ";", "\t"):
        counts = {len(row) for row in csv.reader(rows, delimiter=delimiter)}
        if len(counts) == 1 and counts.pop() >= 2:
            return True
    return False


def _read_text(data: bytes) -> ParsedDocument:
    if b"\x00" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise DocumentRefused(Refusal.FILE_TYPE_UNSUPPORTED)  # binary, not text
    text = _decode(data)
    if _looks_binary(text):
        raise DocumentRefused(Refusal.FILE_TYPE_UNSUPPORTED)
    _too_long_check(len(text))
    cleaned = clean_text(text)
    kind = DocumentKind.CSV if _is_csv(cleaned) else DocumentKind.TXT
    return ParsedDocument(kind, (Page(number=1, text=cleaned),), 0)
