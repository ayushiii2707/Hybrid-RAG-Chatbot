"""The common shape every file format is parsed into."""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


TITLE_LEVEL = 0  # above every heading, so each passage keeps the title of its document


class ParseError(Exception):
    """The file itself is the problem. The message is shown to the user."""


@dataclass
class Block:
    kind: Literal["heading", "text", "table", "image"]
    text: str
    page: int | None = None
    level: int = 0


@dataclass
class ParsedDocument:
    blocks: list[Block] = field(default_factory=list)
    page_count: int = 1


def clean(text: str) -> str:
    """Normalises encoding and whitespace. Wording is never altered: no spelling correction."""
    text = unicodedata.normalize("NFC", text).replace("\x00", "").replace("­", "").replace(" ", " ")
    for ligature, plain in {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}.items():
        text = text.replace(ligature, plain)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def estimate_tokens(text: str) -> int:
    """Close enough for sizing: about four characters a token, one per CJK character."""
    cjk = len(_CJK.findall(text))
    return cjk + -(-(len(text) - cjk) // 4)


def table_text(rows: list[list[str | None]]) -> str:
    """Writes each row as "column: value" pairs, one row per line.

    Small models lose track of columns in wide grids, and a row on its own still makes sense this way, both
    for search and when a long table is split.
    """
    cells = [[re.sub(r"\s+", " ", c or "").strip() for c in row] for row in rows]
    cells = [row for row in cells if any(row)]
    if not cells:
        return ""
    header, body = cells[0], cells[1:]
    named = len(header) > 1 and all(name and not re.fullmatch(r"[\d.,%$€£ -]+", name) for name in header)
    if not body or not named:
        return "\n".join("- " + "; ".join(filter(None, row)) for row in cells)
    return "\n".join(
        "- " + "; ".join(f"{name}: {value}" for name, value in zip(header, row, strict=False) if value)
        for row in body
    )
