from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image as PdfImage,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "docs" / "platform_guides"
SCREENSHOT_DIR = ROOT / "docs" / "presentation" / "assets" / "screenshots"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

PREPARED_DATE = "7 September 2026"
DOCX_PATH = OUTPUT_DIR / "PNG_Medical_Board_Staff_User_Guide_20260907.docx"
PDF_PATH = OUTPUT_DIR / "PNG_Medical_Board_Staff_User_Guide_20260907.pdf"

TITLE = "PNG Medical Board Staff User Guide"
SUBTITLE = "Simple step-by-step guide for using the Medical Board staff portal"


MENU_ROWS = [
    ("Medical Board", "Main Medical Board staff dashboard and regulatory workspace."),
    ("Medical Board Forms", "Doctor, HEO, CHW, specialist, renewal, facility, and training college forms."),
    ("MB Facilities", "Medical Board facility and institution directory, filtered to Medical Board scope."),
    ("Reports", "Financial and management reports, where your role allows access."),
    ("My Reports", "Previously generated reports and staff AI report outputs."),
    ("Workbooks", "Controlled import area for authorised Registrar or System Admin users."),
    ("My Profile", "Your own account, access status, profile completion, and settings."),
]

FORM_ROWS = [
    ("MD1", "Initial Medical Practitioner Registration", "New medical practitioner registration."),
    ("HEO1", "Health Extension Officer Registration", "HEO registration through the Medical Board pathway."),
    ("CHW1", "Community Health Worker Registration", "CHW registration through the Medical Board pathway."),
    ("MD2", "Medical Practitioner Renewal", "Practising certificate or renewal workflow."),
    ("MBRN", "Renewal Registration", "Renewal registration for doctors, specialists, and CHWs."),
    ("MBSP", "Specialist Application", "Specialist recognition and registration review."),
    ("MBAC", "Facility Accreditation", "Medical Board facility accreditation checklist."),
    ("MBPF", "Private Facility Checklist", "Private facility readiness and compliance checklist."),
    ("MBTC", "Training College Facility", "Training college facility assessment."),
]

REPORT_SECTIONS = [
    "Medical Board executive summary and key totals.",
    "PHA and province distribution.",
    "Age distribution, including records where age or date of birth is missing.",
    "Facility, organisation, and institution breakdown.",
    "Training institution or school of completion, where captured.",
    "Cadre, professional category, specialty, and workforce mix.",
    "Competency pathway status and licence status.",
    "Source batches, import dates, and data-quality notes.",
    "Charts and graphs for management review.",
]

SCREENSHOTS = [
    ("login.png", "Example: secure sign-in screen."),
    ("medical_board_dashboard.png", "Example: Medical Board dashboard."),
    ("staff_ai.png", "Example: Staff AI Assistant with scoped chat and voice controls."),
    ("public_map.png", "Example: institutions and facilities map with offline local layer."),
    ("complaints_icms.png", "Example: complaints and ICMS register."),
    ("decision_register.png", "Example: regulatory decision register."),
]


GUIDE_SECTIONS = [
    {
        "title": "1. Purpose of this guide",
        "body": [
            "This guide is for approved PNG Medical Board staff users of the PNG Regulatory Bodies Online Platform.",
            "It explains the normal staff workflow in simple steps: sign in, complete your profile, use the Medical Board dashboard, search records, review applications, check facilities and institutions, generate reports, use Staff AI, and protect Medical Board data.",
        ],
        "bullets": [
            "Medical Board staff must work in Medical Board scope only.",
            "Nursing Council records are separated and must not be opened, changed, reported, or copied into Medical Board work.",
            "Staff AI, reports, imports, and searches are decision-support tools. Final regulatory action still requires authorised staff review.",
        ],
    },
    {
        "title": "2. Before you start",
        "body": [
            "Make sure your staff account has been approved for Medical Board work before you begin.",
        ],
        "steps": [
            "Use a computer or tablet connected to the office network, LAN, or approved hotspot.",
            "Open Chrome, Microsoft Edge, or the browser approved by your office.",
            "Go to the platform address given by the system administrator. On an office hotspot this may be a local address, not a public internet address.",
            "Keep your evidence ready, such as application files, receipts, supporting documents, workbook source notes, or registrar instructions.",
            "If you are using a shared device, confirm that the previous user has signed out.",
        ],
    },
    {
        "title": "3. Sign in",
        "body": [
            "Use your own account. Do not share accounts between staff members.",
        ],
        "steps": [
            "Open the platform home page.",
            "Choose the staff sign-in option if the home page asks you to select a portal.",
            "Enter your username, email, licence number, registration number, or other approved account identifier.",
            "Enter your password.",
            "Select Sign in.",
            "After sign-in, check that your dashboard or side menu shows Medical Board access.",
        ],
        "notes": [
            "If you cannot sign in, ask the Registrar or System Admin to check your account status.",
            "If you can sign in but cannot see the Medical Board menu, your role or department approval may still be pending.",
        ],
    },
    {
        "title": "4. Complete your profile",
        "body": [
            "The platform may show a profile update reminder at the top of the page. This warning is intentional. It works like a profile-completion reminder and tells you which required information is still missing.",
        ],
        "steps": [
            "Read the yellow profile update reminder.",
            "Select Complete Profile.",
            "Check your identity and contact information.",
            "Add missing work information, role information, and other required professional profile fields.",
            "Do not add Facebook, LinkedIn, or social media details. The platform does not require those fields.",
            "Save your changes.",
            "Return to the dashboard and confirm that the reminder has reduced or disappeared.",
        ],
        "notes": [
            "A complete profile helps the Registrar verify staff access and contact the correct person during reviews.",
            "Profile completion is about regulatory identity and work contact information, not social media.",
        ],
    },
    {
        "title": "5. Open the Medical Board dashboard",
        "body": [
            "The Medical Board dashboard is the main work area for Medical Board staff.",
        ],
        "steps": [
            "Use the left side menu.",
            "Open Entities or the Medical Board area, depending on your screen size.",
            "Select Medical Board.",
            "Check the top banner. It should describe Medical Board regulatory operations.",
            "Confirm that the page says the legal office is Medical Board.",
            "Review the data refresh date and import status before relying on counts.",
        ],
        "notes": [
            "If the page shows Nursing Council instead of Medical Board, stop and go back to the correct dashboard.",
        ],
    },
    {
        "title": "6. Understand the Medical Board dashboard",
        "body": [
            "The dashboard brings the main Medical Board work into one page. Use the shortcut buttons near the top to move quickly.",
        ],
        "bullets": [
            "Medical Board Forms opens registration, renewal, specialist, CHW, HEO, facility, and training college forms.",
            "Register Status shows registration and practising certificate status.",
            "Facility Groups and Facilities & Institutions show PHA, private, church, NGO, training, and other Medical Board references.",
            "Individuals shows people and worker records from the Medical Board scope.",
            "Specialists shows specialist mix and specialist assurance information.",
            "Applications shows recent Medical Board applications and their review status.",
            "Reports generates PHA statistics and monthly analytics reports.",
            "Medical Map opens the institution and facility map filtered to Medical Board use.",
            "Staff Assistant opens the scoped AI assistant.",
            "Register Search helps search public-safe and staff search results.",
            "Complaints & ICMS, Discipline, and Decisions open regulatory case and decision workflows.",
        ],
    },
    {
        "title": "7. Daily staff checklist",
        "body": [
            "Use this checklist at the start of each work session.",
        ],
        "steps": [
            "Confirm you are signed in with your own account.",
            "Check that your page is in Medical Board scope.",
            "Read any profile completion, access, import, missing-data, or duplicate-record warnings.",
            "Open the Medical Board dashboard.",
            "Review recent applications and urgent risk tiles.",
            "Search for an existing record before creating or changing any record.",
            "Check receipts, documents, and identity details before making a recommendation.",
            "Send incomplete records for correction instead of approving them.",
            "Use reports only after checking data refresh, missing-data, duplicate, and source-batch information.",
            "Sign out when finished, especially on a shared device.",
        ],
    },
    {
        "title": "8. Search before working on a record",
        "body": [
            "Always search first. This prevents duplicate records and protects legal register quality.",
        ],
        "steps": [
            "Open Register Search, Registry Search, or the Medical Board public verification link.",
            "Search by practitioner number or registration number first if you have one.",
            "If no number is available, search by full name and check spelling carefully.",
            "Compare the full name, date of birth, category, registration number, practitioner number, facility, province, licence status, and source.",
            "If you find more than one possible match, do not create a new person record until the duplicate risk is reviewed.",
            "If the search result is public-safe only, open the authorised staff record before taking internal action.",
        ],
        "notes": [
            "Public verification is useful for quick checking, but it hides private documents, receipts, and application details.",
        ],
    },
    {
        "title": "9. Use Medical Board forms",
        "body": [
            "Forms are used for applications and updates that belong to the Medical Board.",
        ],
        "steps": [
            "Open Medical Board Forms from the left menu or from the dashboard shortcut.",
            "Choose the correct form code.",
            "Check that the applicant pathway matches the person's category.",
            "Enter or review all required details.",
            "Attach supporting evidence where the form requires it.",
            "Submit to the Medical Board review workflow.",
            "Use reviewer notes for anything that needs follow-up.",
        ],
        "notes": [
            "Submitting a form does not automatically approve registration, renewal, specialist recognition, or facility accreditation.",
        ],
    },
    {
        "title": "10. Review Medical Board applications",
        "body": [
            "Reviewers and Registrars use application records to decide what should happen next.",
        ],
        "steps": [
            "Open the Medical Board dashboard.",
            "Go to Applications or Recent Medical Board Applications.",
            "Open the application using the Review button.",
            "Confirm the form code and pathway.",
            "Check identity details, existing registration number, existing practitioner number, category, facility, province, and contact details.",
            "Check required documents and payment or receipt evidence.",
            "Check whether missing-data or duplicate warnings are still open.",
            "Record clear reviewer notes.",
            "If information is missing, request correction or send the file back for follow-up.",
            "Approve, reject, issue documents, or escalate only if your role allows that action.",
        ],
        "notes": [
            "Reviewer accounts may be able to view and prepare work, while Registrar or System Admin accounts may be needed for final approval or exports.",
        ],
    },
    {
        "title": "11. Practitioner numbers and yearly batches",
        "body": [
            "Practitioner numbers are separate from registration numbers and platform record IDs. Existing practitioner numbers must be kept for the person they belong to.",
            "When a record has no practitioner number, the platform can match it to an existing person or generate a new Medical Board practitioner number by year batch.",
        ],
        "steps": [
            "Open the Medical Board dashboard.",
            "Find Practitioner Number Batches.",
            "Check Generated prefix. For example, the Medical Board sequence uses a Medical Board prefix and the current year.",
            "Check Professional records to see how many person records already have practitioner numbers.",
            "Check Imported records to see how many imported rows already have practitioner numbers.",
            "Check Remaining blanks. These are records that still need attention.",
            "Use Records by Year to see which year has missing or generated numbers.",
            "Use Latest Assignment Batches to confirm when numbers were assigned, how many were generated, and how many were matched to existing records.",
        ],
        "notes": [
            "Do not overwrite an existing person's practitioner number.",
            "After a new workbook import or large data update, check the batch table before using reports for management.",
        ],
    },
    {
        "title": "12. Work with facilities, organisations, and institutions",
        "body": [
            "Medical Board facilities and institutions support PHA statistics, workforce planning, accreditation, training references, and workplace checks.",
        ],
        "steps": [
            "Open MB Facilities or Facilities & Institutions.",
            "Confirm the filter is Medical Board.",
            "Search by facility, organisation, province, PHA, district, ownership, or institution name.",
            "Check worker totals, facility type, sector, accreditation evidence, and linked records.",
            "Open Medical Map to view stored location references.",
            "If the Google Maps layer is not available, use the offline local map layer based on stored coordinates.",
            "Send incorrect, missing, or duplicate facility references to data quality review.",
        ],
        "notes": [
            "Do not treat a free-text workplace entry as a verified facility until it has been checked.",
        ],
    },
    {
        "title": "13. Generate the Medical Board PHA Statistics Report",
        "body": [
            "The PHA Statistics Report is for Medical Board scoped workforce analytics. It should show PHA-related statistics, graphs, and analysis using the data collected in the Medical Board scope.",
        ],
        "steps": [
            "Open the Medical Board dashboard.",
            "Go to the Medical Board Reports section.",
            "Select Generate PHA Statistics Report.",
            "Wait for the progress message to finish and for the PDF to download.",
            "Open the PDF and check that the title says Medical Board PHA statistics report.",
            "Review the PHA breakdown, age distribution, facility and institution breakdown, cadre and specialty mix, competency status, licence status, and analytical findings.",
            "Check source batches and data-quality notes before sending the report to management.",
            "Use Monthly Excel Report when you need spreadsheet tables for deeper analysis.",
        ],
        "notes": [
            "If the Generate PHA Statistics Report button is disabled, your account may not have Registrar or System Admin permission.",
            "Do not publish the report as final if missing-data or duplicate-review issues are still material.",
        ],
    },
    {
        "title": "14. Use Staff AI Assistant",
        "body": [
            "Staff AI helps staff ask questions about the platform, records, reports, missing data, imports, and what action to take next. It answers inside your authorised office scope.",
        ],
        "steps": [
            "Open Staff Assistant from the Medical Board dashboard or side menu.",
            "Check the page heading and scope information.",
            "Type one focused question in the chat box.",
            "Use exact practitioner numbers, registration numbers, or full names when asking about an individual record.",
            "Read the answer and its sources.",
            "Open the source records before taking regulatory action.",
            "Use Staff Actions or the Action Review Queue if the assistant prepares a draft that needs approval.",
        ],
        "notes": [
            "Useful example: Can you give an analytic report on the current Medical Board scope?",
            "Useful example: Which Medical Board records need missing-data follow-up?",
            "Useful example: Summarise current Medical Board PHA statistics.",
        ],
    },
    {
        "title": "15. Use voice prompt and read-aloud",
        "body": [
            "The Staff AI page includes microphone and read-aloud controls where the browser or Android device supports them.",
        ],
        "steps": [
            "Open Staff AI Assistant.",
            "Select the microphone button beside the question box.",
            "Allow microphone permission when the browser asks.",
            "Speak one clear question.",
            "Review the text that appears before sending it.",
            "Select Send.",
            "Use Read last answer if you want the assistant's latest response read aloud.",
            "Use Stop to stop read-aloud.",
        ],
        "notes": [
            "Some browsers allow microphone use only on localhost or secure HTTPS pages. If the mic does not start on a hotspot address, type the question instead or ask the System Admin to enable a secure local address.",
        ],
    },
    {
        "title": "16. Upload and check documents",
        "body": [
            "Documents are evidence. They must be attached to the correct person, application, receipt, facility, complaint, or decision record.",
        ],
        "steps": [
            "Open the application, record, or document repository.",
            "Upload the correct file.",
            "Enter a clear title and metadata, such as receipt number, registration number, practitioner number, applicant name, document type, and scope.",
            "Confirm the scope is Medical Board.",
            "Check that the file opens and is readable.",
            "If a corrected document is uploaded later, keep version history clear.",
            "Approve or reject controlled documents only if your role allows document approval.",
        ],
        "notes": [
            "Never upload Nursing Council evidence to a Medical Board record.",
        ],
    },
    {
        "title": "17. Fix missing information and data-quality issues",
        "body": [
            "Missing or inconsistent information can make reports misleading and can delay regulatory decisions.",
        ],
        "steps": [
            "Open the missing-data review queue, dashboard warning, or Staff AI missing-data summary.",
            "Search for the person or source row.",
            "Check the official source document before editing a record.",
            "Update only the field that is confirmed by evidence.",
            "Add a clear correction note.",
            "Resolve the review item when the issue has been fixed.",
            "If the issue is a duplicate, send it to duplicate review instead of editing both records separately.",
        ],
        "bullets": [
            "Common missing fields include date of birth, province, facility, training institution, category, licence status, receipt information, registration number, practitioner number, and supporting documents.",
        ],
    },
    {
        "title": "18. Complaints, ICMS, discipline, and decisions",
        "body": [
            "Complaints and conduct matters must be handled in the formal case workflows.",
        ],
        "steps": [
            "Open Complaints & ICMS from the Medical Board dashboard.",
            "Confirm office scope is Medical Board.",
            "Search for an existing case before creating a new one.",
            "Create or update the ICMS case with clear facts, dates, parties, and attachments.",
            "Escalate to Discipline only where the matter requires the disciplinary workflow.",
            "Open Discipline to manage investigation, committee, hearing, decision, appeal, and closure stages.",
            "Record formal outcomes in Decisions with authority, reasons, conditions, evidence summary, dates, and appeal rights.",
            "Do not change registry status because of a complaint unless a formal authorised decision supports it.",
        ],
    },
    {
        "title": "19. Finance, fees, and receipts",
        "body": [
            "Payment information supports applications and renewals, but payment alone does not approve a regulatory outcome.",
        ],
        "steps": [
            "Open Fee Structure when you need to check the expected fee.",
            "Open the application and check receipt number, amount, payment date, and receipt evidence.",
            "Use Financial Forecast or Reports only if your role allows finance access.",
            "Keep Medical Board finance information separate from Nursing Council finance information.",
            "Flag unmatched, duplicate, suspicious, or high-value receipts for review.",
        ],
    },
    {
        "title": "20. Offline and LAN use",
        "body": [
            "The platform can be used on a local office network when the server and hotspot or LAN are still running. Internet is different from local network access.",
        ],
        "steps": [
            "If the internet goes off, keep the server computer and hotspot or LAN on.",
            "Use the local platform address supplied by the System Admin.",
            "If pages still open, continue work that depends on local platform data.",
            "Avoid actions that need outside services until internet returns, such as external email, cloud services, online map tiles, or browser speech services that require internet.",
            "If other devices cannot open the platform or have no internet, report it to the System Admin so they can check hotspot sharing, IP address, gateway, DNS, and the local server.",
        ],
        "notes": [
            "The offline local map layer uses stored coordinates and can work without Google Maps, but online map layers need internet and an API key.",
        ],
    },
    {
        "title": "21. Common problems and what to do",
        "body": [
            "Use these quick checks before escalating a problem.",
        ],
        "bullets": [
            "Cannot sign in: check username and password, then ask System Admin to confirm your account is active.",
            "Medical Board menu missing: ask Registrar or System Admin to confirm your role, department, and access approval.",
            "Report button disabled: report generation may be limited to Registrar or System Admin users.",
            "Report numbers look wrong: check latest import date, source batches, missing-data reviews, duplicate reviews, and filters.",
            "Search gives too many matches: search again using exact registration number or practitioner number.",
            "Voice prompt does not work: allow microphone permission, try Chrome or Edge, or type the question.",
            "Map does not show Google Maps: use the offline local map layer or ask System Admin to check map configuration.",
            "The platform opens on the server but not on other devices: check LAN or hotspot connection, local IP address, Windows firewall, and whether the server is still running.",
        ],
    },
    {
        "title": "22. End-of-day checklist",
        "body": [
            "Complete these checks before finishing work.",
        ],
        "steps": [
            "Save any application or record changes.",
            "Make sure review notes are clear.",
            "Confirm unresolved missing-data or duplicate issues remain in the correct queue.",
            "Check that downloaded reports are stored according to office policy.",
            "Do not leave confidential records open on screen.",
            "Sign out of the platform.",
        ],
    },
]


def set_doc_styles(doc):
    styles = doc.styles
    styles["Normal"].font.name = "Aptos"
    styles["Normal"].font.size = Pt(10)
    for name, color in [
        ("Title", "0B3D4D"),
        ("Heading 1", "006B5C"),
        ("Heading 2", "17365D"),
    ]:
        style = styles[name]
        style.font.name = "Aptos Display"
        style.font.color.rgb = RGBColor.from_string(color)


def add_docx_table(doc, headers, rows):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Shading Accent 1"
    header_cells = table.rows[0].cells
    for index, text in enumerate(headers):
        header_cells[index].text = text
        for run in header_cells[index].paragraphs[0].runs:
            run.font.bold = True
    for row in rows:
        cells = table.add_row().cells
        for index, text in enumerate(row):
            cells[index].text = str(text)
    return table


def add_docx_bullets(doc, items):
    for item in items:
        doc.add_paragraph(item, style="List Bullet")


def add_docx_steps(doc, items):
    for item in items:
        doc.add_paragraph(item, style="List Number")


def add_docx_notes(doc, items):
    if not items:
        return
    doc.add_paragraph("Notes:", style="Heading 2")
    add_docx_bullets(doc, items)


def add_docx_image(doc, file_name, caption):
    path = SCREENSHOT_DIR / file_name
    if not path.exists():
        return
    doc.add_paragraph()
    doc.add_picture(str(path), width=Inches(6.6))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap = doc.add_paragraph(caption)
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in cap.runs:
        run.italic = True
        run.font.size = Pt(9)


def write_docx():
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)
    set_doc_styles(doc)

    title = doc.add_heading(TITLE, 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle = doc.add_paragraph(SUBTITLE)
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.runs[0].font.size = Pt(15)
    subtitle.runs[0].font.color.rgb = RGBColor(0, 107, 92)
    prepared = doc.add_paragraph(f"Prepared: {PREPARED_DATE}")
    prepared.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph(
        "This guide is written for Medical Board staff users. It keeps instructions simple and practical. "
        "Counts, names, and screenshots are examples; the live system may show different totals."
    )

    doc.add_heading("Quick facts", 1)
    add_docx_table(
        doc,
        ["Item", "Meaning"],
        [
            ("System", "PNG Regulatory Bodies Online Platform"),
            ("Staff scope", "Medical Board"),
            ("Main page", "Dashboard > Medical Board"),
            ("Main reports", "Medical Board PHA Statistics Report and Monthly Excel Report"),
            ("Main rule", "Do not mix Medical Board and Nursing Council data."),
        ],
    )

    doc.add_heading("Main menu items", 1)
    add_docx_table(doc, ["Menu item", "Use it for"], MENU_ROWS)

    doc.add_heading("Medical Board form codes", 1)
    add_docx_table(doc, ["Code", "Form", "Use"], FORM_ROWS)

    doc.add_heading("Guide contents", 1)
    add_docx_bullets(doc, [section["title"] for section in GUIDE_SECTIONS])

    for index, section_data in enumerate(GUIDE_SECTIONS):
        if index:
            doc.add_page_break()
        doc.add_heading(section_data["title"], 1)
        for para in section_data.get("body", []):
            doc.add_paragraph(para)
        if section_data.get("steps"):
            doc.add_paragraph("Steps:", style="Heading 2")
            add_docx_steps(doc, section_data["steps"])
        if section_data.get("bullets"):
            doc.add_paragraph("Remember:", style="Heading 2")
            add_docx_bullets(doc, section_data["bullets"])
        add_docx_notes(doc, section_data.get("notes", []))

    doc.add_page_break()
    doc.add_heading("What the PHA Statistics Report should include", 1)
    add_docx_bullets(doc, REPORT_SECTIONS)

    doc.add_page_break()
    doc.add_heading("Example screenshots", 1)
    doc.add_paragraph("These screenshots show example screens from the platform. Live screens may show updated data and slightly different counts.")
    for image, caption in SCREENSHOTS:
        add_docx_image(doc, image, caption)

    doc.add_page_break()
    doc.add_heading("Staff sign-off checklist", 1)
    add_docx_table(
        doc,
        ["Task", "Staff initials", "Date"],
        [
            ("I can sign in and open the Medical Board dashboard.", "", ""),
            ("I know how to complete my profile and respond to missing profile warnings.", "", ""),
            ("I can search by registration number, practitioner number, and name.", "", ""),
            ("I can review Medical Board applications and identify missing information.", "", ""),
            ("I understand practitioner number batches and why existing numbers are preserved.", "", ""),
            ("I can generate and check the Medical Board PHA Statistics Report if my role allows it.", "", ""),
            ("I can use Staff AI and verify sources before acting.", "", ""),
            ("I understand that Nursing Council data must remain separate.", "", ""),
        ],
    )

    doc.save(DOCX_PATH)
    return DOCX_PATH


def pdf_styles():
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="GuideTitle",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=20,
            leading=24,
            textColor=colors.HexColor("#006B5C"),
            spaceAfter=10,
        )
    )
    styles.add(
        ParagraphStyle(
            name="GuideSubtitle",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=12,
            leading=16,
            textColor=colors.HexColor("#17365D"),
            alignment=1,
            spaceAfter=12,
        )
    )
    styles.add(
        ParagraphStyle(
            name="SectionHeading",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            textColor=colors.HexColor("#006B5C"),
            spaceBefore=8,
            spaceAfter=7,
        )
    )
    styles.add(
        ParagraphStyle(
            name="SmallHeading",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=13,
            textColor=colors.HexColor("#17365D"),
            spaceBefore=6,
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            name="GuideBody",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=9.3,
            leading=12.4,
            spaceAfter=5,
        )
    )
    styles.add(
        ParagraphStyle(
            name="GuideBullet",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=9.1,
            leading=12.2,
            leftIndent=14,
            firstLineIndent=-8,
            spaceAfter=3,
        )
    )
    styles.add(
        ParagraphStyle(
            name="Caption",
            parent=styles["BodyText"],
            fontName="Helvetica-Oblique",
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#52636C"),
            alignment=1,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableCell",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=7.9,
            leading=9.6,
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableHeader",
            parent=styles["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=9.8,
            textColor=colors.white,
        )
    )
    return styles


def p(text, style):
    return Paragraph(escape(str(text)), style)


def pdf_table(headers, rows, styles, col_widths=None):
    data = [[p(h, styles["TableHeader"]) for h in headers]]
    for row in rows:
        data.append([p(cell, styles["TableCell"]) for cell in row])
    table = Table(data, colWidths=col_widths, hAlign="LEFT", repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#006B5C")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B8C7C1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F8F7")]),
            ]
        )
    )
    return table


def pdf_bullets(story, items, styles):
    for item in items:
        story.append(Paragraph("- " + escape(str(item)), styles["GuideBullet"]))


def pdf_steps(story, items, styles):
    for index, item in enumerate(items, 1):
        story.append(Paragraph(f"{index}. " + escape(str(item)), styles["GuideBullet"]))


def pdf_image(story, doc, file_name, caption, styles):
    path = SCREENSHOT_DIR / file_name
    if not path.exists():
        return
    reader = ImageReader(str(path))
    width, height = reader.getSize()
    scale = min(doc.width / width, 3.55 * inch / height)
    story.append(Spacer(1, 8))
    story.append(PdfImage(str(path), width=width * scale, height=height * scale))
    story.append(p(caption, styles["Caption"]))


def on_pdf_page(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#D9E5E2"))
    canvas.line(doc.leftMargin, 28, A4[0] - doc.rightMargin, 28)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(colors.HexColor("#52636C"))
    canvas.drawString(doc.leftMargin, 17, "PNG Medical Board Staff User Guide")
    canvas.drawRightString(A4[0] - doc.rightMargin, 17, f"Page {doc.page}")
    canvas.restoreState()


def write_pdf():
    doc = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=A4,
        rightMargin=0.55 * inch,
        leftMargin=0.55 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
    )
    styles = pdf_styles()
    story = []

    story.append(p(TITLE, styles["GuideTitle"]))
    story[-1].style.alignment = 1
    story.append(p(SUBTITLE, styles["GuideSubtitle"]))
    story.append(p(f"Prepared: {PREPARED_DATE}", styles["GuideSubtitle"]))
    story.append(
        p(
            "This guide is written for Medical Board staff users. It keeps instructions simple and practical. "
            "Counts, names, and screenshots are examples; the live system may show different totals.",
            styles["GuideBody"],
        )
    )
    story.append(Spacer(1, 8))
    story.append(p("Quick facts", styles["SectionHeading"]))
    story.append(
        pdf_table(
            ["Item", "Meaning"],
            [
                ("System", "PNG Regulatory Bodies Online Platform"),
                ("Staff scope", "Medical Board"),
                ("Main page", "Dashboard > Medical Board"),
                ("Main reports", "Medical Board PHA Statistics Report and Monthly Excel Report"),
                ("Main rule", "Do not mix Medical Board and Nursing Council data."),
            ],
            styles,
            [1.25 * inch, doc.width - 1.25 * inch],
        )
    )
    story.append(Spacer(1, 10))
    story.append(p("Main menu items", styles["SectionHeading"]))
    story.append(pdf_table(["Menu item", "Use it for"], MENU_ROWS, styles, [1.55 * inch, doc.width - 1.55 * inch]))
    story.append(Spacer(1, 10))
    story.append(p("Medical Board form codes", styles["SectionHeading"]))
    story.append(
        pdf_table(
            ["Code", "Form", "Use"],
            FORM_ROWS,
            styles,
            [0.65 * inch, 2.0 * inch, doc.width - 2.65 * inch],
        )
    )
    story.append(PageBreak())

    for index, section_data in enumerate(GUIDE_SECTIONS):
        if index and section_data["title"].split(".")[0] in {"5", "9", "13", "17", "20"}:
            story.append(PageBreak())
        story.append(p(section_data["title"], styles["SectionHeading"]))
        for body in section_data.get("body", []):
            story.append(p(body, styles["GuideBody"]))
        if section_data.get("steps"):
            story.append(p("Steps:", styles["SmallHeading"]))
            pdf_steps(story, section_data["steps"], styles)
        if section_data.get("bullets"):
            story.append(p("Remember:", styles["SmallHeading"]))
            pdf_bullets(story, section_data["bullets"], styles)
        if section_data.get("notes"):
            story.append(p("Notes:", styles["SmallHeading"]))
            pdf_bullets(story, section_data["notes"], styles)
        story.append(Spacer(1, 5))

    story.append(PageBreak())
    story.append(p("What the PHA Statistics Report should include", styles["SectionHeading"]))
    pdf_bullets(story, REPORT_SECTIONS, styles)

    story.append(PageBreak())
    story.append(p("Example screenshots", styles["SectionHeading"]))
    story.append(
        p(
            "These screenshots show example screens from the platform. Live screens may show updated data and slightly different counts.",
            styles["GuideBody"],
        )
    )
    for image, caption in SCREENSHOTS:
        pdf_image(story, doc, image, caption, styles)

    story.append(PageBreak())
    story.append(p("Staff sign-off checklist", styles["SectionHeading"]))
    story.append(
        pdf_table(
            ["Task", "Staff initials", "Date"],
            [
                ("I can sign in and open the Medical Board dashboard.", "", ""),
                ("I know how to complete my profile and respond to missing profile warnings.", "", ""),
                ("I can search by registration number, practitioner number, and name.", "", ""),
                ("I can review Medical Board applications and identify missing information.", "", ""),
                ("I understand practitioner number batches and why existing numbers are preserved.", "", ""),
                ("I can generate and check the Medical Board PHA Statistics Report if my role allows it.", "", ""),
                ("I can use Staff AI and verify sources before acting.", "", ""),
                ("I understand that Nursing Council data must remain separate.", "", ""),
            ],
            styles,
            [doc.width - 2.0 * inch, 1.0 * inch, 1.0 * inch],
        )
    )

    doc.build(story, onFirstPage=on_pdf_page, onLaterPages=on_pdf_page)
    return PDF_PATH


if __name__ == "__main__":
    docx = write_docx()
    pdf = write_pdf()
    print(docx)
    print(pdf)
