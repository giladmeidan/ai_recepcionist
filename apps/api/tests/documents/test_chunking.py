"""T206 step 1, criterion 3: a document cut into pieces for the model, by whole pages,
keeping page numbers."""

import csv
import io

from aibos_api.modules.sources.chunking import CHUNK_CHARACTERS, Chunk, chunk_document
from aibos_api.modules.sources.parsing import DocumentKind, Page, ParsedDocument


def document(kind: DocumentKind, *texts: str) -> ParsedDocument:
    pages = tuple(Page(number=n, text=t) for n, t in enumerate(texts, start=1))
    return ParsedDocument(kind=kind, pages=pages, pages_without_text=0)


def numbers(chunks: list[Chunk]) -> list[list[int]]:
    return [[page.number for page in chunk.pages] for chunk in chunks]


def lines(count: int, width: int = 99) -> str:
    return "\n".join(f"{n:04d} " + "ש" * (width - 5) for n in range(count))


def test_whole_pages_go_together_up_to_six_thousand_characters() -> None:
    exact = document(DocumentKind.PDF, "a" * 2_000, "b" * 2_000, "c" * 2_000)
    assert numbers(chunk_document(exact)) == [[1, 2, 3]]
    over = document(DocumentKind.PDF, "a" * 2_000, "b" * 2_000, "c" * 2_001)
    chunks = chunk_document(over)
    assert numbers(chunks) == [[1, 2], [3]]
    assert chunks[0].pages[0].text == "a" * 2_000


def test_a_page_is_never_cut_when_it_fits() -> None:
    chunks = chunk_document(document(DocumentKind.PDF, "a" * 4_000, "b" * 4_000))
    assert numbers(chunks) == [[1], [2]]
    assert [p.text for c in chunks for p in c.pages] == ["a" * 4_000, "b" * 4_000]


def test_a_long_page_is_split_at_line_breaks_and_keeps_its_number() -> None:
    page = lines(150)  # about 15,000 characters
    chunks = chunk_document(document(DocumentKind.DOCX, "intro", page, "outro"))
    assert numbers(chunks)[0][0] == 1
    assert all(len(p.text) <= CHUNK_CHARACTERS for c in chunks for p in c.pages)
    pieces = [p for c in chunks for p in c.pages if p.number == 2]
    assert len(pieces) >= 3
    assert all(p.text.startswith("0") for p in pieces)  # none starts mid-line
    assert "\n".join(p.text for p in pieces) == page  # nothing lost or repeated
    assert numbers(chunks)[-1] == [2, 3]  # page 3 shares the last chunk


def test_one_line_longer_than_a_chunk_is_cut_at_the_limit() -> None:
    chunks = chunk_document(document(DocumentKind.TXT, "x" * 13_000))
    assert [len(c.pages[0].text) for c in chunks] == [6_000, 6_000, 1_000]


def test_an_empty_page_is_not_sent() -> None:
    chunks = chunk_document(document(DocumentKind.PDF, "a", "", "c"))
    assert numbers(chunks) == [[1, 3]]


def test_a_csv_is_cut_at_rows_with_its_header_repeated() -> None:
    header = "שירות,מחיר,משך"
    rows = [f"שירות {n:03d},{n},{n % 90}" for n in range(1_000)]
    text = "\n".join([header, *rows])
    chunks = chunk_document(document(DocumentKind.CSV, text))
    assert len(chunks) >= 3
    seen: list[str] = []
    for chunk in chunks:
        (page,) = chunk.pages
        assert page.number == 1
        assert len(page.text) <= CHUNK_CHARACTERS
        first, *rest = page.text.split("\n")
        assert first == header
        seen += rest
    assert seen == rows  # every row once, in order, none cut


def test_a_csv_row_with_a_line_break_inside_quotes_stays_whole() -> None:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["שירות", "הערה"])
    for n in range(300):
        writer.writerow([f"שירות {n}", "שורה ראשונה\nשורה שנייה " + "ת" * 40])
    chunks = chunk_document(document(DocumentKind.CSV, out.getvalue().rstrip("\n")))
    assert len(chunks) >= 2
    for chunk in chunks:
        rows = list(csv.reader(io.StringIO(chunk.pages[0].text)))
        assert rows[0] == ["שירות", "הערה"]
        assert all(len(row) == 2 for row in rows)
