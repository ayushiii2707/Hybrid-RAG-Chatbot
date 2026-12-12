"""Writes the evaluation documents that are not plain text: a PDF with tables, a Word file and a scan."""

import io
from pathlib import Path

from docx import Document as Word
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

CORPUS = Path(__file__).parent / "corpus"


def coffee_manual() -> bytes:
    buffer, styles = io.BytesIO(), getSampleStyleSheet()
    body, h1, h2 = styles["BodyText"], styles["Heading1"], styles["Heading2"]

    def footer(page, _):
        page.drawString(60, 25, f"Brightwell BX-200 User Manual  |  Page {page.getPageNumber()}")

    def steps(*lines):
        return [Paragraph(f"{n}. {line}", body) for n, line in enumerate(lines, start=1)]

    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.7, colors.black)])
    errors = [
        ["Code", "Meaning", "What to do"],
        ["E01", "Water tank empty", "Fill the tank and press Start"],
        ["E02", "Bean hopper empty", "Add beans and press Start"],
        ["E07", "Brew group blocked", "Switch off, remove and rinse the brew group"],
        ["E11", "Pump overheated", "Wait 25 minutes before using the machine again"],
        ["E14", "Grinder jammed", "Unplug the machine and contact service"],
    ]
    data = [
        ["Property", "Value"],
        ["Power", "1,450 W"],
        ["Pump pressure", "15 bar"],
        ["Water tank", "1.8 litres"],
        ["Bean hopper", "250 g"],
        ["Weight", "8.6 kg"],
    ]
    SimpleDocTemplate(buffer, pagesize=A4).build(
        [
            Paragraph("Brightwell BX-200 Coffee Machine", styles["Title"]),
            Paragraph("First use", h1),
            Paragraph("Remove all packing material and place the machine on a level, dry surface.", body),
            *steps(
                "Rinse the water tank and fill it to the MAX line.",
                "Set the water hardness in the menu under Settings, then Water.",
                "Run two empty brewing cycles without coffee.",
                "Discard the first three cups, because the grinder is still settling.",
            ),
            Paragraph("Making milk foam", h1),
            Paragraph("Use cold milk straight from the fridge, at about 5 degrees Celsius.", body),
            *steps(
                "Push the milk tube into the steam nozzle until it clicks.",
                "Place the other end of the tube in the milk.",
                "Press the Foam button and wait for the light to turn green.",
                "Rinse the nozzle for 10 seconds straight after use.",
            ),
            PageBreak(),
            Paragraph("Cleaning", h1),
            Paragraph("Descaling", h2),
            Paragraph(
                "Descale when the drop symbol lights up, or every 200 cups. Never use vinegar: it damages "
                "the seals. Descaling takes about 35 minutes.",
                body,
            ),
            *steps(
                "Empty the drip tray and the water tank.",
                "Pour 100 ml of descaling solution into the tank and fill it to the MAX line.",
                "Hold the Clean button for 5 seconds to start the programme.",
                "When the light blinks, refill the tank with fresh water and press Clean again.",
            ),
            Paragraph("Brew group", h2),
            Paragraph("Rinse the brew group under lukewarm water once a week, without detergent.", body),
            PageBreak(),
            Paragraph("Error codes", h1),
            Table(errors, style=grid),
            Paragraph("Technical data", h1),
            Table(data, style=grid),
            Paragraph("Service", h1),
            Paragraph(
                "Call +31 20 555 0142 on weekdays between 8:00 and 17:00. Have the serial number ready; "
                "it is printed under the drip tray.",
                body,
            ),
        ],
        onFirstPage=footer,
        onLaterPages=footer,
    )
    return buffer.getvalue()


def lease() -> bytes:
    word, buffer = Word(), io.BytesIO()
    word.add_heading("Rental agreement: 14 Alder Street, flat 3B", 0)
    for title, text in [
        (
            "Rent",
            "The monthly rent is 1,340 euros, due on the third working day of each month. It may be raised "
            "once a year, by no more than the consumer price index, with two months' written notice.",
        ),
        (
            "Deposit",
            "The tenant pays a deposit of 2,680 euros. The landlord returns it within 30 days after the "
            "keys are handed back, minus the cost of any damage beyond normal wear.",
        ),
        ("Pets", "One cat or one dog under 15 kilograms is allowed. Other animals need written permission."),
        (
            "Repairs",
            "The tenant pays for repairs up to 90 euros each. The landlord pays for everything above that, "
            "and for the heating system in all cases.",
        ),
        (
            "Ending the agreement",
            "The agreement runs for an unlimited period. The tenant can end it with one "
            "month's notice, the landlord with three months' notice.",
        ),
        (
            "Subletting",
            "Subletting the whole flat is not allowed. A single room may be sublet with permission.",
        ),
    ]:
        word.add_heading(title, 1)
        word.add_paragraph(text)
    word.save(buffer)
    return buffer.getvalue()


def warranty_scan() -> bytes:
    image, buffer = Image.new("RGB", (1500, 900), "white"), io.BytesIO()
    draw = ImageDraw.Draw(image)
    draw.text((80, 70), "WARRANTY CARD", fill="black", font=ImageFont.load_default(64))
    lines = [
        "Product: Tidewater TX-9 folding kayak",
        "The hull is covered for 36 months.",
        "Straps and zips are covered for 12 months.",
        "Damage caused by rocks is not covered.",
        "Claims: send a photo and the receipt to",
        "claims@tidewater.example within 14 days.",
    ]
    for row, line in enumerate(lines):
        draw.text((80, 220 + row * 95), line, fill="black", font=ImageFont.load_default(44))
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def load() -> dict[str, bytes]:
    """All documents, by file name."""
    files = {path.name: path.read_bytes() for path in sorted(CORPUS.iterdir()) if path.is_file()}
    return files | {
        "coffee-machine-manual.pdf": coffee_manual(),
        "rental-agreement.docx": lease(),
        "kayak-warranty.png": warranty_scan(),
    }
