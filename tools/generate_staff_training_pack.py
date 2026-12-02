"""Render the staff training preparation Markdown as editable Word and PDF."""
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

SOURCE = Path(__file__).resolve().parents[1] / "docs/training/Staff_Training_Preparation_Pack.md"
OUTPUT = SOURCE.with_name("Staff_Training_Confirmed_8_9_October_2026")


def build():
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    doc = Document()
    section = doc.sections[0]
    section.header.paragraphs[0].text = "PNG Medical Board and PNG Nursing Council | Training preparation"
    section.footer.paragraphs[0].text = "Confirmed dates: 8?9 October 2026 | Session times and logistics pending"
    section.top_margin = section.bottom_margin = Inches(0.65)
    section.left_margin = section.right_margin = Inches(0.65)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="CellSmall", fontSize=8, leading=10, alignment=TA_LEFT))
    story = []

    def clean(text):
        return text.replace("`", "")

    def para(text, style="BodyText"):
        return Paragraph(escape(clean(text)), styles[style])

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [clean(c.strip()) for c in lines[i].strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append(cells)
                i += 1
            table = doc.add_table(rows=0, cols=len(rows[0]))
            table.style = "Light Shading Accent 1"
            for row in rows:
                for cell, value in zip(table.add_row().cells, row):
                    cell.text = value
            pdf_table = Table([[para(c, "CellSmall") for c in row] for row in rows],
                              colWidths=[499 / len(rows[0])] * len(rows[0]), repeatRows=1,
                              hAlign="LEFT")
            pdf_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dde8f0")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#aab8c2")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.extend([pdf_table, Spacer(1, 9)])
            doc.add_paragraph()
            continue
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            title = line.lstrip("# ")
            doc.add_heading(title, level=min(level, 3))
            story.append(para(title, "Heading" + str(min(level, 3))))
        elif line.startswith("- "):
            doc.add_paragraph(clean(line[2:]), style="List Bullet")
            story.append(para("• " + line[2:]))
        elif line.strip():
            doc.add_paragraph(clean(line))
            story.append(para(line))
        else:
            story.append(Spacer(1, 5))
        i += 1
    doc.save(OUTPUT.with_suffix(".docx"))

    def footer(canvas, document):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(48, 24, "Training: 8?9 October 2026 | Times and logistics pending")
        canvas.drawRightString(A4[0] - 48, 24, str(document.page))

    SimpleDocTemplate(str(OUTPUT.with_suffix(".pdf")), pagesize=A4,
                      rightMargin=48, leftMargin=48, topMargin=40, bottomMargin=40,
                      title="PNG Medical Board and PNG Nursing Council Staff Training Preparation").build(
                          story, onFirstPage=footer, onLaterPages=footer)
    print(OUTPUT.with_suffix(".docx"))
    print(OUTPUT.with_suffix(".pdf"))


if __name__ == "__main__":
    build()
