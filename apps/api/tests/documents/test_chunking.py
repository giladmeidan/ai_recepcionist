"""T206 step 1, criterion 3: a document cut into pieces for the model, by whole pages,
keeping page numbers."""

import csv
import io

from aibos_api.modules.sources.chunking import (
    CHUNK_CHARACTERS,
    HALVING_FLOOR,
    Chunk,
    chunk_document,
    halve,
)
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


# --- a chunk cut in halves (T207 criterion 12) ---------------------------------------


def chunk_of(*pages: tuple[int, str]) -> Chunk:
    return Chunk(tuple(Page(n, t) for n, t in pages))


def test_a_chunk_is_halved_at_a_line_break_near_the_middle_keeping_page_numbers() -> (
    None
):
    first = lines(10, 99)  # about 1,000 characters
    second = lines(10, 99)
    whole = chunk_of((1, first), (2, second))
    halves = halve(whole)
    assert halves is not None
    left, right = halves
    # Nothing lost, nothing repeated, in order, and each page keeps its own number.
    joined = [(p.number, p.text) for c in halves for p in c.pages]
    assert "\n".join(t for n, t in joined if n == 1) == first
    assert "\n".join(t for n, t in joined if n == 2) == second
    assert [p.number for p in left.pages] == [1]
    assert [p.number for p in right.pages] == [2]
    assert all(len(p.text) < len(first) + len(second) for c in halves for p in c.pages)


def test_a_single_page_is_halved_inside_the_page_and_both_halves_keep_its_number() -> (
    None
):
    page = lines(20, 99)
    left, right = halve(chunk_of((7, page))) or (None, None)
    assert left is not None and right is not None
    assert [p.number for p in left.pages + right.pages] == [7, 7]
    assert left.pages[0].text + "\n" + right.pages[0].text == page
    assert abs(len(left.pages[0].text) - len(right.pages[0].text)) <= 100
    assert not right.pages[0].text.startswith("\n")


def test_a_chunk_at_the_floor_or_with_one_line_is_not_halved() -> None:
    assert halve(chunk_of((1, lines(5, 99)))) is None  # 495 characters
    small = "\n".join(["א" * 49] * 10)  # 10 lines, 499 characters with the breaks
    assert len(small) <= HALVING_FLOOR
    assert halve(chunk_of((1, small))) is None
    assert halve(chunk_of((1, "ש" * 3_000))) is None  # no line break to cut at
    assert halve(Chunk(())) is None


def test_halving_again_reaches_the_floor_and_stops() -> None:
    pieces = [chunk_of((1, lines(60, 99)))]  # about 6,000 characters
    for _ in range(10):
        pieces = [h for c in pieces for h in (halve(c) or (c,))]
    assert all(
        sum(len(p.text) for p in c.pages) <= HALVING_FLOOR or halve(c) is None
        for c in pieces
    )
    assert len(pieces) >= 8


def test_a_csv_chunk_is_halved_between_records_and_each_half_has_the_header() -> None:
    header = "שירות,מחיר,דקות"
    rows = [f"שירות {n:03d},{100 + n},{30 + n % 5}" for n in range(60)]
    rows[30] = f'"שירות {30:03d}\nעם הערה",130,30'  # a record with a quoted line break
    text = "\n".join([header, *rows])
    (whole,) = chunk_document(document(DocumentKind.CSV, text), max_characters=10_000)
    assert whole.header == header
    halves = halve(whole, floor=100)
    assert halves is not None
    for half in halves:
        assert half.header == header  # so a half can be halved again
        assert half.pages[0].text.split("\n")[0] == header
    # Every record once, in order, none cut in two (the quoted break stays in its row).
    body = [h.pages[0].text[len(header) + 1 :] for h in halves]
    assert "\n".join(body) == "\n".join(rows)
    assert all(len(b) > 0 for b in body)
    assert halve(Chunk((Page(1, header),), header=header)) is None
