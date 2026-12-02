from pathlib import Path
import os
import sys

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

PROJECT_NAME = "PNG Nursing Council and Medical Board Online Regulatory Workforce Platform"
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "NDOH_regulatory_bodies.settings")

import django

django.setup()

from apps.dashboard.reports import build_monthly_analytics_payload

DOCS_DIR = BASE_DIR / "docs"
LOCAL_OUTPUT_PATH = DOCS_DIR / "NDOH_Regulatory_Bodies_Online_Workforce_System_Brief_Minister_Updated.docx"
EXTERNAL_OUTPUT_PATH = Path(r"c:\Users\timhi\OneDrive\Desktop\ParotOs\NDOH_Database\Briefs\march_briefs_2026\NDOH_Regulatory_Bodies_Online_Workforce_System_Brief_Minister_Updated.docx")


def set_default_font(document: Document):
    style = document.styles["Normal"]
    style.font.name = "Times New Roman"
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    style.font.size = Pt(11)

    for style_name in ["Title", "Heading 1", "Heading 2", "Heading 3"]:
        if style_name in document.styles:
            style = document.styles[style_name]
            style.font.name = "Times New Roman"
            style._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")


def add_bullet(document: Document, text: str):
    paragraph = document.add_paragraph(style="List Bullet")
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.add_run(text)


def add_table(document: Document, headers, rows):
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.rows[0].cells[0].paragraphs[0].runs
    for cell, text in zip(table.rows[0].cells, headers):
        cell.text = str(text)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
        for run in cell.paragraphs[0].runs:
            run.bold = True
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            cells[index].text = "" if value is None else str(value)
            cells[index].vertical_alignment = WD_ALIGN_VERTICAL.TOP
    return table


def chart_stream(title, rows, color):
    """Render a labelled, zero-based bar chart without temporary shared files."""
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont
    rows = list(rows)
    image = Image.new("RGB", (1500, 140 + max(len(rows), 1) * 64), "white")
    draw = ImageDraw.Draw(image)
    font_path = Path("C:/Windows/Fonts/arial.ttf")
    font = ImageFont.truetype(str(font_path), 24) if font_path.exists() else ImageFont.load_default(size=24)
    draw.text((24, 15), title, fill="#17324d", font=font)
    maximum = max([value for _, value in rows] + [1])
    for index, (label, value) in enumerate(rows):
        y = 75 + index * 64
        draw.text((24, y), str(label), fill="#17324d", font=font)
        width = round(value / maximum * 670)
        if width:
            draw.rectangle((600, y, 600 + width, y + 30), fill=color)
        draw.text((1290, y), f"{value:,}", fill="#17324d", font=font)
    if not rows:
        draw.text((24, 75), "No records available in this scope", fill="#17324d", font=font)
    draw.line((600, 65, 600, image.height - 35), fill="#999999", width=2)
    draw.text((600, image.height - 32), "0 | Count (each chart uses its own scale)", fill="#555555", font=font)
    stream = BytesIO()
    image.save(stream, format="PNG")
    stream.seek(0)
    return stream


def build_document():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from django.db import transaction
    from django.db.models import Q
    from apps.dashboard.reports import NURSING_TARGETS, MEDICAL_TARGETS
    from apps.workforce.models import PracticingLicenseRecord

    generated = datetime.now(ZoneInfo("Pacific/Port_Moresby")).strftime("%d %B %Y, %H:%M PNG time")
    # Collect all figures before laying out the document. No registry data is changed.
    with transaction.atomic():
        payload = build_monthly_analytics_payload()
        quality = {}
        for office, targets in [("nursing", NURSING_TARGETS), ("medical", MEDICAL_TARGETS)]:
            records = PracticingLicenseRecord.objects.filter(target_model__in=targets)
            quality[office] = []
            for label, field in [("Missing registration number", "registration_no"), ("Missing province", "province"), ("Missing gender", "gender")]:
                count = records.filter(Q(**{field: ""}) | Q(**{field + "__isnull": True}) | Q(**{field + "__regex": r"^\s+$"})).count()
                quality[office].append((label, count))

    doc = Document()
    set_default_font(doc)
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = Inches(0.65)
    section.left_margin = section.right_margin = Inches(0.7)
    doc.add_heading("MINISTER FOR HEALTH", 0)
    doc.add_heading("Regulatory workforce data and analytics brief", 1)
    doc.add_paragraph(PROJECT_NAME)
    doc.add_paragraph(f"Statistics extracted: {generated}")
    doc.add_paragraph("Purpose: inform decisions on the completeness, reliability and use of regulatory workforce data. Nursing Council and Medical Board results are presented separately throughout. Counts reflect the connected platform database at extraction; they are not a census of the national workforce.")
    doc.add_heading("1. Executive assessment and decisions requested", 1)
    for office in ("nursing", "medical"):
        data = payload[office]
        doc.add_paragraph(f"{data['label']}: {data['current_registry_total']:,} registry entries across the listed categories; {data['total_records']:,} historical licence and related activity records; {sum(row['count'] for row in data['application_rows']):,} applications. These measure different things and must not be added together.")
    doc.add_paragraph("Coverage alert: registry and historical activity datasets have different coverage. In particular, a small registry total alongside a large historical dataset requires source reconciliation before ministerial publication; historical rows must not be relabelled as registered practitioners.")
    doc.add_paragraph("The immediate priority is to complete source verification and resolve missing identifiers before using these records for workforce allocation. Endorse separate regulator data stewardship, a routine quality review, and reconciliation of employment and current licence evidence. The figures below show what is held electronically; approval, fitness to practise and current employment require their own evidence.")
    doc.add_heading("2. Scope and interpretation", 1)
    add_table(doc, ["Dataset", "What the count means"], [
        ["Registry entries", "Rows in each regulator's practitioner or graduand tables. A person may occur in more than one category; the sum is not a deduplicated people count."],
        ["Historical activity", "Imported licence, registration, payment and workforce-listing rows. One person can have multiple years or activities."],
        ["Applications", "Submitted application rows grouped by their current workflow status; not additional practitioners."],
        ["Active flag", "Registry is_active flag only. It does not establish current licence validity or employment."],
        ["Missing-data checks", "Blank, null or whitespace-only fields in historical activity. Issues overlap and must not be summed as affected people. Nonblank values may still be invalid."],
    ])
    doc.add_paragraph("Nursing scope: registered nurses, midwives, nurse aides and graduands. Medical scope: Medical Doctors and Community Health Workers in the current platform registry; historical analytics also include records classified as 'other'. This describes platform classification, and does not establish the legal jurisdiction or registration eligibility of an individual record. No combined regulator total is used.")

    for number, office, color in [(3, "nursing", "#007c70"), (4, "medical", "#245c96")]:
        doc.add_page_break()
        data = payload[office]
        doc.add_heading(f"{number}. {data['label']} ? current data position", 1)
        add_table(doc, ["Registry category", "Entries", "Active flag", "Latest record update"], [[r["label"], f"{r['current_count']:,}", f"{r['active_count']:,}", r["latest_updated"] or "Not captured"] for r in data["current_registry_rows"]])
        doc.add_picture(chart_stream("Registry entries by category", [(r["label"], r["current_count"]) for r in data["current_registry_rows"]], color), width=Inches(6.6))
        doc.add_paragraph("Source: live registry tables. Categories can overlap; graduands are a training pipeline, not evidence of licensed workforce availability.")
        doc.add_heading("Historical record activity and application processing", 2)
        mix = [(r["record_type"].replace("_", " ").title(), r["count"]) for r in data["record_type_rows"]]
        doc.add_picture(chart_stream("Historical activity by record type", mix, color), width=Inches(6.6))
        add_table(doc, ["Application status", "Application rows"], [[r["status"].replace("_", " ").title(), r["count"]] for r in data["application_rows"]] or [["No applications captured", 0]])
        doc.add_paragraph("Application status is a workflow measure. Historical record types describe captured activity and do not establish current practising status.")
        doc.add_heading("Data completeness and management implications", 2)
        doc.add_picture(chart_stream("Missing fields in historical activity records", quality[office], "#b2642a"), width=Inches(6.6))
        add_table(doc, ["Quality check", "Missing rows", "Share of historical rows"], [[label, count, f"{count / data['total_records']:.1%}" if data["total_records"] else "Not applicable (no historical rows)"] for label, count in quality[office]])
        doc.add_paragraph("Missing registration numbers constrain identity reconciliation; missing province constrains geographic planning; missing gender limits demographic analysis. These checks do not measure the whole cleansing backlog or validated completion rate. Employment totals and workforce shortages cannot be inferred from these activity rows.")
        if office == "nursing":
            from apps.dashboard.nursing_report_coverage import append_nursing_coverage_docx
            append_nursing_coverage_docx(doc, data["nursing_source_coverage"])
        if office == "medical":
            from apps.dashboard.medical_report_coverage import append_medical_coverage_docx
            append_medical_coverage_docx(doc, data["medical_source_coverage"])
        doc.add_heading("Source freshness and coverage", 2)
        batch = data["latest_batch_row"] or {}
        add_table(doc, ["Source measure", "Latest available value"], [
            ["Statistics extraction", generated],
            ["Latest completed import", batch.get("completed_at") or "No completed import recorded"],
            ["Latest source file", batch.get("source_file_name") or "Not captured"],
            ["Processed rows in that batch", batch.get("processed_rows", "Not captured")],
        ])
        doc.add_paragraph("Extraction time is the time of this report, not the date all source records were verified. Processed import rows are not necessarily new people or completed cleansing cases. This brief excludes personal identifiers and case details.")

    doc.add_page_break()
    doc.add_heading("5. Processing and cleansing: from source to trusted statistics", 1)
    doc.add_paragraph("The following stages explain the required data pathway. Counts above describe current stored data; they do not certify that every record has completed all stages. Each regulator must retain its own review and approval responsibility.")
    add_table(doc, ["Stage", "Processing and control", "Evidence required to progress"], [
        ["1. Receive and scope", "Log workbook or paper source, date, owning regulator and coverage period; preserve the original.", "Source reference and Nursing Council or Medical Board classification."],
        ["2. Digitise and stage", "Scan paper or load spreadsheet rows into a review area; map columns and retain source-row references.", "Readable source and reconciled input, accepted, skipped and rejected row counts."],
        ["3. Standardise", "Trim whitespace; normalise dates, names, provinces, institutions and cadre labels. Preserve original values and record corrections.", "Consistent formats with ambiguous values flagged for review."],
        ["4. Validate completeness", "Check identifiers, mandatory fields, dates and supporting documents. Send missing or conflicting evidence to review.", "Missing-data checklist and correction evidence."],
        ["5. Reconcile identity", "Check repeated registration numbers and similar identities against the source. Distinguish duplicate rows from legitimate renewals or multiple qualifications.", "Documented review decision; no automatic merge based on name alone."],
        ["6. Verify and approve", "Authorised regulator staff verify credentials, application status and licence evidence against source documents.", "Recorded approval or outstanding query; import alone is not approval."],
        ["7. Publish and analyse", "Release verified registry updates; refresh separate regulator dashboards and timestamp reports.", "Reconciled totals, clear denominators and source freshness notes."],
        ["8. Monitor and correct", "Review new imports, unresolved issues and stale records; update employment and renewal evidence.", "Periodic quality review with owners, dates and an auditable correction trail."],
    ])
    doc.add_heading("6. Reporting priorities and follow-up", 1)
    for text in [
        "Each registrar should confirm source coverage, regulator classification and the meaning of active status before external publication.",
        "Assign correction owners for missing registration numbers, province and gender; report progress separately for each regulator.",
        "Reconcile source rows, rejected rows, duplicates and accepted updates for each import. Preserve legitimate historical renewals.",
        "Establish verified current licence and employment indicators before producing workforce supply estimates, vacancy claims or geographic staffing ratios.",
        "Repeat this extraction after approved corrections. Compare like-for-like scope and definitions; current data alone cannot establish an improvement trend.",
    ]:
        add_bullet(doc, text)
    doc.add_paragraph("Source note: registry models, regulator-filtered PracticingLicenseRecord activity, regulator-filtered Application statuses and latest completed DataImportBatch metadata. Graphs and tables use the same collected payload. Zero means no matching rows in this database; it does not prove no activity outside the platform.")
    LOCAL_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(LOCAL_OUTPUT_PATH)
    return LOCAL_OUTPUT_PATH, EXTERNAL_OUTPUT_PATH


if __name__ == "__main__":
    local_path, _ = build_document()
    print(local_path)
