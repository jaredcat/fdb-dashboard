"""Readable email bodies: HTML and plain text turned into a small tree of safe blocks.

The browser builds elements from this tree, so no markup, style, or image from
the sender reaches the page.
"""

import itertools
import re
import urllib.parse
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

LIMIT = 100_000
HTML_LIMIT = 1_000_000
MAX_DEPTH = 80
MAX_NESTING = 6
LONG_URL = 72
LINE, PARA = 1, 2
SEPARATOR = " · "

Block = dict[str, Any]
Inline = str | dict[str, Any]

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
DROPPED = {
    "script",
    "style",
    "title",
    "template",
    "svg",
    "noscript",
    "iframe",
    "object",
    "select",
    "textarea",
    "xml",
    "audio",
    "video",
    "canvas",
    "map",
}
HEAD_ONLY = {"meta", "link", "base", "style", "title", "script", "noscript", "xml"}
RAW_SKIP = {"script", "style", "textarea", "title", "noscript", "xml"}
RAW_OPEN = re.compile(r"<(script|style|textarea|title|noscript)\b[^>]*>", re.IGNORECASE)
STRUCT_TAG = re.compile(
    r"</?(?:p|div|table|thead|tbody|tfoot|tr|td|th|br|h[1-6]|blockquote|ul|ol|li|hr|"
    r"section|article|header|footer|body|html|center|pre)\b",
    re.IGNORECASE,
)
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCKS = {
    "address",
    "article",
    "aside",
    "center",
    "dd",
    "details",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figure",
    "figcaption",
    "footer",
    "form",
    "header",
    "main",
    "nav",
    "section",
    "summary",
    "tbody",
    "thead",
    "tfoot",
    "caption",
    "tr",
    "td",
    "th",
    "li",
}
STRUCTURE = BLOCKS | HEADINGS | {"p", "table", "ul", "ol", "blockquote", "pre", "hr"}
MARKS = {
    "b": "strong",
    "strong": "strong",
    "i": "em",
    "em": "em",
    "cite": "em",
    "u": "u",
    "ins": "u",
    "s": "s",
    "strike": "s",
    "del": "s",
    "code": "code",
    "tt": "code",
    "kbd": "code",
}
CELLS = {"td", "th"}
TABLE_PARTS = {"tbody", "thead", "tfoot"}
QUOTE_CLASSES = {
    "gmail_quote",
    "gmail_quote_container",
    "yahoo_quoted",
    "protonmail_quote",
    "moz-cite-prefix",
    "zmail_extra",
    "gmail_extra",
}
# These start a quoted reply that runs to the end of the email.
REPLY_IDS = {"divrplyfwdmsg", "appendonsend", "mail-editor-reference-message-container"}

INVISIBLE = re.compile("[\u00ad\u034f\u200b\u2060\ufeff\u180e]")
PADDING = re.compile("(?:[\u200c\u200d\u200e\u200f][\\s\u00a0]*){3,}")
SPACE = re.compile(r"[\s\u00a0\u2007\u202f]+")
URL = re.compile(r"""(?:https?://|(?<![\w@./-])www\.)[^\s<>"'`\u200b]+""", re.IGNORECASE)
LABEL_URL = re.compile(
    r"^(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(?::\d+)?([/?#]\S*)?$", re.IGNORECASE
)
LENGTH = re.compile(r"^(-?\d*\.?\d+)(px|pt|em|rem)?")
RULE = re.compile(r"^([-=_*~#])\1{4,}$")
BULLET = re.compile(r"^\s*[-*•·▪◦]\s+(\S.*)$")
NUMBERED = re.compile(r"^\s*(\d{1,2})[.)]\s+(\S.*)$")
HEADER = re.compile(r"^\s*(?:from|to|cc|sent|date|subject|reply-to)\s*:", re.IGNORECASE)
WROTE = re.compile(r"^On\s.{8,240}\swrote:$", re.IGNORECASE)
ORIGINAL = re.compile(
    r"^[-_=*]{2,}\s*(?:original|forwarded)\s+message\s*[-_=*]{2,}$", re.IGNORECASE
)
FROM_LINE = re.compile(r"^\s*\*?from\s*:\*?\s*\S", re.IGNORECASE)
SENT_LINE = re.compile(r"^\s*\*?(?:sent|date)\s*:", re.IGNORECASE)
SUBJECT_LINE = re.compile(r"^\s*\*?subject\s*:", re.IGNORECASE)
MARKDOWN_LINK = re.compile(r"\[([^\[\]\n]{1,200})\]\((https?://[^\s()<>]+)\)")
IMAGE_URL = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|bmp)$", re.IGNORECASE)
LABEL_LINE = re.compile(r"^\[[^\[\]\n]{1,200}\]$")
SAME_MAILTO = re.compile(
    r"(?<![\w.+-])([\w.+-]{1,64}@[\w.-]{1,200}\w)\s*[<(\[]mailto:\1[>)\]]", re.IGNORECASE
)
SAME_URL = re.compile(r"(https?://[^\s<>()\[\]]+)\s*[<(\[](https?://[^\s<>()\[\]]+)[>)\]]")


def safe_url(value: str) -> str:
    """The address if it is an absolute web link, otherwise empty."""
    href = re.sub(r"[\t\r\n]", "", value).strip()
    if href.startswith("//"):
        href = "https:" + href
    try:
        parsed = urllib.parse.urlsplit(href)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            return href
    except ValueError:
        pass
    return ""


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")


def _same_site(one: str, other: str) -> bool:
    return one == other


def _short(url: str) -> str:
    if len(url) <= LONG_URL:
        return url
    shown = re.sub(r"^https?://(www\.)?", "", url, flags=re.IGNORECASE)
    if len(shown) <= LONG_URL:
        return shown
    return shown[: LONG_URL - 16] + "…" + shown[-12:]


def _trim_url(url: str) -> str:
    """Drop punctuation that ends the sentence around an address."""
    extra = {")": url.count(")") - url.count("("), "]": url.count("]") - url.count("[")}
    end = len(url)
    while end and (url[end - 1] in ".,;:!?*}" or extra.get(url[end - 1], 0) > 0):
        end -= 1
        if url[end] in extra:
            extra[url[end]] -= 1
    return url[:end]


def _clean(text: str) -> str:
    return PADDING.sub(" ", INVISIBLE.sub("", text))


@dataclass
class Span:
    text: str
    marks: tuple[str, ...] = ()
    href: str = ""
    link: int = 0


def _bare(url: str) -> str:
    return safe_url(url if "://" in url[:8] else "https://" + url)


def find_urls(text: str) -> list[str]:
    found = (_bare(_trim_url(match.group())) for match in URL.finditer(text))
    return [url for url in found if url]


class _Links:
    def __init__(self) -> None:
        self.count = 0

    def next(self) -> int:
        self.count += 1
        return self.count


def _linkify(span: Span, links: _Links) -> list[Span]:
    """Split bare web addresses out of a span."""
    if span.href:
        return [span]
    out: list[Span] = []
    text, start = span.text, 0
    for match in URL.finditer(text):
        label = _trim_url(match.group())
        href = _bare(label)
        if not href:
            continue
        begin, end = match.start(), match.start() + len(label)
        if text[begin - 1 : begin] in ("<", "[") and text[end : end + 1] in (">", "]"):
            begin, end = begin - 1, end + 1
            if begin > start and text[begin - 1].isalnum():
                out.append(Span(text[start:begin] + " (", span.marks))
                out.append(Span(label, span.marks, href, links.next()))
                out.append(Span(")", span.marks))
                start = end
                continue
        out.append(Span(text[start:begin], span.marks))
        out.append(Span(label, span.marks, href, links.next()))
        start = end
    out.append(Span(text[start:], span.marks))
    return [part for part in out if part.text]


def _text(spans: Iterable[Span]) -> str:
    return "".join(span.text for span in spans)


def _push(out: list[Inline], value: Inline) -> None:
    if isinstance(value, str) and out and isinstance(out[-1], str):
        out[-1] += value
    elif value:
        out.append(value)


def _marked(spans: list[Span], depth: int = 0) -> list[Inline]:
    out: list[Inline] = []
    index = 0
    while index < len(spans):
        span = spans[index]
        if len(span.marks) <= depth:
            _push(out, span.text)
            index += 1
            continue
        mark, end = span.marks[depth], index
        while end < len(spans) and spans[end].marks[depth : depth + 1] == (mark,):
            end += 1
        out.append({"tag": mark, "children": _marked(spans[index:end], depth + 1)})
        index = end
    return out


def _other_host(label: str, href: str) -> str:
    """The real host when a link's label names a different site."""
    match = LABEL_URL.match(label)
    if not match:
        return ""
    lowered = label.lower()
    if not (lowered.startswith(("http://", "https://", "www.")) or match.group(2)):
        return ""
    claimed, actual = match.group(1).lower().removeprefix("www."), _host(href)
    return "" if _same_site(claimed, actual) else actual


def _anchor(spans: list[Span]) -> list[Inline]:
    href, raw = spans[0].href, _text(spans)
    label = raw.strip()
    if not label:
        return [raw]
    marks = tuple(mark for mark in spans[0].marks if mark != "u")
    if _key(label) == _key(href):
        children = _marked([Span(_short(label), marks)])
    else:
        inner = [Span(s.text, tuple(m for m in s.marks if m != "u")) for s in spans]
        inner[0].text = inner[0].text.lstrip()
        inner[-1].text = inner[-1].text.rstrip()
        children = _marked([s for s in inner if s.text])
    node: dict[str, Any] = {"tag": "a", "href": href, "children": children}
    host = _other_host(label, href)
    if host:
        node["host"] = host
    lead = " " if raw[:1].isspace() else ""
    tail = " " if raw[-1:].isspace() else ""
    return [lead, node, tail]


def _inline(spans: list[Span], links: _Links) -> list[Inline]:
    spans = [part for span in spans for part in _linkify(span, links)]
    out: list[Inline] = []
    index = 0
    while index < len(spans):
        link, end = spans[index].link, index
        while end < len(spans) and spans[end].link == link:
            end += 1
        group = spans[index:end]
        for value in _anchor(group) if link else _marked(group):
            _push(out, value)
        index = end
    return out


def _strip(spans: list[Span]) -> list[Span]:
    spans = [Span(s.text, s.marks, s.href, s.link) for s in spans if s.text]
    first = next((i for i, span in enumerate(spans) if span.text.strip()), len(spans))
    spans = spans[first:]
    while spans and not spans[-1].text.strip():
        spans.pop()
    if spans:
        spans[0].text = spans[0].text.lstrip()
        spans[-1].text = spans[-1].text.rstrip()
    return spans


def _paragraph(lines: list[list[Span]], links: _Links, tag: str = "p") -> Block:
    children: list[Inline] = []
    for line in lines:
        if children:
            children.append({"tag": "br"})
        children.extend(_inline(line, links))
    return {"tag": tag, "children": children}


# ---------------------------------------------------------------- HTML tree


@dataclass
class Element:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict[str, str])
    children: list["Element | str"] = field(default_factory=list["Element | str"])
    style: dict[str, str] = field(default_factory=dict[str, str])
    nested: bool = False


def _style(value: str) -> dict[str, str]:
    style: dict[str, str] = {}
    for rule in value.lower().split(";"):
        name, colon, setting = rule.partition(":")
        if colon:
            style[name.strip()] = setting.replace("!important", "").strip()
    return style


def _length(value: str) -> float:
    match = LENGTH.match(value.strip())
    if not match:
        return 0
    number = float(match.group(1))
    return number * {"pt": 1.33, "em": 16, "rem": 16}.get(match.group(2) or "", 1)


def _hidden(element: Element) -> bool:
    style = element.style
    if "hidden" in element.attrs or element.attrs.get("aria-hidden") == "true":
        return True
    if style.get("display") == "none" or style.get("visibility") == "hidden":
        return True
    if style.get("mso-hide") == "all":
        return True
    clipped = style.get("overflow") == "hidden" and any(
        name in style and _length(style[name]) <= 1 for name in ("max-height", "height")
    )
    return clipped or style.get("opacity") in ("0", "0.0")


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("root")
        self.stack = [self.root]
        self.skipping = ""
        self.skip_depth = 0
        self.in_head = False

    def _close(self, names: set[str], within: set[str]) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            tag = self.stack[index].tag
            if tag in names:
                del self.stack[index:]
                return
            if tag in within:
                return

    def _implied(self, tag: str) -> None:
        if tag in STRUCTURE and tag not in ("li", "tr", *CELLS, *TABLE_PARTS):
            self._close({"p"}, {"table", "div", "li", "blockquote", "button", *CELLS})
        elif tag == "li":
            self._close({"li"}, {"ul", "ol", "table"})
        elif tag in CELLS:
            self._close(CELLS, {"tr", "table"})
        elif tag == "tr" or tag in TABLE_PARTS:
            self._close({"tr"}, {"table"})
        elif tag == "a":
            self._close({"a"}, {"table", *CELLS})

    def _skip(self, tag: str) -> bool:
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth += 1
                return True
            if self.skipping not in RAW_SKIP and (tag in STRUCTURE or tag in HEADINGS):
                self.skipping, self.skip_depth = "", 0
            else:
                return True
        if tag in DROPPED:
            self.skipping, self.skip_depth = tag, 1
            return True
        if tag == "head":
            self.in_head = True
            return True
        if self.in_head and tag not in HEAD_ONLY:
            self.in_head = False
        return self.in_head

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip(tag):
            return
        self._implied(tag)
        values = {name: value or "" for name, value in attrs}
        element = Element(tag, values, style=_style(values.get("style", "")))
        self.stack[-1].children.append(element)
        if tag == "table":
            for parent in self.stack:
                parent.nested = True
        if tag not in VOID and len(self.stack) < MAX_DEPTH:
            self.stack.append(element)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in DROPPED:
            return
        self.handle_starttag(tag, attrs)
        if tag not in VOID and tag != "p":
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth -= 1
                if not self.skip_depth:
                    self.skipping = ""
            return
        if tag == "head":
            self.in_head = False
        elif tag == "br":
            self.stack[-1].children.append(Element("br"))
        elif tag in ("body", "html"):
            return
        elif tag in CELLS or tag == "tr":
            self._close({tag}, {"table"})
        elif tag in ("p", "li", "div", "a"):
            self._close({tag}, {"table", *CELLS})
        else:
            self._close({tag}, {"table"} if tag != "table" else set())

    def handle_data(self, data: str) -> None:
        if self.skipping:
            return
        if self.in_head:
            if not data.strip():
                return
            self.in_head = False
        self.stack[-1].children.append(data)


# ---------------------------------------------------------------- HTML flow


@dataclass(frozen=True)
class Context:
    marks: tuple[str, ...] = ()
    href: str = ""
    link: int = 0
    keep_lines: bool = False
    depth: int = 0

    def but(self, **changes: Any) -> "Context":
        return Context(**{**self.__dict__, **changes})


class Flow:
    """Collects text into lines and paragraphs, holding breaks until text follows."""

    def __init__(self, links: _Links) -> None:
        self.links = links
        self.blocks: list[Block] = []
        self.lines: list[list[Span]] = []
        self.gap = 0
        self.tag = "p"

    def pause(self, gap: int) -> None:
        self.gap = max(self.gap, gap)

    def newline(self) -> None:
        self.gap = min(PARA, self.gap + 1)

    def _settle(self) -> None:
        if self.lines:
            if self.gap >= PARA:
                self.flush()
            elif self.gap == LINE:
                self.lines.append([])
        self.gap = 0

    def add(self, text: str, context: Context) -> None:
        if not text.strip():
            if self.lines and not self.gap and not _ends_space(self.lines[-1]):
                self.lines[-1].append(Span(" ", context.marks, context.href, context.link))
            return
        self._settle()
        if not self.lines:
            self.lines.append([])
        line = self.lines[-1]
        if not line or _ends_space(line):
            text = text.lstrip()
        line.append(Span(text, context.marks, context.href, context.link))

    def flush(self) -> None:
        lines = [line for line in map(_strip, self.lines) if line]
        if lines:
            self.blocks.append(_paragraph(lines, self.links, self.tag))
        self.lines = []

    def block(self, block: Block) -> None:
        self.flush()
        self.blocks.append(block)
        self.gap = 0

    def done(self) -> list[Block]:
        self.flush()
        return self.blocks


def _ends_space(line: list[Span]) -> bool:
    return bool(line) and line[-1].text.endswith(" ")


def _spacing(style: dict[str, str]) -> float:
    most = 0.0
    for name in ("margin", "padding"):
        parts = style.get(name, "").split()
        if parts:
            most = max(most, _length(parts[0]), _length(parts[2] if len(parts) > 2 else parts[0]))
        for side in ("top", "bottom"):
            most = max(most, _length(style.get(f"{name}-{side}", "")))
    return most


def _tight(element: Element) -> bool:
    if "mso" in element.attrs.get("class", "").lower():
        return True
    style = element.style
    return "margin" in style or ("margin-top" in style and "margin-bottom" in style)


def _gap(element: Element) -> int:
    if _spacing(element.style) >= 8:
        return PARA
    if element.tag in ("p", "div") and not _tight(element):
        return PARA
    return LINE


def _elements(element: Element) -> Iterator[Element]:
    return (child for child in element.children if isinstance(child, Element))


def _rows(table: Element) -> list[Element]:
    rows: list[Element] = []
    for child in _elements(table):
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in TABLE_PARTS:
            rows.extend(row for row in _elements(child) if row.tag == "tr")
    return rows


def _cells(row: Element) -> list[Element]:
    return [cell for cell in _elements(row) if cell.tag in CELLS]


def _colspan(cell: Element) -> int:
    try:
        span = int(str(cell.attrs.get("colspan", "1")).strip() or "1")
    except ValueError:
        span = 1
    return min(max(span, 1), 20)


def _cell(cell: Element, children: list[Block]) -> Block:
    block: Block = {"tag": cell.tag, "children": children}
    span = _colspan(cell)
    if span > 1:
        block["span"] = span
    return block


def _is_reply(element: Element) -> bool:
    if element.attrs.get("id", "").lower() in REPLY_IDS:
        return True
    top = element.style.get("border-top", "")
    if element.tag != "div" or "solid" not in top:
        return False
    return _header_block(_raw(element, 600).split("\n"), 0)


def _raw(element: Element | str, most: int = 2000) -> str:
    """Rough text of an element, for recognising its shape."""
    out: list[str] = []
    size = 0
    stack: list[Element | str] = [element]
    while stack and size < most:
        item = stack.pop()
        if isinstance(item, str):
            piece = SPACE.sub(" ", item)
            out.append(piece)
            size += len(piece.strip())
        elif item.tag == "br":
            out.append("\n")
        else:
            if item.tag in STRUCTURE:
                out.append("\n")
            stack.extend(reversed(item.children))
    return "\n".join(line.strip() for line in "".join(out).split("\n") if line.strip())


def _styled_marks(element: Element, context: Context) -> tuple[str, ...]:
    marks = list(context.marks)
    mark = MARKS.get(element.tag, "")
    weight = element.style.get("font-weight", "")
    if weight in ("normal", "400", "300") and mark == "strong":
        return tuple(m for m in marks if m != "strong")
    if not mark and element.tag in ("span", "font", "a", "div", "p", "td"):
        if weight in ("bold", "bolder", "600", "700", "800", "900"):
            mark = "strong"
        elif element.style.get("font-style") == "italic":
            mark = "em"
        if mark and element.tag in STRUCTURE and len(_raw(element, 200)) > 160:
            mark = ""
    if mark and mark not in marks:
        marks.append(mark)
    return tuple(marks)


def _single(blocks: list[Block]) -> bool:
    if len(blocks) != 1 or blocks[0]["tag"] != "p":
        return False
    children: list[Inline] = blocks[0]["children"]
    return not any(isinstance(c, dict) and c["tag"] == "br" for c in children)


class _Reader:
    def __init__(self, links: _Links, hide: bool = True) -> None:
        self.links = links
        self.hide = hide
        self.left = LIMIT
        self.cut = False
        self.reply_at = -1
        self.root = Flow(links)

    def walk(self, element: Element, flow: Flow, context: Context) -> None:
        for child in element.children:
            if self.left <= 0:
                self.cut = True
                return
            if isinstance(child, str):
                self.text(child, flow, context)
            elif not (self.hide and _hidden(child)):
                self.element(child, flow, context)

    def text(self, text: str, flow: Flow, context: Context) -> None:
        text = _clean(text)
        if len(text) > self.left:
            text, self.cut = text[: self.left], True
        self.left -= len(text.strip())
        if not context.keep_lines:
            flow.add(SPACE.sub(" ", text), context)
            return
        for index, line in enumerate(text.replace("\r\n", "\n").split("\n")):
            if index:
                flow.newline()
            flow.add(SPACE.sub(" ", line), context)

    def inner(self, element: Element, context: Context) -> list[Block]:
        flow = Flow(self.links)
        self.walk(element, flow, context.but(depth=context.depth + 1))
        return flow.done()

    def element(self, element: Element, flow: Flow, context: Context) -> None:
        tag = element.tag
        if tag == "br":
            flow.newline()
        elif tag == "hr":
            flow.block({"tag": "hr"})
        elif tag == "img":
            alt = SPACE.sub(" ", _clean(element.attrs.get("alt", ""))).strip()
            if alt:
                flow.add(alt, context)
            elif context.href:
                flow.add(_short(context.href), context)
        else:
            self.content(element, flow, self.context(element, context))

    def context(self, element: Element, context: Context) -> Context:
        marks = _styled_marks(element, context)
        keep = context.keep_lines or element.style.get("white-space", "").startswith(
            ("pre-wrap", "pre-line", "break-spaces")
        )
        if element.tag == "a":
            href = safe_url(element.attrs.get("href", ""))
            if href:
                return context.but(marks=marks, href=href, link=self.links.next(), keep_lines=keep)
        if marks == context.marks and keep == context.keep_lines:
            return context
        return context.but(marks=marks, keep_lines=keep)

    def content(self, element: Element, flow: Flow, context: Context) -> None:
        tag = element.tag
        if flow is self.root and self.reply_at < 0 and _is_reply(element):
            flow.flush()
            self.reply_at = len(flow.blocks)
        classes = set(element.attrs.get("class", "").split())
        nested = context.depth < MAX_NESTING
        if nested and (tag == "blockquote" or classes & QUOTE_CLASSES):
            self.wrap(element, flow, context, "quote")
        elif tag in HEADINGS:
            self.heading(element, flow, context)
        elif tag == "pre":
            self.pre(element, flow)
        elif nested and tag in ("ul", "ol"):
            self.listing(element, flow, context)
        elif nested and tag == "table":
            self.table(element, flow, context)
        elif tag in STRUCTURE:
            self.boxed(element, flow, context)
        else:
            self.walk(element, flow, context)

    def wrap(self, element: Element, flow: Flow, context: Context, tag: str) -> None:
        blocks = _tidy(self.inner(element, context))
        if blocks:
            flow.block({"tag": tag, "children": blocks})

    def boxed(self, element: Element, flow: Flow, context: Context, gap: int = 0) -> None:
        gap = gap or _gap(element)
        flow.pause(gap)
        before = (len(flow.blocks), len(flow.lines), flow.gap)
        self.walk(element, flow, context)
        if before == (len(flow.blocks), len(flow.lines), flow.gap) and _spacer(element):
            gap = PARA
        flow.pause(gap)

    def heading(self, element: Element, flow: Flow, context: Context) -> None:
        flow.flush()
        flow.tag = "h"
        self.walk(
            element, flow, context.but(marks=tuple(m for m in context.marks if m != "strong"))
        )
        flow.flush()
        flow.tag = "p"

    def pre(self, element: Element, flow: Flow) -> None:
        text = _clean(_pre(element)).replace("\r\n", "\n").strip("\n")
        self.cut = self.cut or len(text) > self.left
        text = text[: max(self.left, 0)]
        self.left -= len(text)
        if text.strip():
            flow.block({"tag": "pre", "children": _inline([Span(text)], self.links)})

    def listing(self, element: Element, flow: Flow, context: Context) -> None:
        items: list[Block] = []
        for child in element.children:
            if isinstance(child, str) or child.tag not in ("li", "ul", "ol"):
                child = Element("li", children=[child])
            elif self.hide and _hidden(child):
                continue
            blocks = self.inner(child, context)
            if not blocks:
                continue
            if child.tag != "li" and items:
                items[-1]["children"].extend(blocks)
            else:
                items.append({"tag": "li", "children": blocks})
        if items:
            flow.block({"tag": element.tag, "children": items})

    def table(self, element: Element, flow: Flow, context: Context) -> None:
        if not element.nested and element.attrs.get("role") not in ("presentation", "none"):
            grid = self.grid(element, context)
            if grid:
                flow.block({"tag": "table", "children": grid})
                return
        flow.pause(PARA)
        self.layout(element, flow, context)
        flow.pause(PARA)

    def grid(self, element: Element, context: Context) -> list[Block]:
        rows = [row for row in map(_cells, _rows(element)) if row]
        if not _tabular(rows):
            return []
        width = max(sum(_colspan(cell) for cell in row) for row in rows)
        grid: list[Block] = []
        for row in rows:
            cells = [_cell(cell, self.inner(cell, context)) for cell in row]
            if len(cells) == 1:
                cells[0]["span"] = max(cells[0].get("span", 1), width)
            grid.append({"tag": "tr", "children": cells})
        return grid

    def layout(self, element: Element, flow: Flow, context: Context) -> None:
        for child in element.children:
            if isinstance(child, str):
                self.text(child, flow, context)
            elif self.hide and _hidden(child):
                continue
            elif child.tag in TABLE_PARTS:
                self.layout(child, flow, context)
            elif child.tag == "tr":
                self.row(child, flow, context)
            else:
                self.element(child, flow, context)

    def row(self, row: Element, flow: Flow, context: Context) -> None:
        cells = [c for c in _cells(row) if not (self.hide and _hidden(c))]
        sizes = {id(c): len(_raw(c, 200)) for c in cells}
        filled = [c for c in cells if sizes[id(c)] or _linked_image(c)]
        if len(filled) > 1 and all(sizes[id(c)] <= 60 for c in filled):
            parts = [part for c in filled if (part := self.inner(c, self.context(c, context)))]
            if len(parts) > 1 and all(_single(part) for part in parts):
                flow.block({"tag": "p", "children": _joined(parts)})
                return
        if not filled and any(_spacer(c) for c in (row, *cells)):
            flow.pause(PARA)
        kept = {id(c) for c in filled}
        for child in row.children:
            if not (isinstance(child, Element) and child.tag in CELLS):
                self.walk(Element("g", children=[child]), flow, context)
            elif id(child) in kept:
                gap = max(_gap(child), _gap(row), PARA if sizes[id(child)] > 100 else LINE)
                self.boxed(child, flow, self.context(child, context), gap)


def _joined(parts: list[list[Block]]) -> list[Inline]:
    out: list[Inline] = []
    for index, part in enumerate(parts):
        if out:
            _push(out, " " if plain(parts[index - 1]).endswith(":") else SEPARATOR)
        for child in part[0]["children"]:
            _push(out, child)
    return out


def _linked_image(element: Element, linked: bool = False) -> bool:
    if element.tag == "img":
        return linked and bool(element.attrs.get("alt", "").strip())
    linked = linked or element.tag == "a"
    return any(_linked_image(child, linked) for child in _elements(element))


def _spacer(element: Element) -> bool:
    if _length(element.attrs.get("height", "") or element.style.get("height", "")) >= 8:
        return True
    if element.tag in ("div", "p"):
        return bool(element.children) and not any(
            child.tag not in ("br", "o:p", "span") for child in _elements(element)
        )
    return False


def _row_width(row: list[Element]) -> int:
    return sum(_colspan(cell) for cell in row)


def _tabular(rows: list[list[Element]]) -> bool:
    wide = [row for row in rows if _row_width(row) > 1]
    if not wide:
        return False
    if any(cell.tag == "th" for row in rows for cell in row):
        return True
    if (
        len(wide) < 2
        or len({_row_width(row) for row in wide}) != 1
        or max(len(row) for row in wide) > 8
    ):
        return False
    texts = [[_raw(cell, 300) for cell in row] for row in wide]
    if any(len(text) > 200 for row in texts for text in row):
        return False
    full = [row for row in texts if sum(1 for text in row if text) > 1]
    return len(full) >= 2 and len(full) * 2 >= len(wide) and not _navigation(wide)


def _navigation(rows: list[list[Element]]) -> bool:
    """Whether every filled cell is just a link, as in a menu."""
    for row in rows:
        for cell in row:
            text = _raw(cell, 300)
            if text and _link_text(cell) != text.replace("\n", ""):
                return False
    return True


def _link_text(element: Element) -> str:
    if element.tag == "a":
        return _raw(element, 300).replace("\n", "")
    return "".join(_link_text(child) for child in _elements(element))


def _pre(element: Element | str) -> str:
    if isinstance(element, str):
        return element
    if element.tag == "br":
        return "\n"
    return "".join(_pre(child) for child in element.children)


def _has_breaks(element: Element) -> bool:
    return any(
        child.tag == "br" or child.tag in STRUCTURE or _has_breaks(child)
        for child in _elements(element)
    )


def _all_links(element: Element) -> Iterator[str]:
    if element.tag == "a":
        href = safe_url(element.attrs.get("href", ""))
        if href:
            yield href
    for child in _elements(element):
        yield from _all_links(child)


# ---------------------------------------------------------------- shared shaping


def inline_text(children: Iterable[Inline], urls: bool = False) -> str:
    out: list[str] = []
    for child in children:
        if isinstance(child, str):
            out.append(child)
        elif child["tag"] == "br":
            out.append("\n")
        else:
            label = inline_text(child["children"], urls)
            href = child.get("href", "")
            if urls and href and label.rstrip("/") != href.rstrip("/"):
                same = _key(label) in (_key(href), _key(_short(href)))
                label = href if same else f"{label} ({href})"
            out.append(label)
    return "".join(out)


def _block_text(block: Block, urls: bool) -> str:
    tag = block["tag"]
    children = block.get("children", [])
    if tag == "hr":
        return "----------"
    if tag in ("p", "h", "pre"):
        return inline_text(children, urls)
    if tag in ("ul", "ol"):
        return "\n".join(
            (f"{n}. " if tag == "ol" else "- ") + plain(item["children"], urls)
            for n, item in enumerate(children, 1)
        )
    if tag == "table":
        return "\n".join(
            " | ".join(plain(cell["children"], urls) for cell in row["children"])
            for row in children
        )
    return plain(children, urls)


def plain(blocks: Iterable[Block], urls: bool = False) -> str:
    """Blocks as plain text, optionally spelling out each link's address."""
    return "\n\n".join(_block_text(block, urls) for block in blocks)


def shown_links(blocks: Iterable[Inline]) -> set[str]:
    found: set[str] = set()
    for node in blocks:
        if isinstance(node, dict):
            if "href" in node:
                found.add(node["href"])
            found |= shown_links(node.get("children", []))
    return found


def _tidy(blocks: list[Block]) -> list[Block]:
    """Drop rules at the edges and repeated rules."""
    out: list[Block] = []
    for block in blocks:
        if block["tag"] == "hr" and (not out or out[-1]["tag"] == "hr"):
            continue
        out.append(block)
    while out and out[-1]["tag"] == "hr":
        out.pop()
    return out


def _header_block(lines: list[str], index: int) -> bool:
    if index >= len(lines) or not FROM_LINE.match(lines[index]):
        return False
    near = lines[index + 1 : index + 8]
    return any(SENT_LINE.match(line) for line in near) and any(
        SUBJECT_LINE.match(line) for line in near
    )


def _starts_reply(lines: list[str], index: int) -> bool:
    line = lines[index].strip()
    if WROTE.match(line) or ORIGINAL.match(line) or _header_block(lines, index):
        return True
    following = lines[index + 1].strip() if index + 1 < len(lines) else ""
    return line.lower().startswith("on ") and bool(WROTE.match(f"{line} {following}"))


def _split_lines(block: Block) -> list[list[Inline]]:
    lines: list[list[Inline]] = [[]]
    children: list[Inline] = block["children"]
    for child in children:
        if isinstance(child, dict) and child["tag"] == "br":
            lines.append([])
        else:
            lines[-1].append(child)
    return lines


def _join_lines(lines: list[list[Inline]]) -> Block:
    children: list[Inline] = []
    for line in lines:
        if children:
            children.append({"tag": "br"})
        children.extend(line)
    return {"tag": "p", "children": children}


def _find_reply(blocks: list[Block]) -> int:
    """Index of the block that starts a quoted reply, splitting a paragraph if needed."""
    for index, block in enumerate(blocks):
        if block["tag"] == "quote" and all(b["tag"] in ("quote", "hr") for b in blocks[index:]):
            return index
        if block["tag"] != "p":
            continue
        lines = _split_lines(block)
        texts = [inline_text(line) for line in lines]
        ahead = [t for b in blocks[index + 1 : index + 6] for t in plain([b]).split("\n", 8) if t]
        every = texts + ahead[:8]
        for at in range(len(lines)):
            if _starts_reply(every, at):
                if not at:
                    return index
                blocks[index : index + 1] = [_join_lines(lines[:at]), _join_lines(lines[at:])]
                return index + 1
    return -1


def _fold(blocks: list[Block], at: int = -1) -> list[Block]:
    """Tuck a trailing quoted reply away, when there is a message above it."""
    blocks = list(blocks)
    if at < 0:
        at = _find_reply(blocks)
    if at <= 0:
        return _tidy(blocks)
    before: list[Block] = _tidy(blocks[:at])
    after: list[Block] = _tidy(blocks[at:])
    if not before or not after:
        return _tidy(blocks)
    if len(after) == 1 and after[0]["tag"] == "quote":
        after = after[0]["children"]
    return [*before, {"tag": "folded", "children": _unquote(after)}]


# ---------------------------------------------------------------- plain text


def _once(match: re.Match[str]) -> str:
    first, second = match.groups()
    return first if _key(first) == _key(second) else match.group()


def _plain_spans(text: str, links: _Links) -> list[Span]:
    text = SAME_URL.sub(_once, SAME_MAILTO.sub(r"\1", text))
    spans: list[Span] = []
    start = 0
    for match in MARKDOWN_LINK.finditer(text):
        href = safe_url(match.group(2))
        if href:
            spans.append(Span(text[start : match.start()]))
            spans.append(Span(match.group(1), (), href, links.next()))
            start = match.end()
    spans.append(Span(text[start:]))
    return [span for span in spans if span.text]


def _wrap_width(lines: list[str]) -> int:
    """The column a paragraph was hard-wrapped at, or 0."""
    sizes = [len(line) for line in lines[:-1]]
    if not sizes or max(len(line) for line in lines) > 100:
        return 0
    width = max(sizes)
    if width < 55:
        return 0
    near = sum(1 for size in sizes if size >= width - 22)
    return width if near * 2 >= len(sizes) or near >= 3 else 0


def _flows_on(line: str, following: str, width: int) -> bool:
    if len(line) < width - 22 or line.endswith(":") or HEADER.match(following):
        return False
    if BULLET.match(following) or NUMBERED.match(following) or HEADER.match(line):
        return False
    if following.startswith(("[", "(", "<", "http", "www.", ">")):
        return False
    if URL.fullmatch(line.split()[-1].strip("<>()[]")):
        return False
    return len(line) + 1 + len(following.split()[0]) > width - 6


def _pair_labels(lines: list[str]) -> list[str]:
    """Join a "[label]" line to the address alone on the next line."""
    out: list[str] = []
    for line in lines:
        url = line.strip("<>")
        if out and LABEL_LINE.match(out[-1]) and url.startswith("http") and URL.fullmatch(url):
            out[-1] += f"({url})"
        else:
            out.append(line)
    return out


def _reflow(lines: list[str]) -> list[str]:
    width = _wrap_width(lines)
    if not width:
        return _pair_labels(lines)
    out = [lines[0]]
    for previous, line in itertools.pairwise(lines):
        if _flows_on(previous, line, width):
            out[-1] += " " + line
        else:
            out.append(line)
    return _pair_labels(out)


def _loosen(lines: list[str]) -> list[list[str]]:
    """Give long lines that stand as whole paragraphs room of their own."""
    groups: list[list[str]] = [[]]
    for line in lines:
        last = groups[-1][-1] if groups[-1] else ""
        if last and not last.endswith(":") and max(len(line), len(last)) > 120:
            groups.append([])
        groups[-1].append(line)
    return groups


def _plain_list(lines: list[str], links: _Links) -> Block | None:
    if len(lines) < 2:
        return None
    bullets = [BULLET.match(line) for line in lines]
    if all(bullets):
        items = [m.group(1) for m in bullets if m]
        tag = "ul"
    else:
        numbers = [m for m in map(NUMBERED.match, lines) if m]
        if [int(m.group(1)) for m in numbers] != list(range(1, len(lines) + 1)):
            return None
        items, tag = [m.group(2) for m in numbers], "ol"
    return {
        "tag": tag,
        "children": [
            {"tag": "li", "children": [_paragraph([_plain_spans(item, links)], links)]}
            for item in items
        ],
    }


def _chunks(text: str) -> list[list[str]]:
    """Runs of lines between blank lines and rules; a rule is an empty run."""
    chunks: list[list[str]] = []
    run: list[str] = []
    for line in [*text.split("\n"), ""]:
        rule = bool(RULE.match(line.strip()))
        if line.strip() and not rule:
            run.append(line.rstrip())
            continue
        if run:
            chunks.append(run)
            run = []
        if rule:
            chunks.append([])
    return chunks


def _plain_blocks(text: str, links: _Links, depth: int = 0) -> list[Block]:
    blocks: list[Block] = []
    for chunk in _chunks(text):
        if not chunk:
            blocks.append({"tag": "hr"})
        elif depth < MAX_NESTING and all(line.lstrip().startswith(">") for line in chunk):
            quoted = "\n".join(line.lstrip()[1:].removeprefix(" ") for line in chunk)
            inner = _tidy(_plain_blocks(quoted, links, depth + 1))
            if inner and blocks and blocks[-1]["tag"] == "quote":
                blocks[-1]["children"].extend(inner)
            elif inner:
                blocks.append({"tag": "quote", "children": inner})
        else:
            lines = [line.strip() for line in chunk]
            listing = _plain_list(lines, links)
            if listing:
                blocks.append(listing)
                continue
            flowed = _reflow(lines)
            for group in _loosen(flowed) if flowed == lines else [flowed]:
                blocks.append(_paragraph([_plain_spans(line, links) for line in group], links))
    return blocks


def tidy_text(text: str) -> str:
    text = _clean(text.replace("\r\n", "\n").replace("\r", "\n"))
    return re.sub(r"\n[ \t\u00a0]*\n(?:[ \t\u00a0]*\n)+", "\n\n", text).strip()


# ---------------------------------------------------------------- entry points


@dataclass
class Body:
    text: str
    blocks: list[Block]
    text_links: list[str]
    body_links: list[str]
    shortened: bool = False


def _read(root: Element, hide: bool) -> tuple[list[Block], bool]:
    reader = _Reader(_Links(), hide)
    reader.walk(root, reader.root, Context(keep_lines=not _has_breaks(root)))
    return _fold(reader.root.done(), reader.reply_at), reader.cut


def _repair_markup(source: str) -> str:
    """Close raw-text tags that would otherwise swallow the rest of the email."""
    out: list[str] = []
    pos = 0
    while True:
        match = RAW_OPEN.search(source, pos)
        if not match:
            out.append(source[pos:])
            return "".join(out)
        tag = match.group(1).lower()
        out.append(source[pos : match.end()])
        rest = source[match.end() :]
        close = re.search(rf"</{tag}\s*>", rest, re.IGNORECASE)
        nxt = STRUCT_TAG.search(rest)
        if close and (not nxt or close.start() <= nxt.start()):
            end = match.end() + close.end()
            out.append(source[match.end() : end])
            pos = end
            continue
        cut = match.end() + nxt.start() if nxt else len(source)
        out.append(source[match.end() : cut])
        out.append(f"</{tag}>")
        pos = cut


def _strip_quote_prefix(line: list[Inline]) -> list[Inline]:
    text = inline_text(line)
    match = re.match(r"^\s*>\s?", text)
    if not match:
        return line
    remain = match.end()
    out: list[Inline] = []
    for child in line:
        if remain <= 0:
            out.append(child)
            continue
        if isinstance(child, str):
            if len(child) <= remain:
                remain -= len(child)
            else:
                out.append(child[remain:])
                remain = 0
        else:
            out.append(child)
    return out


def _unquote(blocks: list[Block]) -> list[Block]:
    """Drop leftover '>' markers from a folded plain-text reply."""
    cleaned: list[Block] = []
    for block in blocks:
        tag = block["tag"]
        if tag == "p":
            cleaned.append(_join_lines([_strip_quote_prefix(line) for line in _split_lines(block)]))
        elif tag in ("quote", "folded") or tag in ("ul", "ol", "li"):
            cleaned.append({**block, "children": _unquote(block.get("children", []))})
        else:
            cleaned.append(block)
    return cleaned


def from_html(source: str) -> tuple[list[Block], list[str], bool]:
    """(blocks, every link in the source, whether it was cut short)."""
    truncated = len(source) > HTML_LIMIT
    tree = _Tree()
    try:
        tree.feed(_repair_markup(source[:HTML_LIMIT]))
        tree.close()
    except AssertionError:  # Older Pythons give up on malformed markup.
        return [], [], False
    blocks, cut = _read(tree.root, True)
    if not blocks:
        blocks, cut = _read(tree.root, False)
    return blocks, list(dict.fromkeys(_all_links(tree.root))), cut or truncated


def from_text(text: str) -> list[Block]:
    return _fold(_plain_blocks(text, _Links()))


def _weight(text: str) -> int:
    return len(SPACE.sub("", URL.sub("", text)))


def _key(url: str) -> str:
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", url, flags=re.IGNORECASE).rstrip("/")


def _missing(links: Iterable[str], present: set[str]) -> list[str]:
    seen = {_key(url) for url in present}
    out: list[str] = []
    for url in links:
        if _key(url) not in seen:
            seen.add(_key(url))
            out.append(url)
    return out[:50]


def build(text: str, source: str) -> Body:
    """Choose and shape the body of an email from its plain and HTML parts."""
    text = tidy_text(text)
    blocks, links, cut = from_html(source) if source.strip() else ([], [], False)
    rich = plain(blocks)
    # An HTML part that is mostly images, or that failed to parse, says less.
    use_html = bool(blocks) and (not text or cut or _weight(rich) * 3 >= _weight(text[:LIMIT]))
    if not text and blocks:
        text = plain(blocks, urls=True)
    shortened = len(text) > LIMIT
    text = text[:LIMIT]
    if not use_html:
        blocks, cut = from_text(text), shortened
    every = [*links, *(u for u in find_urls(text) if not IMAGE_URL.search(u.partition("?")[0]))]
    in_text = [url for url in links if url not in text][:50]
    return Body(text, blocks, in_text, _missing(every, shown_links(blocks)), shortened or cut)
