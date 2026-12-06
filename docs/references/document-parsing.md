# Reading uploaded documents (PDF, DOCX, TXT, CSV) for T206

Last verified: 2026-12-06 (task T206 step 1: pypdf 7.2.0, pdfminer.six 20260107, python-docx 1.2.0, lxml 6.2.1, run on
the invented fixtures in `apps/api/tests/fixtures/documents/`; versions and licences read from PyPI JSON the same day)

## Use this when
Changing `apps/api/src/aibos_api/modules/sources/{parsing,limits,chunking}.py`, adding a document type, or when a
suggestion's quote from a PDF does not match.

## Versions
- pypdf 7.2.0 (2026-11-26), BSD-3-Clause, Python >=3.10. The `crypto` extra brings `cryptography` (already in the lock).
  [PyPI pypdf](https://pypi.org/project/pypdf/)
- pdfminer.six 20260107, MIT, Python >=3.10. [PyPI pdfminer.six](https://pypi.org/project/pdfminer.six/)
- python-docx 1.2.0 (2025-06-16), MIT; lxml 6.2.1 (2026-11-30), BSD-3-Clause. [PyPI python-docx](https://pypi.org/project/python-docx/)
- Not used and not added: chardet or charset-normalizer (the two text encodings we accept are tried in order, see below).

## Hebrew reading order in PDFs: the comparison
Three invented 3-page fixtures, 11 lines, from three producers (Chrome's Skia/PDF, macOS Quartz, ReportLab with the
glyphs stored in visual order). A line counts as right when it equals the invented line, spaces collapsed.

| Reader | Chrome | Quartz | ReportLab (visual) |
|---|---|---|---|
| pypdf `extract_text()` (plain) | 5 of 11 | 1 of 11 | 5 of 11 |
| pypdf `extract_text(extraction_mode="layout")` | 0 | 0 | 0 |
| pdfminer.six `extract_text()` | 0 | 0 | 0 |
| pdfminer.six, then the Unicode bidirectional reordering (python-bidi `get_display`, base direction right to left) | 11 | 11 | 11 |

What each does, measured:
- **pypdf plain** turns the letters of each shown run into reading order (a Hebrew word comes out spelled right) but keeps the
  runs in the order the file stores them, which for these producers is left to right as seen. A line of Hebrew only from Chrome
  is right ("החלקה לפי התייעצות"); a line that mixes Hebrew with numbers and a shekel sign comes out with the runs reversed
  ("דקות45 ₪ 120 תספורת נשים" for "תספורת נשים 120 ₪ 45 דקות"); a Quartz line comes out with its words reversed
  ("מחירון - נועה סלון"), because Quartz stores each word as its own run. The characters on each page are all there and
  all right; their order is not. Layout mode and pdfminer give the visual (left to right as seen) character order: every
  Hebrew word comes out spelled backwards.
- **pdfminer.six** gives the same text for all three producers: the page as seen, left to right, letters in visual order
  ("ןוריחמ - העונ ןולס"). That is producer-independent, which is what makes a reordering step possible: applying the Unicode
  bidirectional algorithm to each such line (right-to-left base) gave the invented line exactly, 33 of 33.
- Speed on a 30-page, 60,000-character PDF of Latin text: pypdf 0.02 s, pdfminer.six 0.23 s (this machine, one run).

**Status, step 1: OPEN.** Neither library alone gives reading order for Hebrew PDFs. The way found that does (pdfminer.six plus
a bidirectional reordering) needs a second dependency for reading and a third for the reordering (python-bidi 0.6.12 was used
for the check; its PyPI page lists no licence), or our own reordering code, none named in T206's brief. It was checked on
three producers on one laptop only; Word and LibreOffice, the producers most Israeli price lists come from, were not
available and were not tried; the owner's samples (question 2) were not provided. Until decided, `parsing.py` uses pypdf plain
(the one the brief names), and `test_a_pdf_reads_in_reading_order` is `xfail(strict=True)` so the day it passes the test says so.

## Other facts, from the parsing tests
- pypdf opens a PDF encrypted with an empty user password after `reader.decrypt("")`; it returns
  `PasswordType.NOT_DECRYPTED` for a file that needs one (`file_encrypted`). The `crypto` extra is needed for AES.
- A DOCX has no pages. Explicit page breaks (`<w:br w:type="page"/>`, `pageBreakBefore`) end a page; none means page 1. Text in
  a run with `<w:vanish/>` and deleted text (`w:delText`) is left out: the owner cannot see it. Headers, footers, comments and
  text boxes outside the body are not read. A table is read row by row, cells joined with " | ".
- python-docx needs `_rels/.rels` and the content-type override for `word/document.xml` to open a package; a bare zip with
  `word/document.xml` is `file_unreadable`.
- A zip's central directory lists each part's size; `zipfile` never gives more than that, so the sum of the listed sizes (50 MB)
  and the part count (1,000) are checked before python-docx unpacks anything.
- Word's own password protection makes an OLE file holding an `EncryptedPackage` stream (UTF-16 name); that is `file_encrypted`.
  Any other OLE file (.doc, .xls) is `file_type_unsupported`.
- Text files: UTF-8 (with or without a byte order mark), UTF-16 with a byte order mark, else Windows-1255 (Hebrew bytes
  0xE0 to 0xFA are never valid UTF-8, so the order cannot misread one for the other). A CSV is told from prose by its rows: the
  first 50 non-empty lines all split into the same number, at least two, of fields by one of `,` `;` tab.
- Every text is NFC, with control, bidirectional and zero-width marks removed (Unicode categories C*, bar tab and line feed), so
  a hidden mark cannot hide an instruction or break a quote match.
- Parsing runs in a thread (`asyncio.to_thread`) under `asyncio.wait_for`; Python cannot kill the thread, so a hostile file can
  hold it past the limit (BEFORE_PILOT: a separate process).

## Owner's samples
Not provided at step 1 (the folder was empty on 2026-12-06). Outcome per sample, once checked, goes here: producer, pages,
read right or reversed. Never the text.
