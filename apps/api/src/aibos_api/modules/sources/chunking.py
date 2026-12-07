"""A document cut into pieces for the model (T206 step 1, criterion 3): whole pages
together up to 6,000 characters, a longer page cut at line breaks, a CSV cut at rows
with its header repeated, every piece keeping its page number. The page markup
(`<page n>`) and its escaping belong to the prompt, not here."""

import csv
import io
from dataclasses import dataclass

from aibos_api.modules.sources.parsing import DocumentKind, Page, ParsedDocument

CHUNK_CHARACTERS = 6_000
# A chunk whose answer was cut off is asked again in halves, down to about this many
# characters: a part this small is never cut again (T207 criterion 12).
HALVING_FLOOR = 500


@dataclass(frozen=True)
class Chunk:
    pages: tuple[Page, ...]
    # A CSV chunk's header record: halved, each half starts with it again (T207 C9).
    header: str | None = None


def chunk_document(
    document: ParsedDocument, max_characters: int = CHUNK_CHARACTERS
) -> list[Chunk]:
    if document.kind is DocumentKind.CSV:
        return _csv_chunks(document, max_characters)
    units: list[Page] = []
    for page in document.pages:
        if not page.text:
            continue
        for piece in _fit(page.text, max_characters):
            units.append(Page(number=page.number, text=piece))
    chunks: list[Chunk] = []
    current: list[Page] = []
    size = 0
    for unit in units:
        # Pieces of one page stay in the order of the page; a join costs a line break.
        joins = bool(current) and current[-1].number == unit.number
        added = len(unit.text) + (1 if joins else 0)
        if current and size + added > max_characters:
            chunks.append(Chunk(tuple(current)))
            current, size, joins = [], 0, False
            added = len(unit.text)
        if joins:
            last = current[-1]
            current[-1] = Page(last.number, last.text + "\n" + unit.text)
        else:
            current.append(unit)
        size += added
    if current:
        chunks.append(Chunk(tuple(current)))
    return chunks


def halve(chunk: Chunk, floor: int = HALVING_FLOOR) -> tuple[Chunk, Chunk] | None:
    """The chunk as two, cut at a line break as near the middle as there is one; each
    half keeps the page numbers of its lines, in order. A CSV chunk is cut between
    records and each half starts with the header again (T206's rule, T207 review C9).
    None when the chunk is no more than `floor` characters, or has no line break to cut
    at (one long line)."""
    if chunk.header is not None:
        return _halve_csv(chunk, chunk.header, floor)
    lines = [
        (page.number, line) for page in chunk.pages for line in page.text.split("\n")
    ]
    sizes = [len(line) + 1 for _, line in lines]
    if sum(sizes) - 1 <= floor or len(lines) < 2:
        return None
    half, running, cut, best = sum(sizes) / 2, 0, 1, None
    for index in range(1, len(lines)):
        running += sizes[index - 1]
        distance = abs(running - half)
        if best is None or distance < best:
            best, cut = distance, index
    return _as_chunk(lines[:cut]), _as_chunk(lines[cut:])


def _halve_csv(chunk: Chunk, header: str, floor: int) -> tuple[Chunk, Chunk] | None:
    (page,) = chunk.pages
    records = _records(page.text[len(header) + 1 :])
    if len(page.text) <= floor or len(records) < 2:
        return None
    sizes = [len(record) + 1 for record in records]
    half, running, cut, best = sum(sizes) / 2, 0, 1, None
    for index in range(1, len(records)):
        running += sizes[index - 1]
        distance = abs(running - half)
        if best is None or distance < best:
            best, cut = distance, index
    return (
        _csv_chunk(page.number, header, records[:cut]),
        _csv_chunk(page.number, header, records[cut:]),
    )


def _as_chunk(lines: list[tuple[int, str]]) -> Chunk:
    pages: list[Page] = []
    for number, line in lines:
        if pages and pages[-1].number == number:
            pages[-1] = Page(number, pages[-1].text + "\n" + line)
        else:
            pages.append(Page(number, line))
    return Chunk(tuple(pages))


def _fit(text: str, limit: int) -> list[str]:
    """The text whole if it fits, else pieces of whole lines, each within the limit (a
    line longer than the limit is cut at the limit)."""
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(line[:limit])
            line = line[limit:]
        if current and len(current) + 1 + len(line) > limit:
            pieces.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        pieces.append(current)
    return pieces


def _records(text: str) -> list[str]:
    """The CSV records of the text, each with its own line breaks (a quoted one stays in
    its record)."""
    lines = text.split("\n")
    records: list[str] = []
    reader = csv.reader(io.StringIO(text))
    taken = 0
    for _ in reader:  # `line_num` counts lines, so a quoted line break stays in its row
        records.append("\n".join(lines[taken : reader.line_num]))
        taken = reader.line_num
    return records


def _csv_chunks(document: ParsedDocument, limit: int) -> list[Chunk]:
    (page,) = document.pages
    records = _records(page.text)
    header, rows = records[0], records[1:]
    chunks: list[Chunk] = []
    body: list[str] = []
    size = len(header)
    for row in rows:
        if len(header) + 1 + len(row) > limit:
            # A row too big even beside the header: its own pieces, no header.
            if body:
                chunks.append(_csv_chunk(page.number, header, body))
                body, size = [], len(header)
            chunks.extend(
                Chunk((Page(page.number, piece),)) for piece in _fit(row, limit)
            )
            continue
        if body and size + 1 + len(row) > limit:
            chunks.append(_csv_chunk(page.number, header, body))
            body, size = [], len(header)
        body.append(row)
        size += 1 + len(row)
    if body or not chunks:
        chunks.append(_csv_chunk(page.number, header, body))
    return chunks


def _csv_chunk(number: int, header: str, rows: list[str]) -> Chunk:
    return Chunk((Page(number, "\n".join([header, *rows])),), header=header)
