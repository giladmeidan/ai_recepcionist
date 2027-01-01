# Reading uploaded documents (PDF, DOCX, TXT, CSV) for T206

Last verified: 2026-12-06 (task T206 step 1: pypdf 7.2.0, pdfminer.six 20260107, python-bidi 0.6.12, python-docx 1.2.0, lxml 6.2.1, run on
the invented fixtures in `apps/api/tests/fixtures/documents/`; versions and licences read from PyPI JSON the same day; the reading process: 2027-01-01, task T378, on Linux)

## Use this when
Changing `apps/api/src/aibos_api/modules/sources/{parsing,parse_process,limits,chunking}.py`, adding a document type, or when a
suggestion's quote from a PDF does not match.

## Versions
- pypdf 7.2.0 (2026-11-26), BSD-3-Clause, Python >=3.10. The `crypto` extra brings `cryptography` (already in the lock).
  [PyPI pypdf](https://pypi.org/project/pypdf/)
- pdfminer.six 20260107, MIT, Python >=3.10; brings charset-normalizer. [PyPI pdfminer.six](https://pypi.org/project/pdfminer.six/)
- python-bidi 0.6.12 (2026-10-20), LGPL (classifier), Python >=3.10, a Rust extension with wheels. [PyPI python-bidi](https://pypi.org/project/python-bidi/)
- python-docx 1.2.0 (2025-06-16), MIT; lxml 6.2.1 (2026-11-30), BSD-3-Clause. [PyPI python-docx](https://pypi.org/project/python-docx/)
- Not used directly: chardet or charset-normalizer (the two text encodings we accept are tried in order, see below).

## Hebrew reading order in PDFs: the comparison
Three invented 3-page fixtures, 11 lines (a 12th, with brackets, was added after this table was measured), from three producers (Chrome's Skia/PDF, macOS Quartz, ReportLab with the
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

**Status, step 1: DECIDED (owner, 2026-12-06).** The text of a PDF is read with pdfminer.six and every line that holds
Hebrew is put in logical order with python-bidi (`reorder_line` in `parsing.py`); on the four invented PDFs (three producers
plus the empty-password copy) every page now equals the invented text, spaces collapsed. pypdf stays, for the part where it
earns its place and pdfminer.six does not: it opens the file first, so a password (`decrypt("")` says NOT_DECRYPTED) and the
page count (more than 30 is refused) are known in microseconds, before the 10-times slower text extraction starts. Dropping it
would mean re-testing both against pdfminer's own errors for no gain.
- Licences (PyPI, 2026-12-06): pdfminer.six 20260107 MIT; python-bidi 0.6.12 LGPL (the trove classifier "GNU Library or Lesser
  General Public License"; no licence field). We import it as an unmodified library on the server and ship nothing to users, which
  is the case LGPL allows; if a part of the product is ever distributed (an app, an on-premise build) this needs a second look.
  ADR-026 (written in step 2) must record both dependencies and this note.
- Rules used: a line without a Hebrew letter is left as pdfminer gives it (an English PDF is left-to-right already). A line with
  Hebrew is reordered with a right-to-left base. Brackets: Chrome and Quartz store the glyph as seen, so the reordering mirrors a
  pair twice; when the result has unbalanced brackets and swapping them balances it, they are swapped (`(עד גיל 12)` and
  `(ימים א'-ה')` are in the fixtures; ReportLab's visual copy needs no swap).
- Known limits, from a probe not in the fixtures: an English line with a Hebrew word in it (6 Hebrew letters, 7 Latin) comes out
  right from Chrome and wrong from Quartz and ReportLab, because they laid the line out with a different base direction and
  nothing in the file says which; an English-only line from a right-to-left page keeps its currency sign at the front. Both
  affect a quote, not the page's other lines: a quote that is not found on its page is dropped (step 3), never wrong.
- **Word and LibreOffice PDFs are untried** (not installed here), and the owner's samples (question 2) were not provided. The
  fixtures prove the method on three producers, not on every producer; the owner's real files are the check that is left.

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

## The reading process (T378, `parse_process.py`)
- A thread cannot be killed, so each file is read by a child process: `python -I`, an empty environment, a neutral
  folder, its own session, the file as its input, open to read only. At 20 s its process group is killed and it is
  waited for; what is left of its output is drained for 2 s at most.
- The parent takes nothing on the child's word: a strict schema, every page's text a cleaned text (`clean_text`), and no
  more pages without text than pages.
- `RLIMIT_FSIZE` 0: no file can grow (a write fails, because CPython ignores `SIGXFSZ`); pipes are not limited. macOS
  documents the same limit ([Apple's setrlimit(2)](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/setrlimit.2.html),
  the BSD page as published for iOS); not run on a Mac.
- The child limits itself before it reads: processor time 25 s, no core file, and on Linux `RLIMIT_AS` 512 MB
  ([setrlimit(2)](https://man7.org/linux/man-pages/man2/setrlimit.2.html)). macOS enforces no address-space limit.
  285 MB was the most an ordinary file needed.
- It dies with its parent: `PR_SET_PDEATHSIG` on Linux ([prctl(2)](https://man7.org/linux/man-pages/man2/prctl.2.html)),
  elsewhere a thread that watches the parent's id (run once, forced, on Linux; not tried on a Mac).
- Not used: a `ru_maxrss` watch (it starts at the parent's peak) and `preexec_fn`.

## Owner's samples
Not provided at step 1 (the folder was empty on 2026-12-06). Outcome per sample, once checked, goes here: producer, pages,
read right or reversed. Never the text.
