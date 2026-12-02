from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.util import Inches as PInches, Pt as PPt
from pptx.dml.color import RGBColor as PRGBColor


ROOT = Path(r"C:\projects\regulatoryNCMB\PNG_NC_MB")
SOURCE = Path(r"C:\Users\darre\Documents\PNG_Regulatory_Platform_Screenshots_20260818")
OUT = ROOT / "docs" / "prof_michelle_update_pack"
OUT.mkdir(parents=True, exist_ok=True)

SCREENS = [
    ("01_public_home.png", "Public home and portal selection"), ("02_login.png", "Secure sign-in"),
    ("03_overall_dashboard.png", "Overall dashboard and workforce totals"), ("04_production_readiness.png", "Production readiness dashboard"),
    ("05_nursing_council_dashboard.png", "Nursing Council operational dashboard"), ("06_medical_board_dashboard.png", "Medical Board operational dashboard"),
    ("07_workforce_flow.png", "Workforce flow and task statistics"), ("08_financial_forecast.png", "Financial forecast and receipt tracking"),
    ("09_staff_ai.png", "Staff AI registrar assistant"), ("10_documents_search.png", "Document repository"),
    ("11_complaints_icms.png", "Complaints and ICMS"), ("12_disciplinary_cases.png", "Disciplinary case workflow"),
    ("13_decision_register.png", "Regulatory decision register"), ("14_nhwa_workbooks.png", "NHWA web workbooks"),
    ("15_public_faqs.png", "Public FAQs"), ("16_public_forum.png", "Public forum"),
    ("17_public_map.png", "Institutions and facilities map"), ("18_records_hub.png", "Nursing Council records hub"),
    ("19_nursing_professionals.png", "Nursing professionals register"), ("20_duplicate_review_queue.png", "Duplicate review queue"),
    ("21_staff_notifications.png", "Staff inbox and chat"), ("22_nursing_forms.png", "Nursing Council forms"),
    ("23_medical_forms.png", "Medical Board forms"), ("24_public_register.png", "Public Nursing Register verification"),
    ("25_nurse_portal.png", "Nurse applicant portal"), ("26_graduand_portal.png", "Graduand applicant portal"),
    ("27_doctor_portal.png", "Doctor applicant portal"),
]

HIGHLIGHTS = [
    ("03_overall_dashboard.png", "Workforce and midwifery figures", "This dashboard displays cross-platform workforce totals, including the midwifery figure shown in the captured view. These are working figures from current registers and imports; they must be cleansed, reconciled and formally verified before publication or use as final official statistics."),
    ("05_nursing_council_dashboard.png", "Nursing Council operational indicators", "This view highlights Nursing Council public-register, ATP/practising, recognised-school, fitness-to-practise, decision and CPD indicators. All counts are operational dashboard values and remain subject to validation and cleansing."),
    ("07_workforce_flow.png", "Workflow statistics and task queue", "This screen shows current workflow volume, high-priority tasks, pending applications and missing-data reviews. It is used to manage work, not to certify final workforce statistics. The underlying records require review and data-quality resolution."),
    ("08_financial_forecast.png", "Financial reports and receipt tracking", "This is the financial reporting workspace. It separates Nursing Council and Medical Board views and supports export of authorised reports. Totals are drawn from live and imported receipt data and must be reconciled, reviewed and approved before being treated as final financial figures."),
]

CURRENT_SNAPSHOT = [
    ("Clean ATP records", "19,998"),
    ("Midwife ATP cadre", "2,176"),
    ("Nurse Aide ATP cadre", "2,056"),
    ("Graduands / provisional applicants", "8,158"),
    ("Facility references", "5,752"),
    ("PNG Nursing Schools", "20"),
    ("National institution references", "294"),
    ("Overseas institution references", "269"),
]

FINANCE_SNAPSHOT = [
    ("Manual receipts", "PGK 50.00"),
    ("Spreadsheet receipts", "PGK 537,936.30"),
    ("Combined receipt total", "PGK 537,986.30"),
    ("Pending manual receipts", "0"),
    ("Completed manual receipts", "1"),
    ("Imported spreadsheet rows processed", "8,082"),
    ("Flagged source-date issues", "6"),
]

FINANCE_URL = "http://10.4.2.203:8000/dashboard/reports/financial/?office=nursing"
DASHBOARD_URL = "http://10.4.2.203:8000/dashboard/"


def word_doc():
    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.left_margin = Inches(0.55); section.right_margin = Inches(0.55)
    section.top_margin = Inches(0.45); section.bottom_margin = Inches(0.45)
    doc.styles['Normal'].font.name = 'Aptos'; doc.styles['Normal'].font.size = Pt(10)
    doc.styles['Title'].font.name = 'Aptos Display'; doc.styles['Title'].font.color.rgb = RGBColor(0, 107, 92)
    doc.add_heading('PNG Regulatory Bodies Online Platform', 0)
    p = doc.add_paragraph('Updated screenshot briefing for Professor Michele Rumsey')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER; p.runs[0].font.size = Pt(16)
    doc.add_heading('Important note on the numbers shown', 1)
    doc.add_paragraph('The screenshots are provided to demonstrate current platform functionality and the available operational, financial and workforce-reporting views. The figures shown are working values from live and imported data. They require ongoing cleansing, reconciliation, manual review and formal approval before they are presented as final official Nursing Council, Medical Board, midwifery, workforce or financial statistics.')
    doc.add_heading('Current working data snapshot shown in the updated dashboard', 1)
    doc.add_paragraph(f'Source page: {DASHBOARD_URL}')
    snapshot = doc.add_table(rows=1, cols=2); snapshot.style = 'Light Shading Accent 1'
    snapshot.rows[0].cells[0].text = 'Indicator'; snapshot.rows[0].cells[1].text = 'Working value shown'
    for label, value in CURRENT_SNAPSHOT:
        cells = snapshot.add_row().cells; cells[0].text = label; cells[1].text = value
    doc.add_paragraph('Facility and institution data note: the dashboard identifies 5,752 facility references, but no verified Facility Master records are currently loaded. Imported workplace references remain a cleansing aid until master facility records, province details and accreditation/registration status are verified. The screen also flags local nursing-like names and raw institution rows for review.')
    doc.add_heading('Nursing Council financial-report snapshot', 1)
    doc.add_paragraph(f'Source page: {FINANCE_URL}')
    doc.add_paragraph('The report separates recorded manual receipts from spreadsheet-imported receipts and provides export, monthly tracking, audit and forecast views. It does not yet capture expenditure or money-out as a dedicated finance ledger.')
    finance = doc.add_table(rows=1, cols=2); finance.style = 'Light Shading Accent 1'
    finance.rows[0].cells[0].text = 'Financial indicator'; finance.rows[0].cells[1].text = 'Working value shown'
    for label, value in FINANCE_SNAPSHOT:
        cells = finance.add_row().cells; cells[0].text = label; cells[1].text = value
    doc.add_paragraph('Receipt categories shown: Renewals / Practising Licences PGK 537,936.30; Full Registration PGK 50.00; New Applications / Provisional, Temporary / Special Cases and Other Receipts PGK 0.00. The forecast shown is PGK 1,341.50 per month, with a range of PGK 1,140.28 to PGK 1,542.72 for August 2026 to January 2027. These are working figures and require reconciliation, cleansing and approval before final use.')
    doc.add_heading('Requested views: funding, workflow and midwifery', 1)
    for image, title, note in HIGHLIGHTS:
        doc.add_page_break(); doc.add_heading(title, 1)
        doc.add_picture(str(SOURCE / image), width=Inches(9.0))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        q = doc.add_paragraph(); q.add_run('Interpretation note: ').bold = True; q.add_run(note)
    doc.add_page_break(); doc.add_heading('Complete platform screenshot appendix', 1)
    doc.add_paragraph('The following screens illustrate the end-to-end platform: public access, applicant pathways, role-based staff workspaces, data quality and governance, documents, complaints and discipline, and reporting/analytics.')
    for index, (image, title) in enumerate(SCREENS, 1):
        doc.add_page_break(); doc.add_heading(f'{index:02d}. {title}', 1)
        doc.add_picture(str(SOURCE / image), width=Inches(9.0))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        if image in {'03_overall_dashboard.png', '05_nursing_council_dashboard.png', '06_medical_board_dashboard.png', '07_workforce_flow.png', '08_financial_forecast.png', '04_production_readiness.png'}:
            n = doc.add_paragraph('Data-status note: figures displayed on this screen are operational and/or imported working data. They require cleansing, verification and authorised approval before being used as final official numbers.')
            n.runs[0].font.color.rgb = RGBColor(156, 20, 20)
    path = OUT / 'PNG_Regulatory_Platform_Updated_Screenshot_Brief_v3.docx'
    doc.save(path)
    return path


def textbox(slide, x, y, w, h, text, size=16, colour='163B5C', bold=False):
    shape = slide.shapes.add_textbox(x, y, w, h)
    tf = shape.text_frame; tf.clear(); tf.word_wrap = True
    p = tf.paragraphs[0]; p.text = text; p.font.size = PPt(size); p.font.bold = bold; p.font.name = 'Aptos'; p.font.color.rgb = PRGBColor.from_string(colour)
    return shape


def deck():
    prs = Presentation(); prs.slide_width = PInches(13.333); prs.slide_height = PInches(7.5); blank = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = PRGBColor(245, 250, 249)
    textbox(slide, PInches(.65), PInches(1.1), PInches(12), PInches(.75), 'PNG Regulatory Bodies Online Platform', 30, '006B5C', True)
    textbox(slide, PInches(.65), PInches(2.1), PInches(11.8), PInches(.5), 'Updated screenshot briefing: funding, workflow, midwifery and full platform functionality', 19, '17365D')
    textbox(slide, PInches(.65), PInches(4.4), PInches(11.8), PInches(.8), 'Prepared for Professor Michele Rumsey', 18, '17365D', True)
    slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = PRGBColor(255, 248, 235)
    textbox(slide, PInches(.7), PInches(.7), PInches(12), PInches(.5), 'Important data-status note', 25, '9C1414', True)
    textbox(slide, PInches(.9), PInches(1.6), PInches(11.6), PInches(3.5), 'The screenshots demonstrate current platform capability and working operational data. All workforce, midwifery, licence, ATP, workflow and financial numbers shown must be cleansed, reconciled, manually reviewed and formally approved before they are treated as final official statistics or financial figures.', 22, '5C3010')
    slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = PRGBColor(245, 250, 249)
    textbox(slide, PInches(.55), PInches(.3), PInches(12.1), PInches(.4), 'Current working data snapshot shown in the dashboard', 24, '006B5C', True)
    textbox(slide, PInches(.55), PInches(.7), PInches(12.1), PInches(.25), f'Source page: {DASHBOARD_URL}', 11, '17365D')
    y = 1.05
    for idx, (label, value) in enumerate(CURRENT_SNAPSHOT):
        col = 0 if idx < 4 else 1
        row = idx if idx < 4 else idx - 4
        x = PInches(.9 if col == 0 else 6.9)
        yy = PInches(1.05 + row * 1.08)
        textbox(slide, x, yy, PInches(4.4), PInches(.32), label, 16, '17365D', True)
        textbox(slide, x + PInches(4.5), yy, PInches(1.0), PInches(.32), value, 19, '006B5C', True)
    textbox(slide, PInches(.9), PInches(5.75), PInches(11.6), PInches(.75), 'Facility and institution status: 5,752 facility references are currently imported working references. No verified Facility Master records are loaded yet; facility, province and accreditation/registration details require cleansing and validation. The figures above are not final official numbers.', 15, '9C1414', True)
    slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = PRGBColor(245, 250, 249)
    textbox(slide, PInches(.55), PInches(.3), PInches(12.1), PInches(.42), 'Nursing Council financial report: current working totals', 24, '006B5C', True)
    textbox(slide, PInches(.55), PInches(.75), PInches(12.1), PInches(.25), f'Source page: {FINANCE_URL}', 11, '17365D')
    for idx, (label, value) in enumerate(FINANCE_SNAPSHOT):
        col = 0 if idx < 4 else 1
        row = idx if idx < 4 else idx - 4
        x = PInches(.9 if col == 0 else 6.9)
        yy = PInches(1.22 + row * 1.0)
        textbox(slide, x, yy, PInches(4.45), PInches(.3), label, 16, '17365D', True)
        textbox(slide, x + PInches(4.55), yy, PInches(1.35), PInches(.3), value, 18, '006B5C', True)
    textbox(slide, PInches(.9), PInches(5.35), PInches(11.55), PInches(.85), 'Receipt categories shown: Renewals / Practising Licences PGK 537,936.30; Full Registration PGK 50.00; all other displayed categories PGK 0.00. Forecast: PGK 1,341.50 per month (range PGK 1,140.28–1,542.72), August 2026–January 2027. The page supports Excel, PDF and Word exports; expenditure/money-out is not yet captured as a dedicated finance ledger.', 14, '203743')
    textbox(slide, PInches(.9), PInches(6.5), PInches(11.5), PInches(.3), 'Financial data-status note: receipt and forecast figures are working values and require reconciliation, cleansing and authorised approval before final reporting.', 12, '9C1414', True)
    for image, title, note in HIGHLIGHTS:
        slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = PRGBColor(250, 252, 252)
        textbox(slide, PInches(.45), PInches(.2), PInches(12.3), PInches(.4), title, 23, '006B5C', True)
        slide.shapes.add_picture(str(SOURCE / image), PInches(.45), PInches(.75), width=PInches(8.1), height=PInches(5.1))
        textbox(slide, PInches(8.8), PInches(.9), PInches(4.1), PInches(4.6), note, 15, '203743')
        textbox(slide, PInches(.5), PInches(6.45), PInches(12), PInches(.35), 'Data-status note: Working figures only — cleansing, verification and formal approval are required before final use.', 12, '9C1414', True)
    for index, (image, title) in enumerate(SCREENS, 1):
        slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = PRGBColor(250, 252, 252)
        textbox(slide, PInches(.45), PInches(.18), PInches(12.2), PInches(.35), f'{index:02d}. {title}', 21, '006B5C', True)
        slide.shapes.add_picture(str(SOURCE / image), PInches(.45), PInches(.65), width=PInches(12.35), height=PInches(6.25))
        if image in {'03_overall_dashboard.png', '05_nursing_council_dashboard.png', '06_medical_board_dashboard.png', '07_workforce_flow.png', '08_financial_forecast.png', '04_production_readiness.png'}:
            textbox(slide, PInches(.65), PInches(6.95), PInches(12), PInches(.22), 'Working data only: cleanse, verify and approve before treating displayed figures as final official numbers.', 10, '9C1414', True)
    path = OUT / 'PNG_Regulatory_Platform_Updated_Screenshot_Brief_v3.pptx'; prs.save(path); return path


if __name__ == '__main__':
    print(word_doc()); print(deck())
