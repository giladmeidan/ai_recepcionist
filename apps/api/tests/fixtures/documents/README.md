# Document fixtures (T206)

Invented Hebrew documents for the parsing tests (`apps/api/tests/documents/`). Nothing here is a real
business's text: the salon "סלון נועה" and everything in it is made up. `expected.json` is the text of
the three pages, in reading order; `make_fixtures.py` writes it, with every file below, from one source
(its `PAGES`). The generator is not run by any test or by CI; its header says what it needs.

The font in every PDF and the DOCX is DejaVu Sans (Bitstream Vera licence, free to embed), taken from the
file that matplotlib ships; no Apple or Microsoft font is embedded.

| File | Made with | Notes |
|---|---|---|
| `salon_chrome.pdf` | Google Chrome headless `--print-to-pdf` of an `dir="rtl"` HTML page, one `section` per page (producer string `Skia/PDF m158`) | 3 pages (one line with brackets). A browser's output, the commonest source of PDFs today |
| `salon_quartz.pdf` | macOS CoreText `CTLineDraw` into a `CGPDFContext` (producer `macOS ... Quartz PDFContext`), from `make_fixtures.py` through pyobjc | 3 pages. The system print path of a Mac (Pages, Preview and TextEdit export through it) |
| `salon_reportlab_visual.pdf` | ReportLab 5.1.3, the text first put in visual order with python-bidi (`get_display`), drawn right-aligned | 3 pages. Stands for software that stores Hebrew in visual order, an old habit |
| `salon_empty_password.pdf` | `salon_chrome.pdf` encrypted by pypdf 7.2.0, AES-256, user password empty, owner password set | Opens without a password, as many "protected against editing" files do |
| `salon_pages.docx` | python-docx 1.2.0, right-aligned bidi paragraphs, an explicit page break after page 1 and 2 | 3 pages by those breaks |
| `salon_utf8.txt` | the same lines, UTF-8 | One page; a text file has no pages |
| `salon_cp1255.txt` | the same lines, Windows-1255 (what Notepad saved before UTF-8) | |
| `salon_prices_utf8_bom.csv` | a small price table, UTF-8 with a byte order mark | One quoted field |

The files that only the refusals need (a scan, a password, a zip bomb, a photo, an XLSX) are built in
memory by `apps/api/tests/documents/support.py`, so no binary for them is committed.

Real documents: the owner's own samples (names removed) are used on one laptop, outside the repository,
and never committed, copied or quoted; only the outcome is recorded in
`docs/references/document-parsing.md`.
