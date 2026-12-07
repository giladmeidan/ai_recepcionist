"""T207 step 1, criterion 5: a page's HTML to the text a person sees. Dropped elements,
comments and attributes never reach the text; a table row is a line; a Hebrew page in
another charset is read."""

from aibos_api.modules.sources.html_text import read_html


def text(html: str, content_type: str = "text/html; charset=utf-8") -> str:
    return read_html(html.encode(), content_type).text


def test_what_a_person_cannot_see_is_dropped() -> None:
    page = """<!doctype html><html lang="he"><head><title>TITLE-WORDS</title>
    <meta name="description" content="META-WORDS">
    <style>.a{color:red}CSS-WORDS</style></head>
    <body>
    <script>var s = "SCRIPT-WORDS";</script>
    <noscript>NOSCRIPT-WORDS</noscript><template>TEMPLATE-WORDS</template>
    <svg><text>SVG-WORDS</text></svg><iframe>IFRAME-WORDS</iframe>
    <!-- COMMENT-WORDS --><?php echo "PI-WORDS" ?>
    <div hidden>HIDDEN-WORDS</div>
    <div style="color:red; DISPLAY : none">DISPLAYNONE-WORDS</div>
    <p style="visibility:hidden">VISIBILITY-WORDS</p>
    <img src="a.png" alt="ALT-WORDS" title="TITLE-ATTR-WORDS">
    <a href="/x" aria-label="ARIA-WORDS" data-x="DATA-WORDS">שלום <b>עולם</b>!</a>
    <input type="text" value="VALUE-WORDS" placeholder="PLACEHOLDER-WORDS">
    <p>VISIBLE one</p>after<!-- c -->tail
    </body></html>"""
    out = text(page)
    assert out == "שלום עולם!\nVISIBLE one\naftertail"
    assert "WORDS" not in out  # every marker above was in a dropped place


def test_rows_become_lines_and_cells_one_line_with_spaces() -> None:
    page = """<table><tr><th>שירות</th><th>מחיר</th></tr>
    <tr><td>תספורת נשים</td><td>180 ₪</td></tr>
    <tr><td>צבע</td><td>החל מ-350 ₪</td></tr></table>
    <p>שורה אחת<br>שורה שתיים</p><ul><li>א</li><li>ב</li></ul>"""
    assert text(page) == (
        "שירות מחיר\nתספורת נשים 180 ₪\nצבע החל מ-350 ₪\nשורה אחת\nשורה שתיים\nא\nב"
    )


def test_inline_markup_does_not_break_a_word_or_a_line() -> None:
    assert (
        text("<p>מספרת <span>דנה</span>,\n  <em>רמת   גן</em></p>")
        == "מספרת דנה, רמת גן"
    )


def test_the_charset_of_the_header_then_the_meta_then_utf8() -> None:
    hebrew = "<p>מחירון: תספורת 120 ₪</p>".replace("₪", 'ש"ח')
    cp1255 = hebrew.encode("windows-1255")
    assert read_html(cp1255, "text/html; charset=windows-1255").text == hebrew[3:-4]
    meta = (
        b'<html><head><meta charset="windows-1255"></head><body>'
        + cp1255
        + b"</body></html>"
    )
    assert read_html(meta, "text/html").text == hebrew[3:-4]
    legacy = b'<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-8">'
    assert (
        read_html(legacy + "<p>שלום</p>".encode("iso-8859-8"), "text/html").text
        == "שלום"
    )
    assert read_html("<p>שלום</p>".encode(), "text/html").text == "שלום"
    # A header that lies about the charset still wins; an unknown name is passed over.
    assert (
        read_html("<p>שלום</p>".encode(), "text/html; charset=nonsense").text == "שלום"
    )


def test_invisible_and_control_marks_are_cleaned_like_an_uploaded_file() -> None:
    assert text("<p>ש\u200bל\u202eום\x07</p>") == "שלום"


def test_links_are_every_visible_href_in_order_without_repeats() -> None:
    page = (
        '<a href=" /a ">1</a><a href="/b">2</a><a href="/a">3</a><a>4</a>'
        '<a href="">5</a>'
        '<div hidden><a href="/menu">m</a></div><script>var a="<a href=/no>"</script>'
        '<a href="mailto:x@y.example">m</a>'
    )
    assert read_html(page.encode()).links == ("/a", "/b", "mailto:x@y.example")


def test_broken_and_deep_html_does_not_fail() -> None:
    assert text("<div><p>one<p>two</div></span>three") == "one\ntwo\nthree"
    deep = "<div>" * 5_000 + "bottom" + "</div>" * 5_000
    assert isinstance(text(deep), str)  # no recursion error
    assert text("") == ""
    assert text("   ") == ""
