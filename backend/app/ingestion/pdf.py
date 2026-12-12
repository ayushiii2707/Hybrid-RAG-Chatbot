"""PDF parsing: text with headings, tables, embedded images and scanned pages."""

import io
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from typing import Any

import pdfplumber
import pypdfium2 as pdfium
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException

from app.ingestion import ocr
from app.ingestion.blocks import TITLE_LEVEL, Block, ParsedDocument, ParseError, clean, table_text

SCANNED_PAGE_CHARS = 40
MIN_IMAGE_SHARE = 0.03  # ignore logos and icons
MAX_IMAGES_PER_PAGE = 8
DPI = 200


@dataclass
class _Line:
    text: str
    size: float
    bold: bool
    top: float
    bottom: float
    page: int
    page_height: float


def parse_pdf(data: bytes, max_pages: int) -> ParsedDocument:
    try:
        document = pdfplumber.open(io.BytesIO(data))
    except PdfminerException as exc:
        if exc.args and isinstance(exc.args[0], PDFPasswordIncorrect):
            raise ParseError("This PDF is password-protected.") from exc
        raise ParseError("This PDF is damaged and could not be opened.") from exc
    with document as pdf:
        count = len(pdf.pages)
        if count > max_pages:
            raise ParseError(f"This PDF has {count} pages; the limit is {max_pages}.")
        renderer = pdfium.PdfDocument(data) if ocr.available() else None
        pages: list[tuple[list[_Line], list[tuple[float, Block]]]] = []
        for number, page in enumerate(pdf.pages, start=1):
            pages.append(_read_page(page, number, renderer))
            page.close()  # frees the page's cached objects
        if renderer:
            renderer.close()

    lines = [line for page_lines, _ in pages for line in page_lines]
    body_size = statistics.median([ln.size for ln in lines for _ in range(len(ln.text) // 10 + 1)] or [10])
    repeated = _running_headers(lines, count)
    result = ParsedDocument(page_count=count)
    for page_lines, extras in pages:
        kept = [ln for ln in page_lines if _signature(ln) not in repeated]
        items = [(top, block) for top, block in _to_blocks(kept, body_size)] + extras
        result.blocks += [block for _, block in sorted(items, key=lambda item: item[0])]
    return result


def _read_page(page: Any, number: int, renderer: Any) -> tuple[list[_Line], list[tuple[float, Block]]]:
    extras: list[tuple[float, Block]] = []
    boxes = []
    for table in page.find_tables():
        rows = table.extract()
        if len(rows) >= 2 and max(len(r) for r in rows) >= 2 and (text := table_text(rows)):
            boxes.append(table.bbox)
            extras.append((table.bbox[1], Block("table", clean(text), number)))

    def outside_tables(obj: dict[str, Any]) -> bool:
        if obj.get("object_type") != "char":
            return True
        x, y = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
        return not any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes)

    lines = []
    for raw in page.filter(outside_tables).extract_text_lines(return_chars=True, x_tolerance_ratio=0.15):
        if not (text := clean(raw["text"])):
            continue
        chars = raw["chars"]
        bold = sum("bold" in c["fontname"].lower() for c in chars) > len(chars) * 0.8
        size = statistics.median(c["size"] for c in chars)
        lines.append(_Line(text, size, bold, raw["top"], raw["bottom"], number, float(page.height)))

    if renderer is not None:
        scanned = sum(len(ln.text) for ln in lines) < SCANNED_PAGE_CHARS and not extras
        extras += _read_images(page, number, renderer, scanned)
    return lines, extras


def _read_images(page: Any, number: int, renderer: Any, scanned: bool) -> list[tuple[float, Block]]:
    area = float(page.width * page.height)
    images = [i for i in page.images if i["width"] * i["height"] >= area * MIN_IMAGE_SHARE]
    # A page can also be a drawing with no text layer; only then is it worth a full render.
    drawing = scanned and bool(page.curves or page.rects or page.lines)
    if not images and not drawing:
        return []
    scale = DPI / 72
    bitmap = renderer[number - 1].render(scale=scale).to_pil()
    if scanned:
        text = ocr.read_image(bitmap)
        return [(0.0, Block("text", text, number))] if text else []
    found = []
    for image in images[:MAX_IMAGES_PER_PAGE]:
        box = (
            max(0, int(image["x0"] * scale)),
            max(0, int(image["top"] * scale)),
            min(bitmap.width, int(image["x1"] * scale)),
            min(bitmap.height, int(image["bottom"] * scale)),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        text = ocr.read_image(bitmap.crop(box))
        if len(text) >= 20:
            found.append((float(image["top"]), Block("image", f"Text in image: {text}", number)))
    return found


def _signature(line: _Line) -> tuple[str, int]:
    """Same wording (ignoring numbers) at the same height, as page headers and footers are."""
    return re.sub(r"\d+", "#", line.text.lower()), round(line.top / 5)


def _running_headers(lines: list[_Line], pages: int) -> set[tuple[str, int]]:
    if pages < 3:
        return set()
    margin = [ln for ln in lines if ln.top < ln.page_height * 0.12 or ln.bottom > ln.page_height * 0.88]
    seen = Counter(signature for signature, _ in {(_signature(ln), ln.page) for ln in margin})
    return {signature for signature, hits in seen.items() if hits >= max(3, pages * 0.5)}


def _heading_level(line: _Line, body_size: float) -> int:
    short = len(line.text) <= 100 and not line.text.endswith((".", ",", ";"))
    if not short or not re.search(r"[^\W\d_]", line.text):
        return 0
    ratio = line.size / body_size
    if ratio >= 1.5:
        return 1
    if ratio >= 1.15:
        return 2
    return 3 if line.bold and ratio >= 0.95 else 0


def _title(lines: list[_Line], body_size: float) -> _Line | None:
    """The first heading, if it is set larger than all the others. It then applies to the whole document."""
    headings = [line for line in lines if _heading_level(line, body_size)]
    if not headings or headings[0].page != 1:
        return None
    first, rest = headings[0], headings[1:]
    return first if rest and first.size > max(line.size for line in rest) * 1.05 else None


def _to_blocks(lines: list[_Line], body_size: float) -> list[tuple[float, Block]]:
    blocks: list[tuple[float, Block]] = []
    paragraph: list[_Line] = []

    def flush() -> None:
        if paragraph:
            text = "\n".join(ln.text for ln in paragraph)
            text = re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", text)  # word split across lines
            text = re.sub(r"\n(?![•▪●\-–*]|\(?\w{1,3}[.)]\s)", " ", text)  # keep list items apart
            blocks.append((paragraph[0].top, Block("text", clean(text), paragraph[0].page)))
            paragraph.clear()

    title = _title(lines, body_size)
    for line in lines:
        level = _heading_level(line, body_size)
        if level:
            level = TITLE_LEVEL if line is title else level
            flush()
            last = blocks[-1] if blocks else None
            close = last and last[1].kind == "heading" and last[1].level == level
            if last and close and line.top - last[0] < line.size * 1.5 and len(last[1].text) < 80:
                last[1].text += f" {line.text}"  # heading wrapped onto a second line
            else:
                blocks.append((line.top, Block("heading", line.text, line.page, level)))
            continue
        if paragraph and line.top - paragraph[-1].bottom > (line.bottom - line.top) * 0.9:
            flush()
        paragraph.append(line)
    flush()
    return blocks
