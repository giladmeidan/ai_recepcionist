"""A web page's HTML to the text a person sees, and the links it holds (T207 step 1).
Pure: bytes in, text and links out.

A page is DATA, never instructions (invariant 9), and what a person cannot see must not
reach the model: `script`, `style`, `noscript`, `template`, `svg`, `iframe`, the `head`
(title and `meta`), `noframes`, comments, processing instructions, every element that is
`hidden`, `aria-hidden="true"`, a `dialog` that is not `open`, or styled `display:none`,
`visibility:hidden`, `opacity:0` or `font-size:0` (CSS comments and escapes in the style
are removed first, so `display:/**/none` and `d\\69splay:none` are read as what they
are), and EVERY attribute (`alt`, `title`, `aria-*`, `value`) are dropped. What cannot
be seen without a stylesheet is NOT dropped: text moved off screen, or hidden by a class
(ADR-027 says so; the prompt and the quote check are the defence for what is kept).
Block elements and table rows become lines. The text then goes through T206's
`clean_text`, the same cleaning an uploaded file's text gets.

The charset is the header's, else the page's `<meta>`, else UTF-8 (a Hebrew page in
windows-1255 is read). The parser is lxml's HTML parser with no network and no entity
loading; a tree deeper than `MAX_DEPTH` is not walked below that depth."""

import codecs
import re
from dataclasses import dataclass
from typing import Any

from lxml import etree, html  # type: ignore[import-untyped]  # no stubs

from aibos_api.modules.sources.parsing import clean_text

MAX_DEPTH = 200
MAX_LINKS_PER_PAGE = 500

_DROPPED = frozenset(
    {
        "head",
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "math",
        "iframe",
        "object",
        "embed",
        "canvas",
        "audio",
        "video",
        "noframes",
    }
)
_BLOCKS = frozenset(
    {
        "address", "article", "aside", "blockquote", "body", "caption", "dd",
        "details", "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure",
        "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
        "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody",
        "tfoot", "thead", "tr", "ul",
    }
)  # fmt: skip
_CELLS = frozenset({"td", "th"})
_HIDDEN_STYLE = re.compile(
    r"(?:display\s*:\s*none"
    r"|visibility\s*:\s*hidden"
    r"|opacity\s*:\s*0*(?:\.0*)?(?![0-9.])"  # 0, 0.0, .0 but not 0.5 or 0.01
    r"|font-size\s*:\s*0*(?:\.0*)?(?![0-9.])(?:[a-z%]*)(?![a-z0-9]))",
    re.IGNORECASE,
)
_CSS_COMMENT = re.compile(r"/\*.*?(?:\*/|$)", re.DOTALL)
# A CSS escape: a backslash and up to six hex digits (and one space that ends them), or
# a backslash and any one character.
_CSS_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\n\r\f]?|(.))", re.DOTALL)
_META_CHARSET = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.IGNORECASE
)
_HEADER_CHARSET = re.compile(
    r"charset\s*=\s*[\"']?\s*([A-Za-z0-9_.:-]+)", re.IGNORECASE
)
_SPACES = re.compile(r"[ \t\r\n\f\v ]+")
_BREAK = "\x00"  # a line break in the stream, before whitespace is collapsed


# The text encodings a page may name, WHATWG labels to the codec that reads them. Only
# these: Python also has codecs that are not text encodings (`base64`, `zlib`,
# `punycode`, `rot13`, `uu`), some of which raise and one of which runs in quadratic
# time on a page of a few megabytes. A name not here is passed over, as an unknown one
# always was.
_TEXT_ENCODINGS: dict[str, str] = {
    label: codec
    for codec, labels in {
        "utf-8": ("utf-8", "utf8", "unicode-1-1-utf-8"),
        "utf-8-sig": ("utf-8-sig",),
        "utf-16": ("utf-16",),
        "utf-16-le": ("utf-16le", "utf-16-le", "ucs-2"),
        "utf-16-be": ("utf-16be", "utf-16-be"),
        "cp1255": ("windows-1255", "cp1255", "x-cp1255"),
        "iso8859-8": ("iso-8859-8", "iso-8859-8-i", "iso8859-8", "hebrew", "logical"),
        "cp1252": (
            "windows-1252", "cp1252", "iso-8859-1", "iso8859-1", "latin1", "latin-1",
            "us-ascii", "ascii", "l1",
        ),
        "cp1256": ("windows-1256", "cp1256"),
        "iso8859-6": ("iso-8859-6", "arabic"),
        "cp1251": ("windows-1251", "cp1251"),
        "koi8-r": ("koi8-r", "koi8"),
        "cp1250": ("windows-1250", "cp1250"),
        "iso8859-2": ("iso-8859-2",),
        "cp1253": ("windows-1253", "cp1253"),
        "iso8859-7": ("iso-8859-7", "greek"),
        "cp1254": ("windows-1254", "cp1254"),
        "iso8859-9": ("iso-8859-9",),
        "iso8859-15": ("iso-8859-15",),
        "gbk": ("gbk", "gb2312", "gb18030"),
        "big5": ("big5",),
        "shift_jis": ("shift_jis", "shift-jis", "sjis"),
        "euc-jp": ("euc-jp",),
        "euc-kr": ("euc-kr",),
    }.items()
    for label in labels
}  # fmt: skip


@dataclass(frozen=True)
class HtmlPage:
    text: str
    links: tuple[str, ...]  # every `<a href>` as written, in order, without repeats


def decode_html(body: bytes, content_type: str) -> str:
    """The page as text: the header's charset, else a BOM, else `<meta>`, else UTF-8.
    A name Python does not know is passed over. Bad bytes become U+FFFD."""
    candidates: list[str] = []
    header = _HEADER_CHARSET.search(content_type)
    if header:
        candidates.append(header.group(1))
    if body.startswith(codecs.BOM_UTF8):
        candidates.append("utf-8-sig")
    elif body.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        candidates.append("utf-16")
    meta = _META_CHARSET.search(body[:4096])
    if meta:
        candidates.append(meta.group(1).decode("ascii"))
    candidates.append("utf-8")
    for name in candidates:
        label = _TEXT_ENCODINGS.get(name.strip().lower())
        if label is None:
            continue
        try:
            return body.decode(label, errors="replace")
        except (LookupError, UnicodeError):  # pragma: no cover
            continue
    raise AssertionError("utf-8 is always known")  # pragma: no cover


def _css_unescape(match: re.Match[str]) -> str:
    if match.group(1):
        code = int(match.group(1), 16)
        return chr(code) if 0 < code <= 0x10FFFF else "\ufffd"
    return str(match.group(2))


def _hidden(element: Any) -> bool:
    if element.get("hidden") is not None:
        return True
    if (element.get("aria-hidden") or "").strip().lower() == "true":
        return True
    if str(element.tag).lower() == "dialog" and element.get("open") is None:
        return True
    style = element.get("style")
    if style is None:
        return False
    style = _CSS_ESCAPE.sub(_css_unescape, _CSS_COMMENT.sub("", style[:2_000]))
    return _HIDDEN_STYLE.search(style) is not None


def read_html(body: bytes, content_type: str = "") -> HtmlPage:
    text = decode_html(body, content_type)
    # Re-encoded as UTF-8 and parsed as such, whatever the page said it was.
    parser = html.HTMLParser(
        encoding="utf-8",
        recover=True,
        remove_comments=True,
        remove_pis=True,
        no_network=True,
        huge_tree=False,
    )
    try:
        root = etree.fromstring(text.encode("utf-8"), parser)
    except (etree.XMLSyntaxError, ValueError):
        return HtmlPage(text="", links=())
    if root is None:
        return HtmlPage(text="", links=())
    stream: list[str] = []
    links: dict[str, None] = {}
    _walk(root, stream, links, 0)
    lines = "".join(stream).split(_BREAK)
    # Every block is one line; the empty lines that two touching blocks leave are not.
    kept = (_SPACES.sub(" ", line).strip() for line in lines)
    cleaned = "\n".join(line for line in kept if line)
    return HtmlPage(text=clean_text(cleaned), links=tuple(links))


def _walk(element: Any, stream: list[str], links: dict[str, None], depth: int) -> None:
    tag = element.tag
    if not isinstance(tag, str):  # a comment or an entity: nothing of it, not its tail
        return
    name = tag.lower()
    if name in _DROPPED or _hidden(element) or depth > MAX_DEPTH:
        return
    if name == "a" and len(links) < MAX_LINKS_PER_PAGE:
        href = element.get("href")
        if href and href.strip():
            links.setdefault(href.strip(), None)
    block = name in _BLOCKS or name == "br"
    if block:
        stream.append(_BREAK)
    if element.text:
        stream.append(element.text)
    for child in element:
        _walk(child, stream, links, depth + 1)
        if child.tail:  # the text after a child belongs to this element, even if the
            stream.append(child.tail)  # child itself was dropped
    if name in _CELLS:
        stream.append(" ")
    if block:
        stream.append(_BREAK)
