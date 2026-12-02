from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches as PInches, Pt as PPt
from pptx.dml.color import RGBColor as PRGBColor


ROOT = Path(r"C:\projects\regulatoryNCMB\PNG_NC_MB")
SOURCE = Path(r"C:\Users\darre\Documents\PNG_Regulatory_Platform_Screenshots_20260818")
OUTPUT = ROOT / "docs" / "platform_guides"
OUTPUT.mkdir(parents=True, exist_ok=True)

SCREENS = [
    ("01_public_home.png", "Public Home and Portal Selection", "Public, applicants and staff", "The entry page separates the Nursing Council, Nursing Council Board, Medical Board, Graduand and Medical Staff portals. It also provides a public Nursing Council regulatory profile.", ["Select the portal that matches the user’s role and regulatory body.", "Use the Board sign-in only for appointed board members.", "Use the profile link for public information on the Nursing Council’s mandate and functions."]),
    ("02_login.png", "Secure Sign-in", "Applicants and staff", "The sign-in screen accepts a username, licence number or registration number, and directs users to the correct applicant or staff access path.", ["Enter the account identifier and password.", "Use the staff sign-in link for authorised Registrar, Admin and Reviewer accounts.", "Use the account-creation links only for the relevant Nursing Council or Medical Board pathway."]),
    ("03_overall_dashboard.png", "System Administration Dashboard", "System Admin", "This platform-wide dashboard summarises Nursing Council and Medical Board workforce registers, reference data and central navigation.", ["Review cross-platform totals for doctors, CHWs, nurses, institutions and facilities.", "Use global search to locate records, applications, licence numbers and imported data.", "Open Records Hub, readiness and forms from the action buttons."]),
    ("04_production_readiness.png", "Production Readiness Dashboard", "System Admin and authorised staff", "A controlled-testing gate showing data-review backlog, duplicate-review backlog, technical readiness checks and launch evidence.", ["Use this screen to track readiness evidence before production approval.", "Treat imported rows as staged until validated, reviewed and promoted.", "Use the displayed backlogs to prioritise data cleansing and ICT/UAT work."]),
    ("05_nursing_council_dashboard.png", "Nursing Council Registrar Dashboard", "Nursing Council Registrar and authorised staff", "The Nursing Council operational workspace for registration verification, licence pathways, ATP renewal, recognised schools, fitness-to-practise and imports.", ["Open Forms, Register Search, ATP Register, Map or ICMS according to the task.", "Review Nursing Council-specific indicators without mixing Medical Board records.", "Use the import buttons for controlled provisional, full-licence and ATP data loading."]),
    ("06_medical_board_dashboard.png", "Medical Board Registrar Dashboard", "Medical Board Registrar and authorised staff", "The Medical Board operational workspace for practitioner registration, practising certificates, facilities, training colleges, imports and public protection.", ["Open Medical Board Forms for registration and renewal pathways.", "Use Public Verification for public-safe register checks.", "Monitor high-risk data-quality and import-assurance indicators before operational action."]),
    ("07_workforce_flow.png", "Nursing Council Workforce Flow and Planning", "Nursing Council staff", "A task inbox that turns operational workload into a prioritised queue across applications, missing data, receipts and other workflow items.", ["Filter by task type, priority and pathway.", "Use the action column to send each item to the correct specialist workflow, such as finance.", "Use the totals to identify visible tasks and high-priority work."]),
    ("08_financial_forecast.png", "Financial Forecast and Receipt Tracking", "Finance Officer and authorised staff", "A scoped financial view combining live receipt entries with imported payment rows while keeping Nursing and Medical Board finances separated.", ["Choose the Nursing Council or Medical Board forecast view.", "Generate authorised Excel, PDF or Word finance reports.", "Finance officers have read-only access unless elevated approval is granted."]),
    ("09_staff_ai.png", "Staff AI Registrar Assistant", "Authorised staff", "An office-scoped assistant for record discovery, aggregate data-quality guidance, reviewable drafts and workflow direction. It is decision support, not an approval engine.", ["Confirm the current office scope before asking a question.", "Verify cited source records before taking regulatory action.", "Use the Action Review Queue for live record, licence, payment or notification changes."]),
    ("10_documents_search.png", "OpenKM-style Document Repository", "Authorised staff", "The evidence repository searches official documents, OCR text, metadata, versions and repository records within the user’s permitted scope.", ["Search by title, metadata, file name, receipt number, registration number or OCR text.", "Filter by scope and document status.", "Open a result to review its official record, metadata and attached file."]),
    ("11_complaints_icms.png", "Complaints and ICMS", "Authorised regulatory staff", "The Incident and Complaints Case Register manages complaints, incidents, conduct matters and escalated enquiries.", ["Create a new ICMS case or accept a public form submission.", "Filter the queue by office, case status, priority and search terms.", "Escalate appropriate matters to discipline or record formal decisions."]),
    ("12_disciplinary_cases.png", "Disciplinary Case Workflow", "Authorised regulatory staff", "A structured workflow for preliminary assessment, investigation, committee review, hearing, decision, appeal monitoring and closure.", ["Create a discipline case from an eligible matter.", "Filter by office, stage and practitioner/case reference.", "Use the Decision Register to record the formal outcome."]),
    ("13_decision_register.png", "Regulatory Decision Register", "Authorised regulatory staff", "An auditable register for formal registration, licence, conduct and other regulatory decisions, including authority, rationale, evidence, conditions and appeal rights.", ["Filter by office and decision type.", "Search by decision number, subject or decision text.", "Open linked discipline cases when a decision originates from a disciplinary workflow."]),
    ("14_nhwa_workbooks.png", "NHWA Web Workbooks", "Authorised data staff", "Controlled web workbooks for the Nursing Council and Medical Board NHWA data-collection structures. Formula cells remain protected and calculations update on screen.", ["Open the correct Board workbook.", "Enter values only in editable cells.", "Leave an unknown value blank; use zero only where the value is confirmed as zero."]),
    ("15_public_faqs.png", "Public FAQs", "Public users", "A searchable public guidance service covering registration and licence verification, applications and renewals, and institutions or facilities.", ["Search by topic such as licensing, provisional applications, ATP, schools or payments.", "Use the regulatory profile, forum and map links for related public information.", "Treat public guidance as informational and refer unresolved cases to the appropriate Council."]),
    ("16_public_forum.png", "Public Forum", "Public users and permitted account holders", "Moderated discussion categories for public questions, registration and licensing, training institutions, and facilities/employers.", ["Open the relevant category to view or create permitted topics.", "Posts are moderated; only categories available to the account are shown.", "Use FAQs first for common procedural questions."]),
    ("17_public_map.png", "Schools, Institutions and Facilities Map", "Public users and staff", "A searchable directory of mapped schools, institutions and facilities. Stored coordinates are shown after staff verification; the page identifies when external map configuration is unavailable.", ["Filter by Board, type and province, then search by name, province or district.", "Use the Nursing or Medical verification shortcuts for public-safe register checks.", "Coordinate refresh is a staff maintenance task, not a public editing function."]),
    ("18_records_hub.png", "Nursing Council Records Hub", "Nursing Council staff", "The Registrar Cockpit consolidates public verification, ATP/practising authority, CPD, education pathways, conditions, ICMS and archive-aware records.", ["Use the summary cards to open the relevant record collection.", "Use public register verification for public-safe results only.", "Use Registry Archives to keep historic records separated from active operational registers."]),
    ("19_nursing_professionals.png", "Nursing Professionals Register", "Authorised Nursing Council staff", "A permission-scoped CRUD register for Nursing Professional records with search, pagination and View/Edit/Delete actions.", ["Search the register before creating a new record to reduce duplicates.", "Use View for review and Edit only where the user has operational permission.", "Create new records through Add New only after evidence and pathway checks."]),
    ("20_duplicate_review_queue.png", "Duplicate Review Workflow", "Admin and Registrar users", "A human-review workflow for records flagged by matching names, registration numbers or practitioner/licence identifiers.", ["Review grouped candidates before reporting, merging or following up.", "Use scope to keep Nursing and Medical records separated.", "Record a reviewed or merge decision only after checking the source evidence."]),
    ("21_staff_notifications.png", "Staff Inbox and Chat", "Registrar and Admin", "A communications hub for applications, messages, documents, staff-account approvals, ICMS and discipline activity.", ["Open the mailbox or compose a new internal message.", "Review staff account approvals: Registrar approval handles office role; System Admin approval enables platform access.", "Use the indicators to monitor pending applications, conversations and case work."]),
    ("22_nursing_forms.png", "Nursing Council Forms", "Nursing applicants, graduands and staff", "A form catalogue organised by Nursing Council pathway, including graduate nurse provisional licence, graduate midwife full registration, full registration and licence renewal.", ["Choose the exact pathway and form code before starting.", "Use the guide to understand the registration flow.", "Submit supporting identification, education, competency and payment evidence as required by the selected form."]),
    ("23_medical_forms.png", "Medical Board Forms", "Medical applicants and staff", "A Medical Board form catalogue for doctors, specialists, CHWs, facilities and training colleges, separated from Nursing Council workflows but stored in the central platform.", ["Choose an initial-registration, renewal/practising-certificate or specialist form.", "Use the form guidance to confirm the applicable Medical Board pathway.", "Return to the Medical Board dashboard for operational tracking."]),
    ("24_public_register.png", "Public Nursing Register Verification", "Public users", "A public-safe verification service for nurses, midwives and nurse aides. It excludes private contact, documents, receipts and application details.", ["Search by name, registration number or practitioner number.", "Filter by category and licence status.", "Use the result as a verification aid and follow Council procedures if a record cannot be confirmed."]),
    ("25_nurse_portal.png", "Nurse Applicant Portal", "Nurse applicants", "A self-service dashboard showing account-to-professional-record linkage status, available Nursing Council services and a request path for registrar review.", ["Complete the correct form when no professional record is linked.", "Search the public register before requesting a record-link correction.", "Use Request Link Review where an existing registration or ATP record may belong to the account."]),
    ("26_graduand_portal.png", "Graduand Applicant Portal", "Graduand applicants", "A self-service account setup and linkage dashboard for graduand, provisional licence and application services.", ["Continue the graduate form sequence and provide required competency evidence.", "Review the linkage checklist and possible existing matches.", "Ask the registrar to review an existing record when appropriate."]),
    ("27_doctor_portal.png", "Doctor Applicant Portal", "Doctor applicants", "A Medical Board self-service dashboard for account linkage before registration, practising-certificate, CME and receipt services are enabled.", ["Use the doctor form to start or continue the appropriate Medical Board pathway.", "Search the public Medical Board register before requesting a correction.", "Request registrar review if an existing professional record should be linked to the account."]),
]


def shade(cell, hex_colour):
    cell._tc.get_or_add_tcPr().append(__import__('docx').oxml.parse_xml(
        f'<w:shd xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" w:fill="{hex_colour}"/>'
    ))


def write_word():
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Inches(0.6)
    sec.bottom_margin = Inches(0.6)
    sec.left_margin = Inches(0.7)
    sec.right_margin = Inches(0.7)
    styles = doc.styles
    styles['Normal'].font.name = 'Aptos'
    styles['Normal'].font.size = Pt(10)
    for style_name, colour in [('Title', '0B3D4D'), ('Heading 1', '006B5C'), ('Heading 2', '17365D')]:
        styles[style_name].font.name = 'Aptos Display'
        styles[style_name].font.color.rgb = RGBColor.from_string(colour)

    doc.add_heading('PNG Regulatory Bodies Online Platform', 0)
    subtitle = doc.add_paragraph('Platform screen guide and functional overview')
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.runs[0].font.size = Pt(17)
    subtitle.runs[0].font.color.rgb = RGBColor(0, 107, 92)
    doc.add_paragraph('Prepared from the platform screenshots supplied on 18 August 2026. This guide describes the screen functions shown; counts and statuses are point-in-time examples, not operational targets.')
    doc.add_heading('Platform overview', 1)
    doc.add_paragraph('The PNG Regulatory Bodies Online Platform is a role-based workforce registry and regulatory operations system for the PNG Nursing Council and Medical Board. It joins public services, applicant pathways, staff workspaces and controlled governance tools around a central registry. Access is scoped so users see only the functions and records appropriate to their role and regulatory office.')
    overview = doc.add_table(rows=1, cols=3)
    overview.style = 'Light Shading Accent 1'
    for cell, text in zip(overview.rows[0].cells, ['Platform area', 'Primary purpose', 'Typical users']):
        cell.text = text
        shade(cell, '006B5C')
        for r in cell.paragraphs[0].runs: r.font.color.rgb = RGBColor(255,255,255)
    for row in [
        ('Public services', 'Information, public register verification, FAQs, forum and map.', 'Public, employers and applicants.'),
        ('Applicant services', 'Forms, account linkage, applications, renewal and evidence submission.', 'Nurses, graduands, doctors, CHWs and other applicants.'),
        ('Regulatory operations', 'Registers, imports, reviews, ICMS, discipline, decisions and documentation.', 'Registrars, reviewers and administrators.'),
        ('Planning and assurance', 'Workforce flow, NHWA workbooks, financial tracking, production readiness and audit-aware reporting.', 'Authorised staff and leadership.'),
    ]:
        cells = overview.add_row().cells
        for c, val in zip(cells, row): c.text = val
    doc.add_heading('How the platform works', 1)
    for text in [
        'A public user or applicant selects the correct Council/Board portal, creates an account where needed, and submits the appropriate pathway form with supporting evidence.',
        'Authorised staff validate, review and progress applications, data-quality flags, receipts, complaints, disciplinary matters and decision records within their office scope.',
        'Public-facing services expose only safe verification and guidance information. Private records, documents and operational queues stay permission-controlled.',
        'Imported data is staged and reviewed before it is treated as a live registry record. The readiness, duplicate-review and quality dashboards make that process visible.',
    ]:
        doc.add_paragraph(text, style='List Bullet')

    doc.add_heading('Screen-by-screen guide', 1)
    for index, (filename, title, audience, purpose, actions) in enumerate(SCREENS, 1):
        doc.add_page_break()
        doc.add_heading(f'{index:02d}. {title}', 1)
        table = doc.add_table(rows=2, cols=2)
        table.style = 'Light Shading Accent 1'
        table.cell(0, 0).text = 'Primary users'
        table.cell(0, 1).text = audience
        table.cell(1, 0).text = 'What this screen does'
        table.cell(1, 1).text = purpose
        for row in table.rows:
            shade(row.cells[0], 'DDEFEA')
        doc.add_paragraph()
        doc.add_picture(str(SOURCE / filename), width=Inches(6.9))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_heading('Key functions shown', 2)
        for action in actions:
            doc.add_paragraph(action, style='List Bullet')
        doc.add_paragraph(f'Figure {index}. {title}.', style='Caption')

    doc.add_page_break()
    doc.add_heading('Operational safeguards reflected in the screens', 1)
    for text in [
        'Role and office scope: Nursing Council and Medical Board workflows are separated; staff access is controlled by role and assigned office.',
        'Public-safe information: public registers and FAQs avoid exposing private evidence, contacts, receipts and application details.',
        'Human review: AI, duplicate detection, imported datasets and workflow indicators support staff decisions but do not replace authorised review.',
        'Traceability: ICMS, disciplinary cases, decision records, document repository functions and controlled workbooks support accountable regulatory processing.',
        'Data quality and readiness: backlogs, validation, controlled testing and staged import practices protect the integrity of the live registry.',
    ]:
        doc.add_paragraph(text, style='List Bullet')
    path = OUTPUT / 'PNG_Regulatory_Platform_Screen_Guide.docx'
    doc.save(path)
    return path


def add_textbox(slide, x, y, w, h, text, size=18, colour='0B2745', bold=False):
    shape = slide.shapes.add_textbox(x, y, w, h)
    tf = shape.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = PPt(size)
    p.font.bold = bold
    p.font.color.rgb = PRGBColor.from_string(colour)
    p.font.name = 'Aptos'
    return shape


def write_presentation():
    prs = Presentation()
    prs.slide_width = PInches(13.333)
    prs.slide_height = PInches(7.5)
    blank = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank)
    background = slide.background.fill
    background.solid(); background.fore_color.rgb = PRGBColor(245, 249, 248)
    add_textbox(slide, PInches(0.7), PInches(1.0), PInches(12), PInches(0.9), 'PNG Regulatory Bodies Online Platform', 30, '006B5C', True)
    add_textbox(slide, PInches(0.7), PInches(2.05), PInches(11.8), PInches(0.7), 'Platform screen guide and functional overview', 21, '17365D')
    add_textbox(slide, PInches(0.7), PInches(3.25), PInches(11.6), PInches(1.1), 'Nursing Council • Medical Board • public services • applicant pathways • regulatory operations • workforce planning', 18, '254B62')
    add_textbox(slide, PInches(0.7), PInches(5.8), PInches(11.6), PInches(0.5), 'Prepared from supplied screenshots — 18 August 2026', 12, '52636C')

    slide = prs.slides.add_slide(blank)
    add_textbox(slide, PInches(0.55), PInches(0.35), PInches(12.2), PInches(0.5), 'Platform at a glance', 26, '006B5C', True)
    items = [
        ('Public', 'Portal selection, register verification, FAQs, forum and facilities map.'),
        ('Applicants', 'Account creation, forms, evidence submission, linkage and status guidance.'),
        ('Regulatory staff', 'Registers, operational queues, document evidence, ICMS, discipline and decisions.'),
        ('Leadership and assurance', 'Workforce planning, NHWA workbooks, finance, quality reviews and readiness.'),
    ]
    y = 1.25
    for label, desc in items:
        add_textbox(slide, PInches(0.8), PInches(y), PInches(2.3), PInches(0.45), label, 18, '17365D', True)
        add_textbox(slide, PInches(3.0), PInches(y), PInches(9.2), PInches(0.55), desc, 16, '203743')
        y += 1.15

    for index, (filename, title, audience, purpose, actions) in enumerate(SCREENS, 1):
        slide = prs.slides.add_slide(blank)
        fill = slide.background.fill
        fill.solid(); fill.fore_color.rgb = PRGBColor(250, 252, 252)
        add_textbox(slide, PInches(0.4), PInches(0.18), PInches(12.4), PInches(0.4), f'{index:02d}. {title}', 22, '006B5C', True)
        slide.shapes.add_picture(str(SOURCE / filename), PInches(0.35), PInches(0.75), width=PInches(7.6), height=PInches(4.75))
        add_textbox(slide, PInches(8.2), PInches(0.85), PInches(4.65), PInches(0.32), 'Who uses it', 14, '17365D', True)
        add_textbox(slide, PInches(8.2), PInches(1.18), PInches(4.65), PInches(0.65), audience, 14, '203743')
        add_textbox(slide, PInches(8.2), PInches(1.95), PInches(4.65), PInches(0.32), 'Purpose', 14, '17365D', True)
        add_textbox(slide, PInches(8.2), PInches(2.28), PInches(4.65), PInches(1.1), purpose, 13, '203743')
        add_textbox(slide, PInches(8.2), PInches(3.55), PInches(4.65), PInches(0.32), 'Key actions', 14, '17365D', True)
        box = slide.shapes.add_textbox(PInches(8.2), PInches(3.88), PInches(4.65), PInches(2.55))
        tf = box.text_frame; tf.clear(); tf.word_wrap = True
        for n, action in enumerate(actions):
            p = tf.paragraphs[0] if n == 0 else tf.add_paragraph()
            p.text = action; p.level = 0; p.font.size = PPt(12); p.font.color.rgb = PRGBColor(32,55,67); p.font.name = 'Aptos'; p.text = '• ' + p.text
        add_textbox(slide, PInches(0.4), PInches(6.85), PInches(12.2), PInches(0.25), 'PNG Regulatory Bodies Online Platform | Screenshot-aligned screen guide', 9, '52636C')
    path = OUTPUT / 'PNG_Regulatory_Platform_Screen_Guide.pptx'
    prs.save(path)
    return path


if __name__ == '__main__':
    word = write_word()
    deck = write_presentation()
    print(word)
    print(deck)
