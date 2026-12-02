from pathlib import Path
import time

import fitz
import win32com.client
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(r"C:\projects\regulatoryNCMB\PNG_NC_MB")
OUT = ROOT / "docs" / "excel_data_collection_brief"
OUT.mkdir(parents=True, exist_ok=True)

FULL = Path(r"D:\work\FRomDell\ProjectApps\databasedocuments\spreadsheets\PROVISIONAL_AND_FULL_LICENSE_FROM_CATHERINE\PNG_Nursing_Council_Cleaned_Licence_Breakdown_Full_Licence.xlsx")
INTEGRATED = Path(r"D:\work\FRomDell\ProjectApps\databasedocuments\spreadsheets\Nursing_Council_Cleansed_data_current\PNG_Nursing_Council_Integrated_Dashboard_Model.xlsx")
CADRE = Path(r"D:\work\FRomDell\ProjectApps\databasedocuments\spreadsheets\Nursing_Council_Cleansed_data_current\PNG_Nursing_Council_Cadre_Breakdown.xlsx")

SCREENSHOTS = [
    (FULL, "Dashboard", "01_cleaned_licence_dashboard.png", "Cleaned licence dashboard", "Summarises provisional and full-licence records by year and institution, including source counts and deduplication outcomes."),
    (FULL, "Data_Quality", "02_data_quality_register.png", "Data-quality register", "Shows the rules and review outcomes used to identify missing, inconsistent or potentially duplicated source data."),
    (INTEGRATED, "Dashboard", "03_integrated_dashboard.png", "Integrated licence and ATP analytics dashboard", "Shows the lifecycle model: provisional licence, full licence and Authority to Practise (ATP), with data-quality indicators and analytical charts."),
    (INTEGRATED, "Data_Entry_Template", "04_data_entry_template.png", "Controlled data-entry template", "The structured sheet for data-entry officers to capture standardised information before the file is reviewed and imported."),
    (INTEGRATED, "Platform_Field_Map", "05_platform_field_map.png", "Platform field map", "Maps standardised workbook fields to their target platform/database fields so imports are consistent and traceable."),
    (INTEGRATED, "FHIR_NHWA_Map", "06_fhir_nhwa_map.png", "NHWA and FHIR mapping", "Links the collection structure with workforce reporting and interoperability concepts."),
    (CADRE, "Cadre_Breakdown", "07_cadre_breakdown.png", "Cadre breakdown", "Supports standardised nursing cadre classification and review of records that require a manual classification decision."),
]


def capture_workbook_sheets():
    excel = win32com.client.DispatchEx("Excel.Application")
    excel.Visible = False
    excel.DisplayAlerts = False
    excel.ScreenUpdating = False
    try:
        for workbook_path, sheet_name, image_name, _, _ in SCREENSHOTS:
            wb = excel.Workbooks.Open(str(workbook_path), UpdateLinks=0, ReadOnly=True, IgnoreReadOnlyRecommended=True)
            ws = wb.Worksheets(sheet_name)
            ws.Activate()
            # Print area gives dashboards and templates a purposeful view; otherwise use the used range.
            area = ws.Range(ws.PageSetup.PrintArea) if ws.PageSetup.PrintArea else ws.UsedRange
            # Cap exceptionally large source sheets to a readable heading-and-sample view.
            if area.Rows.Count > 80 or area.Columns.Count > 24:
                rows = min(max(area.Rows.Count, 1), 45)
                cols = min(max(area.Columns.Count, 1), 18)
                area = ws.Range(ws.Cells(1, 1), ws.Cells(rows, cols))
            original_print_area = ws.PageSetup.PrintArea
            ws.PageSetup.PrintArea = area.Address
            ws.PageSetup.Zoom = False
            ws.PageSetup.FitToPagesWide = 1
            ws.PageSetup.FitToPagesTall = 1
            pdf_path = OUT / f"{Path(image_name).stem}.pdf"
            ws.ExportAsFixedFormat(0, str(pdf_path), 0, True, False)
            pdf = fitz.open(pdf_path)
            page = pdf.load_page(0)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            out_path = OUT / image_name
            pix.save(out_path)
            pdf.close()
            pdf_path.unlink(missing_ok=True)
            ws.PageSetup.PrintArea = original_print_area
            wb.Close(SaveChanges=False)
            time.sleep(0.2)
    finally:
        excel.Quit()


def write_brief():
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.6); section.bottom_margin = Inches(0.6)
    section.left_margin = Inches(0.7); section.right_margin = Inches(0.7)
    doc.styles['Normal'].font.name = 'Aptos'; doc.styles['Normal'].font.size = Pt(10)
    doc.styles['Title'].font.name = 'Aptos Display'; doc.styles['Title'].font.color.rgb = RGBColor(0, 107, 92)
    doc.add_heading('PNG Nursing Council Data Collection Workbooks', 0)
    p = doc.add_paragraph('Guide for data-entry officers and update for Professor Michele Rumsey')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].font.size = Pt(15); p.runs[0].font.color.rgb = RGBColor(23, 54, 93)
    doc.add_paragraph('Purpose: provide a controlled, standardised collection process so Nursing Council provisional-licence, full-licence and ATP data can be reviewed, cleaned and imported efficiently into the main PNG Regulatory Bodies Online Platform database.')

    doc.add_heading('Update summary', 1)
    for item in [
        'The workbook set includes cleaned provisional and full-licence breakdowns, a cadre-classification workbook, an integrated licence and ATP analytics dashboard, and a written template guideline.',
        'The integrated model includes a dedicated Data_Entry_Template, platform field map, NHWA/FHIR mapping, validation lists and data-quality sheets to help staff capture information consistently.',
        'The dashboards provide an analytical view of the records and do not by themselves make data legally authoritative. Source evidence and staff review remain required before final regulatory action or platform promotion.',
        'The materials support a staged process: collect → validate → cleanse → review duplicates/missing fields → approve → import into the platform database → audit and report.',
    ]:
        doc.add_paragraph(item, style='List Bullet')

    doc.add_heading('Data-entry officer workflow', 1)
    steps = [
        ('1. Use the approved template', 'Enter new or corrected information only in the designated input fields and preserve workbook headers, validation lists, formulas and protected reference sheets.'),
        ('2. Capture the source faithfully', 'Record the source file/register reference, names, registration or practitioner identifiers, dates, licence stage, cadre, institution/facility and supporting evidence details.'),
        ('3. Standardise before submission', 'Use the provided categories, date formats and list values. Do not create new labels where a standard option already exists.'),
        ('4. Flag uncertainty', 'Leave values blank when unknown rather than guessing. Flag missing or conflicting information for the data-quality review queue.'),
        ('5. Review identity and duplicates', 'Check possible name, registration-number and practitioner-number matches before creating a new person or licence record.'),
        ('6. Submit for controlled import', 'A Registrar or authorised reviewer validates the file, resolves data-quality issues and approves the staged import into the central platform database.'),
    ]
    for heading, text in steps:
        doc.add_paragraph().add_run(heading + ': ').bold = True
        doc.paragraphs[-1].add_run(text)

    doc.add_heading('What the attached workbooks are for', 1)
    table = doc.add_table(rows=1, cols=2); table.style = 'Light Shading Accent 1'
    table.rows[0].cells[0].text = 'Workbook / component'; table.rows[0].cells[1].text = 'Use in the collection and import process'
    items = [
        ('Cadre breakdown workbooks', 'Classify Nursing Council records into consistent cadre categories and identify records needing manual review.'),
        ('Cleaned licence breakdown workbooks', 'Provide cleaned provisional and full-licence source data, institution/year summaries and data-quality issue registers.'),
        ('Integrated Dashboard Model', 'Combines the licence and ATP lifecycle data with analytical dashboards, validation lists, entry template, field maps and quality checks.'),
        ('Excel Template Guideline and Update', 'Provides instructions for using the approved template and maintaining a controlled data-entry process.'),
    ]
    for left, right in items:
        cells = table.add_row().cells; cells[0].text = left; cells[1].text = right

    doc.add_heading('Workbook screenshots and guide', 1)
    for num, (_, _, image_name, title, explanation) in enumerate(SCREENSHOTS, 1):
        doc.add_page_break()
        doc.add_heading(f'{num}. {title}', 1)
        doc.add_paragraph(explanation)
        image = OUT / image_name
        doc.add_picture(str(image), width=Inches(6.9))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_heading('How to use this sheet', 2)
        use = {
            '01_cleaned_licence_dashboard.png': 'Use the dashboard to understand the volume and distribution of cleaned records. It is a reporting and quality-assurance view; do not manually alter the analytical summary unless you are assigned to maintain it.',
            '02_data_quality_register.png': 'Use the register to identify data conditions requiring correction. Resolve issues in the designated source or entry workflow, then record the review outcome according to local procedures.',
            '03_integrated_dashboard.png': 'Use this dashboard for analysis and management reporting. Review the governance/data-quality notices before interpreting totals or treating identity groups as confirmed legal records.',
            '04_data_entry_template.png': 'This is the primary collection view for officers. Use standard headers and list values; retain all columns so the platform import map remains intact.',
            '05_platform_field_map.png': 'Use this map as the reference for which collection fields populate platform fields. Changes to the map must be controlled because they affect import integrity.',
            '06_fhir_nhwa_map.png': 'Use this sheet to understand how local collection fields align to workforce-reporting and interoperability concepts. It is a reference sheet, not a free-text entry sheet.',
            '07_cadre_breakdown.png': 'Use the classification rules when allocating a cadre. Send uncertain records to the unclassified review workflow rather than making an unsupported classification.',
        }[image_name]
        doc.add_paragraph(use)

    doc.add_page_break()
    doc.add_heading('Controls before platform import', 1)
    for text in [
        'Work from the latest approved workbook version and do not overwrite original source evidence.',
        'Do not modify formula, lookup, mapping or validation sheets unless formally authorised.',
        'Resolve or explicitly document missing identifiers, unclear dates, duplicate candidates and unclassified cadres.',
        'Keep an import log: source workbook/version, preparer, reviewer, date, number of records, issues resolved and import result.',
        'Import only through the approved platform workflow so the resulting records remain traceable and auditable.',
    ]:
        doc.add_paragraph(text, style='List Bullet')
    output = OUT / 'PNG_Nursing_Council_Excel_Data_Collection_Brief.docx'
    doc.save(output)
    return output


if __name__ == '__main__':
    capture_workbook_sheets()
    print(write_brief())
