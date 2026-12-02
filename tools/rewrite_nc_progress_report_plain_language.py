"""Rewrite the Registrar pack in plain language using the supplied Word design."""
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "phase1_atp_renewal"
DESIGN = OUT / "NC_Platform Progress Report.docx"
WORD_FILE = OUT / "NC_Platform_Progress_Report_Plain_Language.docx"
EXCEL_FILE = OUT / "NC_Platform_Action_Plan_Plain_Language.xlsx"

PROGRESS = [
    ["Area", "Already in place", "Still needed"],
    ["Renewal application", "An online renewal form has been prepared.", "Council review of the form and corrections to the employment questions."],
    ["Supporting documents", "Documents can be attached and checked.", "Council agreement on which documents each type of applicant must provide."],
    ["Payment checks", "Officers can record and check payments.", "Approved fees, clear receipt checks and rules for any approved fee exemption."],
    ["Review and approval", "Applications can be reviewed, approved or rejected, with a record of actions taken.", "Clear staff duties and an easy way to return an application for correction."],
    ["ATP licence", "The platform can prepare a licence document after approval.", "Approved licence wording, signature, number, start date and expiry date."],
    ["User accounts", "Applicant accounts and staff access controls are available.", "Checks that each person reaches only their own records and authorised work."],
    ["Existing records", "Tools are available to bring in and review existing records.", "Check names, registration numbers, duplicates and who is entitled to renew."],
    ["Opening the service", "A separate place is available for staff to try the platform.", "An approved internet service, working emails, safety checks and tested recovery of saved information."],
]

PRIORITY_WORK = [
    ["Work to do first", "Why it matters and what needs to happen"],
    ["1. Agree the form and renewal rules", "The Registrar and Council officers need to confirm who can renew, the questions to ask, required documents, fees and licence dates. These decisions will guide the remaining work."],
    ["2. Correct the employment questions", "Some employment details needed by the approval process are missing from the current form. Applicants must be able to provide the right information, including what to provide if unemployed."],
    ["3. Protect each practitioner's record", "A renewal must be safely linked to the right person. Information entered in an application must not change an existing official record before the required checks and approval."],
    ["4. Check entitlement to renew", "The platform must follow Council rules for each applicant group and any restriction on practice. It must prevent improper renewal of a restricted or deceased person's record."],
    ["5. Get payments and licence dates right", "Staff-only entries must remain under staff control. Officers must confirm payments. The platform must use the approved renewal period and prevent two licences being approved for the same person and period."],
    ["6. Finish the whole application process", "Applicants need clear instructions for correcting missing information. Staff need clear responsibilities. Approval, licence preparation, delivery and follow-up must work together and be tested."],
]

STEPS = [
    ["Step", "Who is responsible", "What should happen"],
    ["1. Sign in and confirm identity", "Applicant and Council officer", "The applicant signs in. Their account is linked to the correct practitioner record. Uncertain matches go to an officer for checking."],
    ["2. Check who can renew", "Platform and Council officer", "Check the person's registration, applicant group and any restriction, using the rules approved by Council. Refer unusual cases to the right officer."],
    ["3. Complete the renewal form", "Applicant", "Show existing details for confirmation. Ask for current contact and employment information. Requests to change official identity details go through a separate check."],
    ["4. Attach documents and submit", "Applicant", "Attach the required documents and agree to the declaration. Give the applicant a reference number and confirmation that the application was received."],
    ["5. Check the application", "Council receiving officer", "Check that the information and documents are complete and readable. If something is missing or wrong, explain exactly what needs correction."],
    ["6. Make corrections", "Applicant and receiving officer", "The applicant corrects the same application and sends it back. Keep a record of earlier information and changes. Follow up overdue responses under Council's agreed procedure."],
    ["7. Confirm payment", "Authorised finance officer", "Check the receipt, amount and renewal period. Make sure the receipt has not been used improperly. Record any fee exemption approved by an authorised officer."],
    ["8. Assess the application", "Council reviewing officer", "Check the applicant's registration, supporting documents and any practice requirements approved by Council. Record the findings and recommendation. Refer unresolved issues for a decision."],
    ["9. Make the decision", "Registrar or authorised delegate", "Approve, return or reject the application under the agreed procedure. Record the decision and reasons, and tell the applicant what happens next."],
    ["10. Prepare the ATP licence", "Platform and authorised officer", "After approval, prepare the licence with the correct name, number, category, signature and dates. Keep the previous licence history and prevent duplicate licences."],
    ["11. Make the licence available", "Platform and support officer", "Let the applicant securely view or download the licence. Send the agreed notification. If a message fails, arrange follow-up without creating another licence."],
    ["12. Follow up and support users", "Council officers and computer support team", "Track delayed applications, payment questions, approved applications awaiting licences and failed messages. Help users, keep information safe and respond to service problems."],
]

DECISIONS = [
    ["Council decision needed", "What needs to be confirmed"],
    ["Who can renew", "Which groups are included, including any nurses, midwives, nurse aides or overseas applicants; and how expired or restricted cases are handled."],
    ["Proof of identity and registration", "Which records and documents confirm the applicant's identity and registration; and who checks requests to change official details."],
    ["Dates and renewal period", "When applications open and close, when a renewed licence starts and expires, and how early or late applications are handled."],
    ["Renewal form", "Approve the questions on the revised ATP renewal form (NC3), including contact and employment information."],
    ["Supporting documents", "Agree which documents are required for each group and what unemployed applicants may provide instead of an employer letter."],
    ["Practice requirements", "Confirm whether evidence of recent practice or professional learning is required, and any approved exceptions. No new requirement is assumed here."],
    ["Fees and payment", "Confirm fees, accepted payment methods, receipt checking and who may approve any fee exemption or other payment exception."],
    ["Staff duties and decisions", "Name who receives, checks, assesses and approves applications; agree correction deadlines, follow-up and how applicants raise concerns."],
    ["Licence and public checks", "Approve the licence appearance, signature and dates, and the limited details people may see when checking a licence online."],
    ["Day-to-day service", "Agree who provides support, how long information is kept, who may see it, expected response times and what happens during an outage."],
]

TIMELINE = [
    ["Suggested period", "Main work", "What should be achieved"],
    ["20 October - 20 November 2026", "Agree the form, rules, required documents, staff duties and people responsible.", "A clear, approved list of what the first phase must do."],
    ["Late November - December 2026", "Correct the form, protect existing records and separate applicant entries from staff-only entries.", "Show Council officers an improved application process by 18 December."],
    ["January - February 2027", "Complete the renewal checks, corrections, payment checks, approval and licence preparation.", "Aim to complete the main renewal functions by 26 February."],
    ["March - May 2027", "Test the full process and check the existing records needed for renewals.", "A complete version ready for wider staff and applicant testing by the end of May."],
    ["June - August 2027", "Council staff and a small group of applicants try the service. Correct the problems they find.", "A practical process that users can follow, with major problems resolved."],
    ["September - November 2027", "Check safe internet operation, email delivery, busy periods and recovery of saved information.", "Evidence that the service is safe and dependable."],
    ["December 2027 - January 2028", "Complete final checks, train staff, update records and arrange user support.", "Written Council and computer support approval of readiness by the end of January."],
    ["February 2028", "Rehearse opening day and recovery from problems. Make the final decision on opening.", "Staff, instructions and support ready; remaining serious problems resolved."],
    ["March 2028", "Open online ATP renewals on the date authorised by the Registrar.", "Closely monitor applications and provide support."],
]

READY = [
    ["Before opening", "What must be in place"],
    ["Council requirements agreed", "The form, applicant groups, documents, fees, dates and staff responsibilities are approved and correctly included."],
    ["Whole process tried by users", "Council officers and sample applicants can complete a renewal, including corrections and difficult cases. No serious problem remains that would stop safe opening."],
    ["Records and decisions protected", "People cannot change another person's record, obtain an improper renewal or receive duplicate licences for the same period. Staff can only perform authorised duties."],
    ["Payments and licences correct", "Receipts and any approved exemptions are checked. Licence details, dates and signatures are correct. Applicants can securely obtain their licences."],
    ["Service safe and dependable", "The approved internet service and emails work. Information is protected, busy periods have been tested, and saved information can be recovered if something goes wrong."],
    ["Staff and support ready", "Officers are trained. Applicants have clear instructions. Named officers handle questions, delays and service interruptions."],
    ["Final permission to open", "The Registrar and the responsible computer support team confirm readiness in writing before applications open."],
]

TASKS = [
    ["No.", "What needs to be done", "Suggested person responsible", "Suggested completion", "Current position", "How we will know it is done"],
    ["1", "Approve the first-phase work, renewal rules, revised form, documents, fees and licence dates.", "Registrar and nominated Council officers", "20 November 2026", "Needs Council confirmation", "The approved form and written renewal requirements are recorded."],
    ["2", "Make sure each account belongs to the right practitioner and application entries cannot change an official record before approval.", "Platform developer and Council records officer", "18 December 2026", "Still to be completed", "Officers see successful checks that one person cannot change another person's record."],
    ["3", "Correct employment questions so the form collects all details staff need, including information for unemployed applicants.", "Platform developer and officer reviewing the forms", "18 December 2026", "Still to be completed", "Employed and unemployed applicants can complete the form and staff can assess it without missing questions."],
    ["4", "Apply Council rules on who may renew and prevent improper renewal of restricted or deceased records.", "Registrar and platform developer", "29 January 2027", "Needs Council rules and completion", "Tests show permitted cases proceed and restricted cases are stopped or referred correctly."],
    ["5", "Use the agreed licence start and expiry dates and prevent duplicate renewals for the same person and period.", "Platform developer and Registrar", "29 January 2027", "Needs Council dates and completion", "Sample licences have correct dates; repeated submissions or approvals do not create duplicates."],
    ["6", "Keep staff-only entries under staff control and require authorised officers to check receipts and fee exemptions.", "Platform developer and finance officer", "18 December 2026", "Needs agreed duties and completion", "Applicants cannot make staff decisions; payments and exemptions have a clear record of approval."],
    ["7", "Provide a clear process for missing documents, corrections, resubmission, delays and unusual cases.", "Platform developer and Council officers", "26 February 2027", "Still to be completed", "Applicants can correct the same application and officers can see who must act next."],
    ["8", "Agree the included applicant groups and documents, then make the process work for each group.", "Registrar, records officer and officer reviewing the forms", "Decisions by 20 November 2026; changes by 26 February 2027", "Needs Council confirmation and completion", "Each approved group has suitable questions, documents and a tested renewal route."],
    ["9", "Approve the licence design, prepare correct licences, provide safe online licence checks and follow up failed messages.", "Registrar, platform developer and computer support team", "Main changes by 26 February 2027; full testing by May 2027", "Needs approval and completion", "Council approves sample licences; applicants can obtain them and permitted public checks work correctly."],
    ["10", "Check existing practitioner records, registration numbers, duplicates, restrictions and current licences before using them for renewal.", "Council records officer", "First review by May 2027; update before opening", "Still to be completed", "Uncertain records are listed for checking and confirmed records are linked to the right person."],
    ["11", "Arrange an approved internet service, working email, safety review, user testing and recovery of saved information.", "Department's computer support team, platform developer and Council testing lead", "Service checks by November 2027; written readiness approval by January 2028", "Needs organisational arrangements and testing", "Written testing results show safe operation, delivery of messages and successful recovery after a simulated problem."],
    ["12", "Train staff, name support officers and rehearse opening day and service interruptions.", "Registrar, Council officers and computer support team", "Preparation by January 2028; rehearsal in February 2028", "Still to be arranged", "Staff know their duties, user instructions are ready and the rehearsal is completed."],
]

PAGES = [
    ("1. Where the platform stands", [
        ("p", "The main parts of the renewal service are in place. They still need to be completed, checked together and approved before the service opens to applicants."),
        ("table", PROGRESS),
        ("h", "Checks completed so far"),
        ("p", "The review dated 20 October 2026 recorded 49 successful computer-based checks of selected functions. These checks are useful progress, but they do not replace Council officers and applicants trying the full renewal process. Real email delivery, internet operation, busy periods and recovery after a problem still need to be demonstrated."),
    ]),
    ("2. What needs attention first", [
        ("p", "The immediate priority is to finish and test the first phase for online Authority to Practise (ATP) renewals in March 2028. The following work should take priority over additional features or data requests."),
        ("table", PRIORITY_WORK),
        ("h", "What we need from the Registrar now"),
        ("p", "Confirm the first-phase requirements and nominate officers for forms, records, payments and testing. Agree who can make each decision. This will help the developer complete the work without repeated changes or delays."),
    ]),
    ("3. How an application should move: applying", [
        ("p", "This is the suggested process for Council review. Some parts already exist; others need completion. It should become the agreed written procedure before the service opens."),
        ("table", STEPS[:1] + STEPS[1:7]),
        ("h", "Keep applying simple"),
        ("p", "Applicants should have a clear Renew ATP button and simple instructions. They should not need access to staff administration tools to renew their own licences. Staff who need those tools must request and receive separate permission."),
        ("p", "If a person's details cannot be matched confidently, an officer should check the case. The platform should not create a second practitioner record simply to allow the application to continue."),
    ]),
    ("4. How an application should move: deciding", [
        ("table", STEPS[:1] + STEPS[7:]),
        ("h", "Show clearly what happens next"),
        ("p", "Applicants and officers should be able to see whether an application is received, being checked, waiting for a correction, waiting for payment confirmation, awaiting the Registrar's decision, approved or rejected. A reason should be recorded whenever work is put on hold."),
        ("p", "Approval, preparation of the licence and delivery are separate steps. An approved application may still be waiting for its licence. A failed email must be followed up; it must not cancel an approval or create a second licence. A licence is valid only for the dates and conditions approved by Council."),
        ("p", "The Registrar must agree who receives, checks, recommends and approves applications. Maintaining the computer service does not, by itself, give a person permission to make Council decisions."),
    ]),
    ("5. Decisions needed from Council", [
        ("p", "The following decisions are needed to finish the form and application process correctly. The report does not set new fees, practice requirements or licence periods."),
        ("table", DECISIONS),
        ("h", "Information sharing and other requests"),
        ("p", "Requests for Council information must go formally through the Office of the Registrar. No Council information should be released without prior authorisation. Data-sharing arrangements must wait for the appropriate written agreements (MOUs), including with DHERST."),
        ("p", "Additional education reports, stakeholder data requests and other new activities should wait. Medical Board work should be managed separately and must not delay this Nursing Council priority."),
    ]),
    ("6. Suggested timetable and possible delays", [
        ("p", "March 2028 remains the target month for opening online ATP renewals. The dates below are suggestions for agreement with the Registrar, not confirmed commitments. They depend on timely decisions, staff availability and the department's computer support arrangements."),
        ("table", TIMELINE),
        ("h", "What could delay progress"),
        ("p", "The main risks are late decisions on forms and rules, incomplete practitioner records, officers being unavailable for testing, and delays in arranging safe internet operation. Nominate responsible officers now, set time aside for testing and raise delays early. Testing must also include applicants with slow internet or limited computer experience."),
    ]),
    ("7. What must be ready before opening", [
        ("table", READY),
        ("h", "How progress will be reported"),
        ("p", "Review the work list each week. Give the Registrar a monthly update showing what has been completed, what is still outstanding, decisions needed, problems found in testing and any change to the timetable. Once users begin testing, also report delayed applications, payment questions, licences awaiting preparation and messages that could not be delivered."),
        ("h", "What this report is based on"),
        ("p", "This report uses the platform review and checks recorded on 20 October 2026. It is a simpler explanation of those findings, not a new assessment or confirmation that the service is ready to open. The accompanying work list provides suggested responsibilities and dates for follow-up."),
    ]),
]


def make_table(doc, rows, widths=None):
    table = doc.add_table(rows=0, cols=len(rows[0]))
    table.style = "Colorful Shading Accent 5"
    table.autofit = False
    widths = widths or ([2.05, 4.92] if len(rows[0]) == 2 else [1.30, 2.65, 3.02])
    for column, width in zip(table.columns, widths):
        column.width = Inches(width)
    for index, values in enumerate(rows):
        row = table.add_row()
        for cell, content, width in zip(row.cells, values, widths):
            cell.width = Inches(width)
            cell.text = content
            for p in cell.paragraphs:
                p.paragraph_format.space_after = Pt(5)
                p.paragraph_format.space_before = Pt(3)
                p.paragraph_format.line_spacing = 1
                for run in p.runs:
                    run.font.name = "Times New Roman"
                    run.font.size = Pt(12)
                    run.bold = index == 0
                    run.font.color.rgb = RGBColor.from_string("000000")
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if index == 0:
            props.append(OxmlElement("w:tblHeader"))
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def make_docx():
    doc = Document(DESIGN)
    cover = [deepcopy(p._p) for p in doc.paragraphs[:9]]
    report_title = deepcopy(doc.paragraphs[9]._p)
    body = doc._element.body
    for element in list(body):
        if element.tag != qn("w:sectPr"):
            body.remove(element)
    for element in cover:
        body.insert(len(body) - 1, element)
    body.insert(len(body) - 1, report_title)
    title = doc.paragraphs[-1]
    title.clear()
    run = title.add_run("Platform progress report\nFirst phase: online ATP renewals")
    run.font.name, run.font.size = "Times New Roman", Pt(24)
    run.font.color.rgb = RGBColor.from_string("000000")
    doc.styles["Normal"].font.name = "Times New Roman"
    doc.styles["Normal"].font.size = Pt(14)
    doc.styles["Normal"].paragraph_format.space_after = Pt(7)
    doc.styles["Normal"].paragraph_format.line_spacing = 1
    for name in ["Heading 1", "Heading 2"]:
        doc.styles[name].font.name = "Times New Roman"
        doc.styles[name].font.size = Pt(16)
        doc.styles[name].font.color.rgb = RGBColor.from_string("12384C")
        doc.styles[name].paragraph_format.space_before = Pt(9)
        doc.styles[name].paragraph_format.space_after = Pt(6)
    meta = doc.add_paragraph()
    r = meta.add_run("To: Romanah Kuaisombi, Registrar\nPrepared by: Darren | Report date: 20 October 2026\nFor Registrar review | Target opening: March 2028")
    r.bold = True
    r.font.size = Pt(14)
    doc.add_heading("Overall progress", 2)
    doc.add_paragraph("The main parts of the online renewal service are in place. More work and testing are needed before applicants can use it. The immediate focus is to agree the renewal form and rules, finish the application process and make sure it works safely from start to finish.")
    doc.add_paragraph("The aim is to be ready for the first online renewal of Authority to Practise (ATP) licences in March 2028.")
    for title, blocks in PAGES:
        doc.add_page_break()
        doc.add_heading(title, 1)
        for kind, content in blocks:
            if kind == "p":
                doc.add_paragraph(content)
            elif kind == "h":
                doc.add_heading(content, 2)
            else:
                widths = None
                if title.startswith("1."):
                    widths = [1.28, 2.55, 3.14]
                elif title.startswith(("3.", "4.")):
                    widths = [1.60, 1.65, 3.72]
                elif title.startswith("6."):
                    widths = [1.58, 2.70, 2.69]
                make_table(doc, content, widths)
    section = doc.sections[0]
    footer = section.footer.paragraphs[0]
    footer.clear()
    footer.add_run("For Registrar review | 20 October 2026 | Page ")
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    footer._p.append(fld)
    for run in footer.runs:
        run.font.name, run.font.size = "Times New Roman", Pt(9)
    doc.core_properties.title = "Nursing Council platform progress report - plain language"
    doc.core_properties.subject = "Progress, outstanding work and suggested timetable for March 2028 ATP renewals"
    doc.core_properties.author = "Darren"
    doc.core_properties.comments = "Rewritten in plain language using NC_Platform Progress Report.docx as the design reference."
    doc.save(WORD_FILE)


def make_workbook():
    book = Workbook()
    about = book.active
    about.title = "Read first"
    for row in [
        ["Nursing Council platform work list", "For Registrar review - 20 October 2026"],
        ["Purpose", "A simple work list for preparing the first online ATP renewals in March 2028."],
        ["Main message", "The main parts exist. More work, Council decisions and testing are needed before opening to applicants."],
        ["Dates and responsibilities", "These are suggestions for agreement with the Registrar. They are not confirmed commitments. Add the agreed person and date to the work list."],
        ["How to use this file", "Review the work list weekly. Record progress, problems and completion details. Give the Registrar a monthly update."],
        ["What the checks mean", "The review recorded 49 successful computer-based checks on 20 October 2026. This does not show that the whole service is ready. Council staff and applicants must also try it."],
        ["Information sharing", "Send requests formally through the Office of the Registrar. No Council information should be released without prior authorisation. Appropriate written agreements are needed before stakeholder data-sharing arrangements, including with DHERST."],
        ["Other activities", "Additional education reports, data requests and new features should wait. Separate Medical Board work must not delay Nursing Council ATP renewals."],
        ["About this version", "This file explains the existing report in plain language. It does not introduce new Council rules or record completion of unfinished work."],
    ]:
        about.append(row)
    for name, rows in [("Work list", TASKS), ("Application steps", STEPS), ("Council decisions", DECISIONS), ("Suggested dates", TIMELINE), ("Before opening", READY), ("Progress so far", PROGRESS)]:
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
        if name == "Work list":
            for i, heading in enumerate(["Agreed person", "Agreed date", "Latest update or problem", "Date completed and record of completion"], 7):
                sheet.cell(1, i, heading)
        elif name == "Council decisions":
            for i, heading in enumerate(["Council decision", "Approved by and date"], 3):
                sheet.cell(1, i, heading)
        elif name == "Before opening":
            for i, heading in enumerate(["Ready?", "Record of checks and approval"], 3):
                sheet.cell(1, i, heading)
    for sheet in book:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
        sheet.print_title_rows = "1:1"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        for row in sheet:
            max_lines = 1
            for cell in row:
                cell.font = Font(name="Times New Roman", size=12, bold=cell.row == 1, color="000000")
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if cell.row == 1:
                    cell.fill = PatternFill("solid", fgColor="A1D5E1")
                elif cell.row % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="EAF3F8")
            sheet.row_dimensions[row[0].row].height = 34 if row[0].row == 1 else 100
        for i in range(1, sheet.max_column + 1):
            if sheet.title == "Work list":
                width = [8, 80, 42, 44, 35, 85, 30, 25, 55, 55][i-1]
            elif sheet.title == "Read first":
                width = [36, 110][i-1]
            elif sheet.title == "Application steps":
                width = [35, 40, 100][i-1]
            else:
                width = 36 if i == 1 else 75
            sheet.column_dimensions[get_column_letter(i)].width = width
    book.save(EXCEL_FILE)


if __name__ == "__main__":
    make_docx()
    make_workbook()
    print(WORD_FILE)
    print(EXCEL_FILE)
