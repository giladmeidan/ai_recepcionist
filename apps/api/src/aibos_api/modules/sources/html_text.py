"""A web page's HTML to the text a person sees, and the links it holds (T207 step 1).
Pure: bytes in, text and links out.

A page is DATA, never instructions (invariant 9), and what a person cannot see must not
reach the model: `script`, `style`, `noscript`, `template`, `svg`, `iframe`, the `head`
(title and `meta`), comments, processing instructions, every element that is `hidden` or
styled `display:none` or `visibility:hidden`, and EVERY attribute (`alt`, `title`,
`aria-*`, `value`) are dropped. Block elements and table rows become lines. The text
then goes through T206's `clean_text`, the same cleaning an uploaded file's text gets.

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
    r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE
)
_META_CHARSET = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.IGNORECASE
)
_HEADER_CHARSET = re.compile(
    r"charset\s*=\s*[\"']?\s*([A-Za-z0-9_.:-]+)", re.IGNORECASE
)
_SPACES = re.compile(r"[ \t\r\n\f\v ]+")
_BREAK = "\x00"  # a line break in the stream, before whitespace is collapsed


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
        try:
            codecs.lookup(name)
        except LookupError:
            continue
        return body.decode(name, errors="replace")
    raise AssertionError("utf-8 is always known")  # pragma: no cover


def _hidden(element: Any) -> bool:
    if element.get("hidden") is not None:
        return True
    style = element.get("style")
    return style is not None and _HIDDEN_STYLE.search(style) is not None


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
