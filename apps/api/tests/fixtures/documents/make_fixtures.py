# mypy: ignore-errors
"""Makes the invented Hebrew fixtures of T206 step 1. Not run by any test or by CI: the
fixtures are committed, this file says how each was made (and `README.md` beside it).

Needs a scratch environment, never a project dependency:

    uv venv /tmp/fx --python 3.12
    uv pip install --python /tmp/fx/bin/python reportlab==5.1.3 python-bidi \
        pyobjc-framework-Quartz "pypdf[crypto]==7.2.0" python-docx==1.2.0 \
        matplotlib   # only for the DejaVu Sans font file it ships
    /tmp/fx/bin/python make_fixtures.py <the DejaVuSans.ttf path>

Producers: Chrome headless (Skia/PDF), macOS Quartz (CoreText), reportlab with the text
stored in visual order (what some older Israeli software does). Chrome and Quartz need
macOS. Page 3 has a line with brackets: Chrome and Quartz store the mirrored bracket as
seen, ReportLab's python-bidi mirrors it differently, and the reader has to cope with
both. Every invented text is in `PAGES` below; `expected.json` is written from it.
"""

import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent

# The invented salon "סלון נועה". Three pages, so page numbers can be checked.
PAGES: list[list[str]] = [
    [
        "סלון נועה - מחירון",
        "תספורת נשים 120 ₪ 45 דקות",
        "תספורת גברים 80 ₪ 30 דקות",
        "צבע שורש החל מ-250 ₪",
        "החלקה לפי התייעצות",
    ],
    [
        "מדיניות ביטולים",
        "ביטול תור עד 24 שעות מראש ללא חיוב.",
        "שעות פעילות: ראשון עד חמישי 09:00-19:00, שישי 09:00-14:00, שבת סגור.",
    ],
    [
        "צוות",
        "נועה כהן - בעלים וצבעית ראשית",
        "טיפול חיזוק Olaplex 60 ₪",
        "תספורת ילדים (עד גיל 12) 70 ₪",
    ],
]


def chrome_pdf(font: Path, out: Path) -> None:
    pages = "".join(
        '<section dir="rtl" lang="he">'
        + "".join(f"<p>{line}</p>" for line in lines)
        + "</section>"
        for lines in PAGES
    )
    html = f"""<!doctype html><meta charset="utf-8"><style>
@font-face {{ font-family: Fx; src: url("file://{font}"); }}
body {{ font-family: Fx; font-size: 16pt; }}
section {{ break-after: page; }}
</style>{pages}"""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.html"
        src.write_text(html, encoding="utf-8")
        subprocess.run(
            [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={out}",
                f"file://{src}",
            ],
            check=True,
            capture_output=True,
        )


def quartz_pdf(font: Path, out: Path) -> None:
    import CoreText as CT
    import Quartz as Q
    from Foundation import NSURL, NSAttributedString

    CT.CTFontManagerRegisterFontsForURL(
        NSURL.fileURLWithPath_(str(font)), CT.kCTFontManagerScopeProcess, None
    )
    ct_font = CT.CTFontCreateWithName("DejaVu Sans", 16, None)
    width, height = 595.0, 842.0
    ctx = Q.CGPDFContextCreateWithURL(
        NSURL.fileURLWithPath_(str(out)), Q.CGRectMake(0, 0, width, height), None
    )
    for lines in PAGES:
        Q.CGPDFContextBeginPage(ctx, None)
        y = height - 80
        for text in lines:
            attrs = {CT.kCTFontAttributeName: ct_font}
            line = CT.CTLineCreateWithAttributedString(
                NSAttributedString.alloc().initWithString_attributes_(text, attrs)
            )
            w = CT.CTLineGetTypographicBounds(line, None, None, None)[0]
            Q.CGContextSetTextPosition(ctx, width - 60 - w, y)
            CT.CTLineDraw(line, ctx)
            y -= 30
        Q.CGPDFContextEndPage(ctx)
    Q.CGPDFContextClose(ctx)


def reportlab_visual_pdf(font: Path, out: Path) -> None:
    from bidi import get_display
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(TTFont("Fx", str(font)))
    pdf = canvas.Canvas(str(out), pagesize=(595, 842), invariant=1)
    for lines in PAGES:
        y = 760
        pdf.setFont("Fx", 16)
        for text in lines:
            # Visual order: the glyphs are stored left to right as they appear.
            pdf.drawRightString(535, y, get_display(text))
            y -= 30
        pdf.showPage()
    pdf.save()


def office_files() -> None:
    import docx
    from docx.enum.text import WD_BREAK

    d = docx.Document()
    for number, lines in enumerate(PAGES):
        for line in lines:
            p = d.add_paragraph()
            p.paragraph_format.alignment = 2
            p.add_run(line)
            p._p.get_or_add_pPr().append(
                p._p.makeelement(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}bidi",
                    {},
                )
            )
        if number < len(PAGES) - 1:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    d.save(HERE / "salon_pages.docx")
    flat = "\n".join(line for lines in PAGES for line in lines) + "\n"
    (HERE / "salon_utf8.txt").write_text(flat, encoding="utf-8")
    (HERE / "salon_cp1255.txt").write_bytes(flat.encode("cp1255"))
    csv_rows = [
        "שירות,מחיר,משך בדקות",
        "תספורת נשים,120,45",
        "תספורת גברים,80,30",
        'צבע שורש,"החל מ-250",90',
    ]
    (HERE / "salon_prices_utf8_bom.csv").write_bytes(
        ("\n".join(csv_rows) + "\n").encode("utf-8-sig")
    )


def encrypted_empty_password(src: Path, out: Path) -> None:
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter(clone_from=PdfReader(str(src)))
    w.encrypt(user_password="", owner_password="owner-secret", algorithm="AES-256")
    buf = io.BytesIO()
    w.write(buf)
    out.write_bytes(buf.getvalue())


def main(font: Path) -> None:
    chrome_pdf(font, HERE / "salon_chrome.pdf")
    quartz_pdf(font, HERE / "salon_quartz.pdf")
    reportlab_visual_pdf(font, HERE / "salon_reportlab_visual.pdf")
    encrypted_empty_password(
        HERE / "salon_chrome.pdf", HERE / "salon_empty_password.pdf"
    )
    office_files()
    expected = {
        "pages": [" ".join(lines) for lines in PAGES],
    }
    (HERE / "expected.json").write_text(
        json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
