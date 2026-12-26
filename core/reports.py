"""Create-only document output, checked in memory before publishing."""

import csv
from io import BytesIO, StringIO
from pathlib import Path
from textwrap import wrap
from .documents import inspect_document
import re
from collections import Counter


def summarize(source: str, text: str) -> str:
    """Extract representative statements from a bounded preview, with source offsets."""
    pieces = [
        m
        for m in re.finditer(r"[^.!?\n]+[.!?]?", text)
        if m.group().strip()
        and not m.group().startswith(("Raw text and stored", "word/document", "ppt/slides", "xl/"))
    ]
    terms = [set(re.findall(r"\w{4,}", m.group().casefold())) for m in pieces]
    freq = Counter(t for group in terms for t in group)
    ranked = sorted(
        range(len(pieces)),
        key=lambda i: sum(freq[t] for t in terms[i]) / max(1, len(terms[i])) ** 0.5,
        reverse=True,
    )
    return (
        "Extractive summary • "
        + source
        + "\n"
        + "\n".join(
            f"[{pieces[i].start()}] {pieces[i].group().strip()[:220]}" for i in sorted(ranked[:4])
        )
    )


def generate(path: Path, text: str) -> str:
    buf = BytesIO()
    if path.suffix == ".docx":
        from docx import Document

        doc = Document()
        lines = text.splitlines()
        doc.add_heading(lines[0], 0)
        for line in lines[1:]:
            doc.add_paragraph(line)
        doc.save(buf)
    elif path.suffix == ".xlsx":
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        for row in csv.reader(StringIO(text)):
            if len(row) > 128:
                raise ValueError("Maximum 128 columns")
            sheet.append(
                ["'" + s if s.lstrip().startswith(("=", "-", "+", "@")) else s for s in row]
            )
        sheet.freeze_panes = "A2"
        if sheet.max_column == 2 and 3 <= sheet.max_row <= 101:
            values = [sheet.cell(i, 2).value for i in range(2, sheet.max_row + 1)]
            if all(re.fullmatch(r"\d{1,12}(\.\d{1,6})?", str(v)) for v in values):
                from openpyxl.chart import BarChart, Reference

                for i, v in enumerate(values, 2):
                    sheet.cell(i, 2).value = float(v)
                chart = BarChart()
                chart.add_data(
                    Reference(sheet, min_col=2, min_row=1, max_row=sheet.max_row),
                    titles_from_data=True,
                )
                chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=sheet.max_row))
                sheet.add_chart(chart, "D2")
        book.save(buf)
    elif path.suffix == ".pptx":
        from pptx import Presentation

        slides = Presentation()
        sections = text.split("\n---\n")
        if len(sections) > 32:
            raise ValueError("Maximum 32 slides")
        for section in sections:
            title, _, body = section.partition("\n")
            slide = slides.slides.add_slide(slides.slide_layouts[1])
            slide.shapes.title.text = title
            slide.placeholders[1].text = body
        slides.save(buf)
    elif path.suffix == ".pdf":
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.pagesizes import A4

        if not text.isascii():
            raise ValueError("Use DOCX for multilingual reports")
        pdf = Canvas(buf, pagesize=A4)
        y = 790
        for line in text.splitlines():
            for fragment in wrap(line, 78) or [""]:
                if y < 48:
                    pdf.showPage()
                    y = 790
                pdf.setFont("Courier", 10)
                pdf.drawString(46, y, fragment)
                y -= 15
        pdf.save()
    elif path.suffix in (".csv", ".md", ".txt"):
        if path.suffix == ".csv" and any(
            cell.lstrip().startswith(("=", "+", "-", "@"))
            for row in csv.reader(StringIO(text))
            for cell in row
        ):
            raise ValueError("Possible formula in CSV")
        buf.write(text.encode())
    else:
        raise ValueError("Unsupported document")
    data = buf.getvalue()
    with path.open("xb+") as out:
        out.write(data)
        out.seek(0)
        if out.read() != data:
            raise OSError("Document verification failed")
    return "Created " + path.name + "\n" + inspect_document(path)[:2000]
