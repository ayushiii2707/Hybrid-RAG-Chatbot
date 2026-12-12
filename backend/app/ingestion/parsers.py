"""Detects the file type from its content and parses it."""

import csv
import io
import re
import zipfile
from collections.abc import Callable
from pathlib import PurePath

from bs4 import BeautifulSoup, Tag
from PIL import Image, UnidentifiedImageError

from app.config import get_settings
from app.ingestion import ocr
from app.ingestion.blocks import Block, ParsedDocument, ParseError, clean, table_text
from app.ingestion.pdf import parse_pdf

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT_TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".csv": "text/csv",
}
MAX_UNZIPPED = 200 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 60_000_000


def detect_type(filename: str, data: bytes) -> str | None:
    """The browser's claimed type is ignored: content decides, the extension only refines text."""
    if data[:1024].lstrip().startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    suffix = PurePath(filename).suffix.lower()
    if data.startswith(b"PK\x03\x04"):
        return DOCX if suffix == ".docx" else None
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return None
    return TEXT_TYPES.get(suffix)


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse_text(data: bytes) -> ParsedDocument:
    parts = re.split(r"\n\s*\n", _decode(data).replace("\r\n", "\n"))
    return ParsedDocument([Block("text", text) for part in parts if (text := clean(part))])


def parse_markdown(data: bytes) -> ParsedDocument:
    blocks: list[Block] = []
    buffer: list[str] = []
    fenced = False

    def flush() -> None:
        raw = "\n".join(buffer).strip("\n")
        if raw.strip():
            lines = raw.splitlines()
            if len(lines) > 2 and all(line.strip().startswith("|") for line in lines):
                rows: list[list[str | None]] = [
                    list(re.split(r"(?<!\\)\|", line.strip().strip("|")))
                    for line in lines
                    if not re.fullmatch(r"[\s|:-]+", line)
                ]
                blocks.append(Block("table", table_text(rows)))
            else:
                # Code keeps its indentation; prose is normalised.
                code = raw.lstrip().startswith(("```", "~~~"))
                blocks.append(Block("text", raw if code else clean(raw)))
        buffer.clear()

    for line in _decode(data).replace("\r\n", "\n").split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            if not fenced:
                flush()
            buffer.append(line)
            if fenced:
                flush()
            fenced = not fenced
        elif fenced:
            buffer.append(line)
        elif match := re.match(r"(#{1,6})\s+(.+?)\s*#*$", line):
            flush()
            blocks.append(Block("heading", clean(match[2]), level=len(match[1])))
        elif not line.strip():
            flush()
        else:
            buffer.append(line)
    flush()
    return ParsedDocument(blocks)


def parse_html(data: bytes) -> ParsedDocument:
    soup = BeautifulSoup(data, "html.parser")
    for junk in soup(["script", "style", "nav", "footer", "noscript", "template", "svg", "form"]):
        junk.decompose()
    # Hidden text is a common place to plant instructions for language models.
    hidden = re.compile(r"display:\s*none|visibility:\s*hidden|font-size:\s*0", re.I)
    for tag in soup.find_all(lambda t: t.has_attr("hidden") or bool(hidden.search(str(t.get("style", ""))))):
        tag.decompose()
    blocks = []
    wanted = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "table", "dt", "dd"]
    for tag in soup.find_all(wanted):
        if not isinstance(tag, Tag) or tag.find_parent(["table", "li", "blockquote", "pre"]):
            continue
        if tag.name == "table":
            rows: list[list[str | None]] = [
                [cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"])]
                for row in tag.find_all("tr")
            ]
            block = Block("table", table_text(rows))
        elif re.fullmatch(r"h[1-6]", tag.name):
            block = Block("heading", clean(tag.get_text(" ", strip=True)), level=int(tag.name[1]))
        else:
            bullet = "- " if tag.name == "li" else ""
            block = Block("text", bullet + clean(tag.get_text(" ", strip=True)))
        if block.text.strip("- "):
            blocks.append(block)
    if not blocks:
        return parse_text(soup.get_text("\n").encode())
    return ParsedDocument(blocks)


def parse_csv(data: bytes) -> ParsedDocument:
    text = _decode(data)
    try:
        dialect: type[csv.Dialect] | str = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = "excel"
    rows: list[list[str | None]] = [list(row) for row in csv.reader(io.StringIO(text), dialect)]
    return ParsedDocument([Block("table", table_text(rows))] if rows else [])


def parse_docx(data: bytes) -> ParsedDocument:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError
    from docx.table import Table

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNZIPPED:
                raise ParseError("This Word file expands to an unreasonable size.")
        document = Document(io.BytesIO(data))
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError) as exc:
        raise ParseError("This Word file is damaged and could not be opened.") from exc
    blocks = []
    for item in document.iter_inner_content():
        if isinstance(item, Table):
            rows: list[list[str | None]] = [[cell.text for cell in row.cells] for row in item.rows]
            blocks.append(Block("table", table_text(rows)))
            continue
        text = clean(item.text)
        style = (item.style.name if item.style else "") or ""
        if match := re.match(r"Heading (\d)|Title", style):
            blocks.append(Block("heading", text, level=int(match[1] or 1)))
        else:
            blocks.append(Block("text", f"- {text}" if text and style.startswith("List") else text))
    return ParsedDocument([block for block in blocks if block.text])


def parse_image(data: bytes) -> ParsedDocument:
    if not ocr.available():
        raise ParseError("Reading images needs Tesseract, which is not installed on this server.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            text = ocr.read_image(image)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ParseError("This image is damaged or too large.") from exc
    return ParsedDocument([Block("text", text, 1)] if text else [])


_PARSERS: dict[str, Callable[[bytes], ParsedDocument]] = {
    "application/pdf": lambda data: parse_pdf(data, get_settings().max_pages_per_document),
    "text/plain": parse_text,
    "text/markdown": parse_markdown,
    "text/html": parse_html,
    "text/csv": parse_csv,
    DOCX: parse_docx,
    "image/png": parse_image,
    "image/jpeg": parse_image,
}


def parse(media_type: str, data: bytes) -> ParsedDocument:
    document = _PARSERS[media_type](data)
    if not any(block.text.strip() for block in document.blocks):
        raise ParseError("No readable text was found in this file.")
    return document
