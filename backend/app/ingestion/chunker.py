"""Splits a parsed document into passages that follow its structure."""

import re
from dataclasses import dataclass

from app.ingestion.blocks import TITLE_LEVEL, Block, ParsedDocument, estimate_tokens

_SENTENCE = re.compile(r"(?<=[.!?。！？])\s+(?=[\"'(\[]?[A-Z0-9぀-鿿])|\n+")


@dataclass
class Passage:
    text: str
    section: str
    page: int | None

    def search_text(self, title: str) -> str:
        """Adds where the passage comes from, so it can be found even when it doesn't say so itself."""
        context = " > ".join(part for part in (title, self.section) if part)
        return f"{context}\n\n{self.text}"


def _split_long(text: str, limit: int) -> list[str]:
    """Sentences, or fixed-size pieces where a single sentence is over the limit."""
    pieces = []
    for sentence in filter(None, (part.strip() for part in _SENTENCE.split(text))):
        if estimate_tokens(sentence) <= limit:
            pieces.append(sentence)
            continue
        words = sentence.split(" ")
        line = ""
        for word in words:
            while estimate_tokens(word) > limit:  # no spaces at all, such as base64 or CJK
                if line:
                    pieces.append(line)
                    line = ""
                pieces.append(word[:limit])
                word = word[limit:]
            if line and estimate_tokens(f"{line} {word}") > limit:
                pieces.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            pieces.append(line)
    return pieces


def readable_name(filename: str) -> str:
    """ "BX200_user-manual.pdf" -> "BX200 user manual", because search treats a file name as one long word."""
    return re.sub(r"[\s_.-]+", " ", filename.rsplit(".", 1)[0]).strip() or filename


def _split_table(text: str, limit: int) -> list[str]:
    """Between rows only. Each row carries its own column names."""
    parts: list[str] = []
    current: list[str] = []
    for row in text.split("\n"):
        if current and estimate_tokens("\n".join([*current, row])) > limit:
            parts.append("\n".join(current))
            current = []
        current.append(row)
    return [*parts, "\n".join(current)]


class _Builder:
    def __init__(self, limit: int, overlap: int) -> None:
        self.limit, self.overlap = limit, overlap
        self.passages: list[Passage] = []
        self.parts: list[str] = []
        self.page: int | None = None
        self.section = ""
        self.fresh = False  # whether the buffer holds anything beyond repeated overlap

    def flush(self, keep_overlap: bool = False) -> None:
        if not self.parts or not self.fresh:
            if not keep_overlap:
                self.parts = []
            return
        self.passages.append(Passage("\n".join(self.parts), self.section, self.page))
        tail: list[str] = []
        if keep_overlap:
            for part in reversed(self.parts):
                if estimate_tokens("\n".join([part, *tail])) > self.overlap:
                    break
                tail.insert(0, part)
        self.parts, self.fresh = tail, False

    def add(self, text: str, page: int | None, section: str) -> None:
        if self.parts and estimate_tokens("\n".join([*self.parts, text])) > self.limit:
            self.flush(keep_overlap=True)
            if estimate_tokens("\n".join([*self.parts, text])) > self.limit:
                self.parts = []
        if not self.fresh:
            self.page, self.section = page, section
        self.parts.append(text)
        self.fresh = True


def _starts_with_title(blocks: list[Block]) -> bool:
    """A first heading with no text of its own, followed by an equal one, names the whole document."""
    return (
        len(blocks) > 1
        and blocks[0].kind == blocks[1].kind == "heading"
        and blocks[0].level == blocks[1].level
    )


def chunk(document: ParsedDocument, limit: int, overlap: int) -> list[Passage]:
    builder = _Builder(limit, overlap)
    path: list[tuple[int, str]] = []
    small = limit // 4
    titled = _starts_with_title(document.blocks)
    for position, block in enumerate(document.blocks):
        if block.kind == "heading":
            level = TITLE_LEVEL if titled and position == 0 else block.level
            path = [entry for entry in path if entry[0] < level] + [(level, block.text)]
            if estimate_tokens("\n".join(builder.parts)) >= small:
                builder.flush()
            elif builder.fresh:
                # Too short to stand alone: keep going, with the new heading inline.
                builder.parts.append(block.text)
            continue
        section = " > ".join(text for _, text in path)
        _add_block(builder, block, section, limit)
    builder.flush()
    return builder.passages


def _add_block(builder: _Builder, block: Block, section: str, limit: int) -> None:
    if block.kind == "table":
        parts = _split_table(block.text, limit)
        if len(parts) > 1:
            builder.flush()
            builder.passages += [Passage(part, section, block.page) for part in parts]
            return
        builder.add(block.text, block.page, section)
    elif estimate_tokens(block.text) <= limit:
        builder.add(block.text, block.page, section)
    else:
        for piece in _split_long(block.text, limit):
            builder.add(piece, block.page, section)
