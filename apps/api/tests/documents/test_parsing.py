"""T206 step 1: reading a document's text in reading order, and refusing, with a code,
what we do not read (criteria 1 and 2). Nothing here touches the network or a database;
what is stored, and when, is the integration tests of step 2. The fixtures and how each
was made: `tests/fixtures/documents/README.md`."""

import json
import random
import re
from pathlib import Path

import pytest
from aibos_api.modules.sources import parsing
from aibos_api.modules.sources.limits import (
    MAX_BYTES,
    MAX_CHARACTERS,
    MAX_DOCX_PARTS,
    MAX_DOCX_UNPACKED_BYTES,
    MAX_NAME_CHARACTERS,
    MAX_PDF_PAGES,
    DocumentRefused,
    Refusal,
)
from aibos_api.modules.sources.parsing import (
    DocumentKind,
    ParsedDocument,
    clean_file_name,
    clean_text,
    parse_document,
    reorder_line,
)

from .support import (
    EXE,
    HEIC,
    JPEG,
    OLE_DOC,
    PNG,
    WEBP,
    docx_zip,
    locked_pdf,
    pdf_with_text,
    prose,
    scanned_pdf,
    xlsx_zip,
    zip_of,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "documents"
EXPECTED_PAGES: list[str] = json.loads((FIXTURES / "expected.json").read_text("utf-8"))[
    "pages"
]


def squashed(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parsed(name: str) -> ParsedDocument:
    return parse_document((FIXTURES / name).read_bytes())


def refusal_of(data: bytes) -> Refusal:
    with pytest.raises(DocumentRefused) as raised:
        parse_document(data)
    return raised.value.code


# --- criterion 1: the text, in reading order, pages numbered --------------------------

PDFS = [
    "salon_chrome.pdf",  # Skia/PDF (Chrome)
    "salon_quartz.pdf",  # macOS Quartz PDFContext
    "salon_reportlab_visual.pdf",  # ReportLab, glyphs stored in visual order
    "salon_empty_password.pdf",  # Chrome's, AES-256 with an empty user password
]


@pytest.mark.parametrize("name", PDFS)
def test_a_pdf_reads_in_reading_order_with_its_pages_numbered(name: str) -> None:
    document = parsed(name)
    assert document.kind is DocumentKind.PDF
    assert [page.number for page in document.pages] == [1, 2, 3]
    assert [squashed(page.text) for page in document.pages] == EXPECTED_PAGES
    assert document.pages_without_text == 0


@pytest.mark.parametrize(
    ("visual", "logical"),
    [
        # Hebrew words stored backwards, runs left to right as seen.
        ("תוקד 45 ₪ 120 םישנ תרופסת", "תספורת נשים 120 ₪ 45 דקות"),
        # A bracket pair that came out reversed is put right (Chrome, Quartz) ...
        ("₪ 70 (12 ליג דע) םידלי תרופסת", "תספורת ילדים (עד גיל 12) 70 ₪"),
        ("₪ 70 )12 ליג דע( םידלי תרופסת", "תספורת ילדים (עד גיל 12) 70 ₪"),
        # ... and one that was right is left (ReportLab).
        ("(a) b", "(a) b"),
        ("('ה-'א םימי) 09:00-19:00 :תועש", "שעות: 09:00-19:00 (ימים א'-ה')"),
        (")'ה-'א םימי( 09:00-19:00 :תועש", "שעות: 09:00-19:00 (ימים א'-ה')"),
        # No Hebrew: not a line to reorder, whatever the numbers and signs.
        ("Cut and color 200 ₪", "Cut and color 200 ₪"),
        ("", ""),
    ],
)
def test_a_line_stored_in_visual_order_is_put_in_logical_order(
    visual: str, logical: str
) -> None:
    assert reorder_line(visual) == logical


def test_a_docx_gives_its_pages_in_reading_order() -> None:
    document = parsed("salon_pages.docx")
    assert document.kind is DocumentKind.DOCX
    assert [page.number for page in document.pages] == [1, 2, 3]
    assert [squashed(page.text) for page in document.pages] == EXPECTED_PAGES


@pytest.mark.parametrize("name", ["salon_utf8.txt", "salon_cp1255.txt"])
def test_a_text_file_in_utf8_or_windows_1255_reads_the_same(name: str) -> None:
    document = parsed(name)
    assert document.kind is DocumentKind.TXT
    assert [page.number for page in document.pages] == [1]
    assert squashed(document.pages[0].text) == " ".join(EXPECTED_PAGES)


def test_a_csv_with_a_byte_order_mark_loses_the_mark_and_keeps_its_rows() -> None:
    document = parsed("salon_prices_utf8_bom.csv")
    assert document.kind is DocumentKind.CSV
    assert document.pages[0].text.splitlines() == [
        "שירות,מחיר,משך בדקות",
        "תספורת נשים,120,45",
        "תספורת גברים,80,30",
        'צבע שורש,"החל מ-250",90',
    ]


def test_invisible_and_control_marks_do_not_reach_the_text() -> None:
    filler = "שורה של טקסט רגיל " * 20
    hidden = f"ת\u200fספורת\u202e \u200b120\u2066 \x07₪\x1b\r\n{filler}"
    text = parse_document(hidden.encode("utf-8")).pages[0].text
    assert text.splitlines()[0] == "תספורת 120 ₪"
    assert text == "תספורת 120 ₪\n" + filler.strip()


def test_a_docx_does_not_give_text_the_owner_cannot_see() -> None:
    visible = "<w:p><w:r><w:t>החלקה 400</w:t></w:r></w:p>"
    hidden = (
        "<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>סתר</w:t></w:r></w:p>"
        "<w:p><w:del><w:r><w:delText>נמחק</w:delText></w:r></w:del></w:p>"
    )
    document = parse_document(docx_zip(visible + hidden))
    assert squashed(document.pages[0].text) == "החלקה 400"


def test_a_docx_table_reads_row_by_row() -> None:
    cells = "".join(
        f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>" for t in ("גוון", "300")
    )
    table = f"<w:tbl><w:tr>{cells}</w:tr></w:tbl>"
    document = parse_document(docx_zip(table))
    assert document.pages[0].text == "גוון | 300"


def test_some_empty_pages_are_read_and_counted() -> None:
    data = pdf_with_text([prose(300), "", "hi", prose(300)])
    document = parse_document(data)
    assert [p.number for p in document.pages] == [1, 2, 3, 4]
    assert document.pages_without_text == 2
    assert document.pages[0].text == prose(300)


# --- criterion 2: each refusal has its code ------------------------------------------


def test_empty_bytes_are_refused() -> None:
    assert refusal_of(b"") is Refusal.FILE_EMPTY


def test_a_file_with_only_blank_text_is_refused_as_empty() -> None:
    assert refusal_of(b" \n\t\r\n ") is Refusal.FILE_EMPTY


def test_one_byte_over_ten_megabytes_is_refused_without_reading_further(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_run(*_: object) -> None:
        raise AssertionError("the content was read")

    monkeypatch.setattr(parsing, "_sniff", must_not_run)
    big = b"a" * (MAX_BYTES + 1)
    assert refusal_of(big) is Refusal.FILE_TOO_LARGE


def test_exactly_ten_megabytes_is_not_too_large() -> None:
    # Over the character limit on purpose: it was read, and refused for that, not size.
    assert refusal_of(b"a" * MAX_BYTES) is Refusal.FILE_TOO_LONG


def test_thirty_pages_are_read_and_thirty_one_are_too_long() -> None:
    assert len(parse_document(pdf_with_text([prose(100)] * MAX_PDF_PAGES)).pages) == 30
    assert (
        refusal_of(pdf_with_text([prose(100)] * (MAX_PDF_PAGES + 1)))
        is Refusal.FILE_TOO_LONG
    )


def test_sixty_thousand_characters_are_read_and_one_more_is_too_long() -> None:
    assert len(parse_document(prose(MAX_CHARACTERS).encode()).pages[0].text) == 60_000
    assert refusal_of(prose(MAX_CHARACTERS + 1).encode()) is Refusal.FILE_TOO_LONG
    # The same in a PDF: the count is of the text we read, page after page.
    pages = [prose(30_001), prose(30_000)]
    assert refusal_of(pdf_with_text(pages)) is Refusal.FILE_TOO_LONG


@pytest.mark.parametrize("data", [JPEG, PNG, WEBP, HEIC])
def test_a_photo_is_refused_as_an_image(data: bytes) -> None:
    assert refusal_of(data) is Refusal.FILE_IS_IMAGE


def test_a_scanned_pdf_has_no_text_layer() -> None:
    assert refusal_of(scanned_pdf(3)) is Refusal.FILE_NO_TEXT


def test_a_pdf_of_pages_under_twenty_letters_has_no_text_layer() -> None:
    assert refusal_of(pdf_with_text(["sale 100", "", "a b c 12345"])) is (
        Refusal.FILE_NO_TEXT
    )


def test_a_pdf_that_needs_a_password_is_refused_and_an_empty_one_is_read() -> None:
    assert refusal_of(locked_pdf([prose(100)], "sesame")) is Refusal.FILE_ENCRYPTED
    assert parsed("salon_empty_password.pdf").pages


def test_a_password_protected_office_file_is_refused_as_encrypted() -> None:
    # Word's password protection wraps the package in an OLE file with this stream.
    sealed = OLE_DOC + "EncryptedPackage".encode("utf-16-le")
    assert refusal_of(sealed) is Refusal.FILE_ENCRYPTED


@pytest.mark.parametrize(
    "data",
    [xlsx_zip(), OLE_DOC, EXE, zip_of({"a.txt": "hello"})],
    ids=["xlsx", "doc", "renamed-exe", "plain-zip"],
)
def test_other_types_are_refused_as_unsupported(data: bytes) -> None:
    assert refusal_of(data) is Refusal.FILE_TYPE_UNSUPPORTED


def test_the_name_and_the_browser_do_not_decide_the_type() -> None:
    # `parse_document` is given no name at all; the bytes of an EXE stay an EXE.
    assert refusal_of(EXE) is Refusal.FILE_TYPE_UNSUPPORTED


def test_a_docx_zip_bomb_is_refused_before_it_is_unpacked() -> None:
    bomb = docx_zip(
        "<w:p><w:r><w:t>x</w:t></w:r></w:p>",
        {"word/media/big.bin": b"\x00" * (MAX_DOCX_UNPACKED_BYTES + 1)},
    )
    assert len(bomb) < MAX_BYTES
    assert refusal_of(bomb) is Refusal.FILE_UNREADABLE


def test_a_docx_with_too_many_parts_is_refused() -> None:
    parts: dict[str, bytes | str] = {
        f"word/media/{n}.bin": b"x" for n in range(MAX_DOCX_PARTS)
    }
    assert refusal_of(docx_zip("<w:p/>", parts)) is Refusal.FILE_UNREADABLE


@pytest.mark.parametrize(
    "data",
    [
        pdf_with_text([prose(100)])[:-200],  # cut off
        b"%PDF-1.7\nnot really a pdf",
        b"PK\x03\x04 not a zip",
        docx_zip("<w:p><w:r><w:t>x</w:t></w:r>"),  # the XML is not well formed
    ],
    ids=["truncated-pdf", "garbage-pdf", "garbage-zip", "broken-xml"],
)
def test_a_file_that_cannot_be_opened_is_unreadable(data: bytes) -> None:
    assert refusal_of(data) is Refusal.FILE_UNREADABLE


def test_every_refusal_has_a_code_and_a_message_in_english() -> None:
    assert {r.value for r in Refusal} == {
        "file_empty",
        "file_too_large",
        "file_too_long",
        "file_is_image",
        "file_no_text",
        "file_encrypted",
        "file_type_unsupported",
        "file_unreadable",
    }
    refused = DocumentRefused(Refusal.FILE_NO_TEXT)
    assert refused.code is Refusal.FILE_NO_TEXT
    assert refused.message and refused.message.isascii()


# --- what a file name may be ----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("מחירון.pdf", "מחירון.pdf"),
        ("C:\\Users\\dana\\מחירון.pdf", "מחירון.pdf"),
        ("../../etc/passwd", "passwd"),
        ("a\u202eb\u200fc\x00d\x1be.pdf", "abcde.pdf"),  # bidi and control marks
        ("  שני   רווחים .docx ", "שני רווחים .docx"),
        ("..", "document"),
        ("", "document"),
        ("\u202e\u200f", "document"),
        ("e\u0301.txt", "\u00e9.txt"),  # one normal form
    ],
)
def test_a_file_name_is_cleaned(raw: str, cleaned: str) -> None:
    assert clean_file_name(raw) == cleaned


def test_a_long_file_name_keeps_its_extension_within_the_limit() -> None:
    cleaned = clean_file_name("ש" * 500 + ".pdf")
    assert len(cleaned) == MAX_NAME_CHARACTERS
    assert cleaned.endswith(".pdf")
    assert clean_file_name("x" * 500) == "x" * MAX_NAME_CHARACTERS


def test_trailing_spaces_go_as_the_plain_pattern_takes_them() -> None:
    """The pattern that cleaning uses says no more than `[ \t]+\n` does."""
    plain = re.compile(r"[ \t]+\n")
    rng = random.Random(378)
    for _ in range(20_000):
        text = "".join(
            rng.choices(" \t\nxש", weights=(5, 3, 3, 1, 1), k=rng.randrange(40))
        )
        assert parsing._TRAILING_SPACE.sub("\n", text) == plain.sub("\n", text), text


def test_cleaning_a_cleaned_text_changes_nothing() -> None:
    """The parent of the reading process holds its answer to this (T378 review S8): a
    mark that is taken out can leave two characters that compose."""
    once = clean_text("cafe\u200b\u0301")
    assert once == "caf\u00e9"
    assert clean_text(once) == once
