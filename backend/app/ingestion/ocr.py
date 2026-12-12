"""Text recognition with Tesseract."""

import logging
import shutil

import pytesseract
from PIL import Image, ImageOps

from app.config import get_settings
from app.ingestion.blocks import clean

logger = logging.getLogger(__name__)


def available() -> bool:
    return get_settings().ocr_enabled and shutil.which("tesseract") is not None


def read_image(image: Image.Image) -> str:
    """Returns recognised text, keeping only words Tesseract is reasonably sure about."""
    if not available():
        return ""
    image = ImageOps.exif_transpose(image).convert("L")
    try:
        data = pytesseract.image_to_data(
            image,
            lang=get_settings().ocr_languages,
            output_type=pytesseract.Output.DICT,
            timeout=60,
        )
    except (RuntimeError, pytesseract.TesseractError):
        logger.warning("OCR failed for one image", exc_info=True)
        return ""
    lines: dict[tuple[int, int, int], list[str]] = {}
    for i, word in enumerate(data["text"]):
        if word.strip() and float(data["conf"][i]) >= 50:
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines.setdefault(key, []).append(word)
    output: list[str] = []
    previous: tuple[int, int] | None = None
    for (block, paragraph, _), words in lines.items():
        if previous not in (None, (block, paragraph)):
            output.append("")
        output.append(" ".join(words))
        previous = (block, paragraph)
    return clean("\n".join(output))
