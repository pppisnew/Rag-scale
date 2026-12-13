"""Stdlib HTML-to-Markdown extractor used as fallback when r.jina.ai is unavailable."""

import re
from html.parser import HTMLParser

_SKIP_TAGS = frozenset(
    {"script", "style", "nav", "aside", "header", "footer", "noscript", "svg", "button", "form"}
)
_BLOCK_TAGS = frozenset({"p", "div", "section", "blockquote", "ul", "ol", "table"})
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_TRAILING_GLYPH_RE = re.compile(r"(?:\s*[¶\u200b]|\s+#)+$")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def _detect_scope(html: str) -> str:
    lower = html.lower()
    if "<article" in lower:
        return "article"
    if "<main" in lower:
        return "main"
    if "<body" in lower:
        return "body"
    return "all"


class _HTMLToMarkdownParser(HTMLParser):
    def __init__(self, scope: str) -> None:
        super().__init__(convert_charrefs=True)
        self.scope = scope
        self.scope_depth = 1 if scope == "all" else 0
        self.skip_depth = 0
        self.in_title = False
        self.title_parts: list[str] = []
        self.in_pre = 0
        self.heading_level: int | None = None
        self.heading_buf: list[str] = []
        self.out: list[str] = []

    def _active(self) -> bool:
        return self.scope_depth > 0 and self.skip_depth == 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "title" and not self.title_parts:
            self.in_title = True
        if t == self.scope:
            self.scope_depth += 1
        if t in _SKIP_TAGS:
            self.skip_depth += 1
            return
        if not self._active():
            return
        self._open_active_tag(t)

    def _open_active_tag(self, t: str) -> None:
        if t == "pre":
            self.in_pre += 1
            if self.in_pre == 1:
                self.out.append("\n\n```\n")
            return
        if self.in_pre:
            return
        if t in _HEADING_TAGS:
            self.heading_level = int(t[1])
            self.heading_buf = []
        elif t == "li":
            self.out.append("\n* ")
        elif t == "br":
            self.out.append("\n")
        elif t == "code":
            self.out.append("`")
        elif t in _BLOCK_TAGS or t == "tr":
            self.out.append("\n\n" if t in _BLOCK_TAGS else "\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        if t in _SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if self._active():
            self._close_active_tag(t)
        if t == self.scope and self.scope_depth > 0:
            self.scope_depth -= 1

    def _close_active_tag(self, t: str) -> None:
        if t == "pre" and self.in_pre:
            self.in_pre -= 1
            if self.in_pre == 0:
                needs_nl = not (self.out and self.out[-1].endswith("\n"))
                self.out.append(("\n" if needs_nl else "") + "```\n\n")
            return
        if self.in_pre:
            return
        if t in _HEADING_TAGS and self.heading_level is not None:
            raw_h = " ".join("".join(self.heading_buf).split())
            clean_h = _TRAILING_GLYPH_RE.sub("", raw_h).strip()
            if clean_h:
                self.out.append(f"\n\n{'#' * self.heading_level} {clean_h}\n\n")
            self.heading_level = None
            self.heading_buf = []
        elif t == "code":
            self.out.append("`")
        elif t in _BLOCK_TAGS or t == "li":
            self.out.append("\n\n" if t in _BLOCK_TAGS else "\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "br" and self._active():
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title and not self.skip_depth:
            self.title_parts.append(data)
        if not self._active():
            return
        if self.in_pre:
            self.out.append(data)
        elif self.heading_level is not None:
            self.heading_buf.append(data)
        else:
            collapsed = re.sub(r"[ \t\r\n]+", " ", data)
            if collapsed:
                self.out.append(collapsed)


def html_to_markdown(html: str, fallback_title: str) -> tuple[str, str]:
    """Extract main/article HTML content into clean ATX Markdown and page title."""
    parser = _HTMLToMarkdownParser(_detect_scope(html))
    parser.feed(html)
    parser.close()
    title = " ".join("".join(parser.title_parts).split()) or fallback_title
    lines = [line.rstrip() for line in "".join(parser.out).splitlines()]
    body = _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(lines)).strip()
    return title, (body + "\n" if body else "")
