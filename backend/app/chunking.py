"""Turn PDFs and Markdown into overlapping, citation-ready chunks.

Every chunk remembers where it came from: a page range for PDFs, a heading
path ("Authentication > Password Strength Controls") for Markdown. That is what
lets the answer cite "NIST CSF 2.0, p. 12" instead of an opaque chunk id.
"""

from __future__ import annotations

import io
import re
from bisect import bisect_right
from dataclasses import dataclass

from pypdf import PdfReader


@dataclass
class Chunk:
    index: int
    content: str
    page_start: int | None = None
    page_end: int | None = None
    section: str | None = None

    @property
    def location(self) -> str:
        if self.page_start is not None:
            if self.page_end and self.page_end != self.page_start:
                return f"pp. {self.page_start}-{self.page_end}"
            return f"p. {self.page_start}"
        return self.section or ""


# ---------------------------------------------------------------------------
# Generic overlapping window splitter
# ---------------------------------------------------------------------------

_BREAKS = ("\n\n", ". ", "? ", "! ", "; ", "\n", " ")


def _find_break(text: str, start: int, end: int) -> int:
    """Best place to cut text[start:end]: a paragraph, then sentence, then word
    boundary, searched only in the last third of the window so chunks stay
    close to the target size."""
    floor = start + (end - start) * 2 // 3
    for sep in _BREAKS:
        pos = text.rfind(sep, floor, end)
        if pos != -1:
            return pos + len(sep)
    return end


def split_spans(text: str, size: int, overlap: int) -> list[tuple[int, int]]:
    """Return (start, end) character spans of overlapping windows over text."""
    if overlap >= size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")
    spans: list[tuple[int, int]] = []
    n = len(text)
    start = 0
    while start < n:
        end = min(start + size, n)
        if end < n:
            end = _find_break(text, start, end)
        spans.append((start, end))
        if end >= n:
            break
        nxt = max(end - overlap, start + 1)
        # Start the next window on a word boundary rather than mid-word.
        space = text.find(" ", nxt, end)
        start = space + 1 if space != -1 else nxt
    return spans


def _clean(text: str) -> str:
    text = text.replace("­", "")  # soft hyphens
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def extract_pdf_pages(data: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(data))
    return [_clean(page.extract_text() or "") for page in reader.pages]


def chunk_pdf(data: bytes, size: int, overlap: int) -> tuple[list[Chunk], int]:
    """Chunk a PDF. Windows may cross page breaks; each chunk records the
    first and last page it touches. Returns (chunks, page_count)."""
    pages = extract_pdf_pages(data)
    parts: list[str] = []
    page_offsets: list[int] = []  # char offset where each page starts
    pos = 0
    for text in pages:
        page_offsets.append(pos)
        parts.append(text)
        pos += len(text) + 2  # the "\n\n" joiner
    full = "\n\n".join(parts)

    def page_at(offset: int) -> int:
        return bisect_right(page_offsets, offset)  # 1-based page number

    chunks: list[Chunk] = []
    for start, end in split_spans(full, size, overlap):
        content = full[start:end].strip()
        if len(content) < 40:  # page furniture, blank pages
            continue
        # Skip leading/trailing whitespace when deciding which pages we touch.
        lead = len(full[start:end]) - len(full[start:end].lstrip())
        trail = len(full[start:end]) - len(full[start:end].rstrip())
        chunks.append(
            Chunk(
                index=len(chunks),
                content=content,
                page_start=page_at(start + lead),
                page_end=page_at(max(start + lead, end - trail - 1)),
            )
        )
    return chunks, len(pages)


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _markdown_sections(text: str) -> list[tuple[str, str]]:
    """Split Markdown into (heading path, body) pairs, ignoring '#' lines that
    sit inside fenced code blocks."""
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    body: list[str] = []
    in_fence = False

    def path() -> str:
        return " > ".join(title for _, title in stack)

    def flush() -> None:
        content = "\n".join(body).strip()
        if content:
            sections.append((path(), content))
        body.clear()

    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        m = None if in_fence else _HEADING.match(line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
        else:
            body.append(line)
    flush()
    return sections


def _pack_subsections(sections: list[tuple[str, str]], size: int) -> list[tuple[str, str]]:
    """Keep each heading together with its sub-sections when they fit in one chunk.

    Splitting at every heading leaves fragments: a two-line "MFA Fatigue"
    intro in one chunk and its "Mitigations" list in another, neither of which
    matches a question about the topic well. A heading whose whole subtree fits
    becomes one chunk; otherwise its own text is emitted and each sub-section
    is packed the same way. Only a heading's descendants are merged into it,
    never its siblings, so its heading path stays an accurate citation for
    everything in the chunk. Sub-headings are kept inline as context.

    `sections` are (heading path, body) pairs in document order."""
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(sections):
        path, body = sections[i]
        j = i + 1
        while j < len(sections) and sections[j][0].startswith(path + " > "):
            j += 1  # sections[i+1:j] is this heading's subtree
        parts = [_clean(body)]
        for sub_path, sub_body in sections[i + 1 : j]:
            parts.append(f"{sub_path.split(' > ')[-1]}\n{_clean(sub_body)}")
        whole = "\n\n".join(parts)
        if len(whole) <= size:
            out.append((path, whole))
        else:
            out.append((path, _clean(body)))
            out.extend(_pack_subsections(sections[i + 1 : j], size))
        i = j
    return out


def chunk_markdown(text: str, size: int, overlap: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section, body in _pack_subsections(_markdown_sections(text), size):
        for start, end in split_spans(body, size, overlap):
            content = body[start:end].strip()
            if len(content) < 40:
                continue
            chunks.append(Chunk(index=len(chunks), content=content, section=section or None))
    return chunks


def markdown_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m and len(m.group(1)) == 1:
            return m.group(2).strip()
    return fallback
