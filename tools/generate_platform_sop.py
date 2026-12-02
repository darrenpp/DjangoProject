"""Create a plain-language, approval-ready SOP using the supplied report design."""
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs/phase1_atp_renewal/NC_Platform Progress Report.docx"
OUT = ROOT / "docs/platform_sop"
NAME = "NCMB_Platform_Standard_Operating_Procedure_Draft_v1"


PAGES = [
    ("1. About this procedure and approval", [
        ("table", [
            ["Document detail", "Entry"],
            ["Suggested reference / version", "NCMB-SOP-001 / Draft version 1.0"],
            ["Prepared by / date", "Darren / 20 October 2026"],
            ["Owners", "Nursing Council Registrar and Medical Board Registrar, each for their own office; the department's computer support team for service operation."],
            ["Effective date", "Not yet effective. To be entered after approval and confirmation that the required controls work."],
            ["Nursing Council approval", "Name: __________________  Signature: __________________  Date: __________"],
            ["Medical Board approval", "Name: __________________  Signature: __________________  Date: __________"],
            ["Computer support acceptance", "Name: __________________  Signature: __________________  Date: __________"],
            ["Next review", "Suggested: 12 months after approval, or sooner if rules, forms or platform functions change."],
        ]),
        ("h", "Purpose and scope"),
        ("p", "Give applicants and staff a clear, consistent way to use the platform for registration work, renewals, documents, payments, decisions, licences, records and support. Shared procedures apply to both offices. Each office keeps control of its own records and decisions."),
        ("p", "The detailed renewal procedure focuses on Nursing Council Authority to Practise (ATP) renewals planned for March 2028. Other application types and Medical Board cases must follow the requirements approved by their own Registrar. This document does not create new fees, practice requirements or licence periods."),
        ("h", "Important limit"),
        ("p", "This is a draft operating procedure, not permission to open the service to the public. Some required functions are still being completed. If a step cannot be performed safely, stop at that point, record the issue and ask the supervisor and support team to resolve it. Do not bypass a check or use an approval button to force progress."),
    ]),
    ("2. Who does what", [
        ("table", [
            ["Person or role", "Main responsibility"],
            ["Applicant", "Provide accurate information and documents, keep account details private, pay approved fees and respond to requests for corrections."],
            ["Receiving / data entry officer", "Check the correct office and application type, locate the right record, receive documents, enter information accurately and follow up missing items."],
            ["Finance officer", "Check payment evidence, the approved amount and any authorised exemption. Resolve uncertain or reused receipts before recommending progress."],
            ["Reviewing officer", "Assess identity, registration and supporting evidence against the approved requirements. Record findings and unresolved concerns."],
            ["Registrar / authorised delegate", "Approve office rules and staff duties; decide or refer applications within written authority; authorise exceptions, information sharing and licence decisions."],
            ["Issuing / collection officer", "Check an approved licence before delivery, confirm the recipient and record handover. Do not treat collection as an approval."],
            ["System administrator / computer support team", "Set up authorised accounts, maintain safe operation, monitor access and delivery problems, protect backups and restore service. A technical role alone is not regulatory decision authority."],
        ]),
        ("h", "Agree duties before work begins"),
        ("n", "Each Registrar names the officers, delegates and substitutes for their office. Record what each person may do and any limits on that authority."),
        ("n", "Separate entry, payment checking and final approval where required by the approved duties. Staff must not approve their own application. Any conflict of interest goes to the Registrar for reassignment."),
        ("n", "Check the actual access provided by the platform. A visible button is not permission to use it. If access is broader than the person's approved duties, the administrator must correct or withhold that access before use."),
        ("n", "Never use the other office's forms, records or approval route to work around missing access. Refer wrongly routed cases to an authorised officer without copying private records into the wrong office."),
    ]),
    ("3. Accounts, staff access and starting work", [
        ("h", "Sign in safely"),
        ("n", "Use the approved platform address and your own account. Complete any required sign-in verification. Never share a password or verification code."),
        ("n", "Check that the correct office and role are shown. If the wrong office appears, stop and contact the administrator. Do not search or change records outside your duties."),
        ("n", "If you cannot sign in, use the approved password-reset route or contact support. Staff must not reset another person's access without checking identity and following the authorised process."),
        ("h", "Request staff tools"),
        ("n", "A new staff user requests a staff account with the correct work and office details. Staff sign-in requires the Registrar's role approval and System Admin approval."),
        ("n", "An eligible reviewer who needs operational tools selects Request Data Entry Access. The platform shows Data Entry Request Pending while the request is awaiting a decision. If the button is absent, contact the supervisor; do not change account details to obtain it."),
        ("n", "The authorised Registrar or System Admin checks the request through Staff Inbox & Chat, confirms the work required and records the access decision. The administrator checks what functions that access will unlock before it is used."),
        ("n", "After approval, sign out and back in if needed. Applicants do not require staff tools to submit their own renewals. Report a change of job or departure so access can be removed promptly."),
        ("h", "Start and finish each day"),
        ("n", "At the start, read service notices, review assigned applications and messages, check urgent and overdue items, and confirm any handover from the previous officer."),
        ("n", "When leaving a desk, lock the screen. Before finishing, save work, record the next action on outstanding cases, hand over urgent matters and sign out. Secure printed papers and any authorised downloads."),
    ]),
    ("4. Nursing Council renewal: receive the application", [
        ("h", "Applicant and receiving officer"),
        ("n", "The applicant signs in through the approved renewal route. Confirm the account is safely linked to the correct practitioner record before any live renewal is processed."),
        ("n", "Use the approved ATP renewal form (NC3). Check the applicant group and renewal period. A first registration or change from provisional to full registration follows its own approved process; it is not automatically a renewal."),
        ("n", "Compare the name, registration or practitioner number and other approved identity details with the official record. A similar name or an entry in an imported list is not enough to prove identity or entitlement to renew."),
        ("n", "If the identity is uncertain, record the case for an authorised identity check. Do not create a second practitioner or change the original record simply to let the application continue."),
        ("n", "Complete current contact, address and employment information. Follow the approved questions for employed and unemployed applicants. Leave officer decisions, verified payment details, stamps and allocated licence numbers to authorised staff."),
        ("n", "Attach the documents required for that applicant group and complete the declaration. The receiving officer checks that documents are readable, complete and linked to the correct person and application."),
        ("n", "Submit once and keep the application reference and confirmation. If the screen does not confirm receipt, check whether the application already exists before submitting again."),
        ("h", "Assisted entry and paper applications"),
        ("p", "Only authorised staff may enter an application on someone's behalf. Confirm identity, use the signed source documents, identify the entering officer and keep the applicant's declaration. Do not sign for the applicant or invent missing information. Use an assisted or paper route only where the Registrar has approved it."),
        ("h", "Known work that must be resolved"),
        ("p", "The October review found that some employment questions did not match the approval checks, and that existing-record changes need stronger protection. Do not treat this procedure as proof those issues are fixed. Confirm safe handling in staff testing before live processing."),
    ]),
    ("5. Check documents and request corrections", [
        ("h", "Receiving and reviewing officers"),
        ("n", "Open the application and check its reference, person, office, application type and period. Use the approved document list for that case, not a checklist copied from a different category."),
        ("n", "Read each original document. Check names, dates, signatures and missing pages. Automated reading or suggested text must be compared with the source before it is accepted."),
        ("n", "Use Refresh Checklist where authorised and check that the requirements shown match the approved list. Only select Accept after the item has been checked."),
        ("n", "Do not use Waive to clear a missing document unless the Registrar's approved procedure permits an exception and the required written authority is on the file. A button on the screen does not approve the exception."),
        ("n", "If information is missing, record precisely what is wrong, what the applicant must provide, who will follow up and the response date allowed by the approved procedure."),
        ("n", "Contact the applicant through an approved channel, using the application reference. Ask for corrections to the same application where possible. Keep the previous submission and the corrected version."),
        ("n", "When corrections arrive, check the changed items and any other affected requirement. Record who checked them and when. Never replace original evidence without preserving its history."),
        ("h", "If a correction function is not available"),
        ("p", "Keep the case pending and record the next action in an approved restricted work list linked to the application reference. Alert the supervisor and support team. Use only a tested, authorised alternative; do not create duplicate applications or silently change the official register. Missing response deadlines, withdrawals and closure must follow the Registrar's agreed rules."),
    ]),
    ("6. Confirm payments and exceptions", [
        ("h", "Authorised finance officer"),
        ("n", "Check the approved fee schedule for the office, application type, applicant group, renewal period and date. If the fee is not approved or is unclear, refer it to the Registrar or finance authority. Do not use a sample or suggested amount."),
        ("n", "Check the receipt number, payer, amount, payment date and collection point against the approved Treasury or finance evidence. A receipt uploaded by an applicant is a claim until verified."),
        ("n", "Confirm that the receipt belongs to this application and has not been used for an unauthorised second payment claim. Investigate a mismatch, altered receipt, short payment or duplicate before confirming it."),
        ("n", "Record the evidence checked, result, checking officer and date. Use Verify Linked Payment only after that check and only if your role is authorised. Confirm the resulting payment status is correct."),
        ("n", "For an exemption or other payment exception, keep the written decision, decision maker, reason and affected application. Only an authorised person may approve it. Applicants and data entry officers must not approve their own exception."),
        ("n", "If payment cannot be confirmed, keep it unresolved, state the reason and refer it to the finance officer responsible. Tell the applicant what evidence is needed through the approved channel."),
        ("h", "Payment is not approval"),
        ("p", "A confirmed payment does not approve an application, renew a licence or prove entitlement to practise. Do not promise a refund, credit, extra fee or exemption unless it is covered by the approved finance procedure."),
        ("h", "Medical Board payments"),
        ("p", "Medical Board fee and evidence requirements need their own written approval. Do not assume Nursing Council fees apply. Do not collect or confirm a public payment for a Medical Board route until the required amount and process have been approved and correctly entered."),
    ]),
    ("7. Assess the case and record the decision", [
        ("h", "Reviewing officer"),
        ("n", "Check identity, existing registration, applicant group, renewal period and any restriction on practice. Investigate duplicate records, conflicting identities, a deceased record or other serious concern before proceeding."),
        ("n", "Confirm the documents, payment or authorised exception and declarations are complete. Check recent practice or professional learning only where Council has approved a requirement for that applicant group."),
        ("n", "Record the facts checked, any unresolved issue and a recommendation. Send the application to the Registrar or the officer with written authority for that decision. Do not change a restriction without the appropriate formal decision."),
        ("h", "Registrar or authorised decision maker"),
        ("n", "Confirm your authority and any conflict of interest. Review the recommendation, evidence, payment result and unresolved warnings. Refer cases requiring a committee or another authority through the approved route."),
        ("n", "Approve only when all applicable requirements are met or a permitted exception has been formally authorised. Use Approve Through Workflow only for an approved route; record the decision and any conditions. Complete any required personal attestation or signature yourself."),
        ("n", "For an application needing more information, return it under the corrections procedure. For rejection, record clear reasons and use Reject Application only when authorised. Advise the applicant of the decision and any approved reconsideration or appeal route."),
        ("n", "Confirm the saved result, decision maker and date. If the history or required reason is missing, report the fault and retain the signed decision through the approved recordkeeping process. Do not click approval repeatedly."),
        ("h", "Dates and authority"),
        ("p", "Confirm the approved renewal start and expiry dates before an ATP is issued. Do not assume the platform's existing year-end date is the Council's approved period. Technical administrators must not make regulatory decisions unless separately authorised in writing."),
    ]),
    ("8. Issue, deliver and record licence collection", [
        ("h", "Authorised issuing officer"),
        ("n", "Confirm the application is approved and any conditions are met. Check that no licence has already been issued for the same person, type and period. Stop if the record is restricted or conflicting information remains."),
        ("n", "Check the approved name, registration number, licence number, category, start and expiry dates, wording and signature. If the platform cannot produce these correctly, hold issuance and report the problem."),
        ("n", "For an approved, tested route, use Issue Official Document and the authorised delivery option. Select Generate and Send once. Check the saved document and the Issued Documents list."),
        ("n", "Confirm the licence is available only to the correct recipient. Check mailbox and email results separately; a Sent label alone does not prove every chosen channel succeeded."),
        ("n", "If a message fails, refer it for delivery follow-up using the existing issued document. Do not select Generate and Send repeatedly to retry an email. Replacements or corrected licences need authorised handling and a record of what they replace."),
        ("h", "Paper collection"),
        ("n", "Use the appropriate ATP or licence collection register. Check the already-issued certificate and the identity of the collector. A representative must provide the authority required by the office's approved procedure."),
        ("n", "Record the certificate number, applicant, collection date, collector, required contact details, signature evidence and handing-over officer. Keep any signed collection page securely linked to the entry."),
        ("p", "A collection entry records handover of an already-issued licence. It does not approve, issue, renew or confirm payment. Use the correct register; overseas and temporary categories must not be assumed to be the same."),
        ("h", "Online licence checks"),
        ("p", "Use only the approved public verification function and permitted details. Do not promise that a verification code or link works for every form: the current registration verification route must be separately checked for ATP renewals. Never publish identity documents, receipts or private contact details."),
    ]),
    ("9. Medical Board application procedure", [
        ("p", "Medical Board officers follow the shared access, records, payment and decision controls in this SOP. They must also use a written process approved for the specific Medical Board application. Nursing Council renewal rules do not authorise a Medical Board decision."),
        ("n", "Confirm the application belongs to the Medical Board. Identify whether it concerns initial registration, renewal, specialist registration, a community health worker, a health extension officer, a facility or a training institution."),
        ("n", "Select only the correct approved form. If that form is not available, stop and refer the case to the Medical Board Registrar. Do not substitute a Nursing Council form or another Medical Board category."),
        ("n", "Use the Medical Board's approved list of identity, qualification, practice, employer or facility evidence. Check the person or organisation, documents and any conditions or restrictions."),
        ("n", "Refer payment checks to the authorised finance officer. Confirm both the approved fee and the evidence standard. A form or software setting that does not ask for payment is not proof that no fee applies."),
        ("n", "Record the assessment and send it through the required professional, committee or Board review before the final authorised decision. Keep referrals, recommendations, meeting decisions and conditions with the application."),
        ("n", "Communicate the decision, issue only the correct approved document and check its dates and conditions. Record delivery and retain the evidence. Use the common correction and support procedures for unresolved cases."),
        ("h", "Confirm the workflow before live use"),
        ("p", "The Medical Board Registrar must confirm the form, documents, fees, checking officer, specialist or committee referral, final decision authority, licence dates and exception route for each application type. Staff must test that complete route, and the Medical Board and computer support team must approve readiness before it opens."),
        ("p", "Some forms and functions remain under development. This SOP does not remove those restrictions or approve fees. Additional Medical Board work must be planned separately from the Nursing Council's immediate ATP renewal priority."),
    ]),
    ("10. Documents, imported lists and corrections", [
        ("h", "Store and link documents"),
        ("n", "Use Document Repository or the approved application attachment area. Check the office and folder before upload. Use a clear title and the correct application or practitioner reference; add document type and source details where available."),
        ("n", "Open the saved file and check readability and its link to the right case. Do not put private documents in shared reference folders or the other office's records. Keep paper originals under the approved records procedure."),
        ("n", "Add corrections as a new version, with the reason, source, officer and date. Preserve earlier official evidence. Retention and disposal must follow an approved records policy; this SOP sets no automatic deletion period."),
        ("h", "Import and check lists"),
        ("n", "Only authorised staff may import an approved source file. Keep the original, record who supplied it, its date and the responsible office, and confirm the permitted purpose before import."),
        ("n", "Review the file before adding records. Check headings, names, numbers, dates, institution names and duplicates. Check a sample against the original and review every flagged or uncertain row. Do not invent replacement dates, fees or identities."),
        ("n", "After import, compare accepted, rejected and unresolved totals. Confirm the source and records appear in the correct office and, for grouped institution records, under Imported Institution Lists. Refer missing or incorrect groups for review."),
        ("n", "Do not merge people because their names are similar. Use approved identity checks. Correct institution names and recognised status only against a reliable, current reference approved by the responsible office; keep the earlier value and reason for change."),
        ("h", "Meaning of an imported record"),
        ("p", "An imported list, an institution grouping or a collection-register entry is not an approval of registration or a licence. Keep uncertain records separate for review. Training and institution reporting is secondary to completing the Nursing Council ATP first phase unless needed to resolve an application."),
    ]),
    ("11. Messages, reports and information sharing", [
        ("h", "Applicant messages and complaints"),
        ("n", "Check the authorised office inbox and assigned enquiries. Link each message to its reference, assign an officer and record the next action. Verify the recipient before replying or attaching documents."),
        ("n", "An email or enquiry is not itself an approved application or licence decision. Explain the correct application route and transfer relevant evidence to the authorised case without changing the register automatically."),
        ("n", "Record complaints and allegations factually and restrict access to authorised staff. Alert the Registrar promptly to urgent safety concerns or suspected fraud. Refer formal investigation or discipline through the approved case procedure; an allegation alone does not authorise a licence change."),
        ("h", "Reports and outside requests"),
        ("n", "For an internal report, confirm the office, date range, record types and who is authorised to receive it. Check for duplicate or incomplete records and explain limitations. Keep applicant, approved, issued and collected counts distinct."),
        ("n", "Log every outside request: requester, purpose, information sought, date, proposed recipient and requested use. Refer it formally to the Registrar before sending any information."),
        ("n", "For Nursing Council information, no release is permitted without prior authorisation. Data-sharing arrangements must await appropriate written agreements, including with DHERST. Any Medical Board release requires its own office's approval."),
        ("n", "After written approval and any required agreement, an authorised officer prepares only the permitted information, checks the recipient and approved transfer method, obtains the required final check and keeps a record of what was released and by whom."),
        ("h", "Protect private information"),
        ("p", "Do not send private files to personal accounts or unapproved messaging, public links or external AI tools. Automated summaries do not approve decisions or disclosure. Keep the public licence check limited to approved information. New education analyses and additional data requests must not displace the immediate Nursing Council renewal work."),
    ]),
    ("12. Service problems, safety and recovery", [
        ("h", "When something fails"),
        ("n", "Stop the affected action. Note the time, office, reference, action attempted and message shown. Check whether the action already succeeded before trying again, especially for submissions, payments and licences."),
        ("n", "Report the issue to the designated support officer and supervisor using the approved contact list. For suspected unauthorised access, wrong-person disclosure, missing records or improper licence changes, notify the Registrar and support team immediately."),
        ("n", "Keep the original evidence and relevant records. Do not delete logs, change questionable receipts or attempt repairs to the stored information. Use screenshots only where authorised and protect any personal information they contain."),
        ("n", "The supervisor records the case, affected functions, officer responsible and next update. Use a paper or assisted alternative only if it was approved in advance and can preserve references, identity checks and payment evidence. Do not issue unapproved licences during an outage."),
        ("h", "Computer support team"),
        ("n", "Assess the problem and, where necessary, restrict the affected account or function. Preserve evidence, advise the Registrar of the impact and arrange authorised repairs. Test important changes away from live records first."),
        ("n", "Maintain monitored backups at least daily under the approved plan, with a protected copy away from the main computer. Include the register, uploaded evidence and private collection documents. Report backup failures and test recovery regularly."),
        ("n", "Before restoring or reopening, agree the recovery point and any effect on recent work with the authorised service owner. Recover in a safe separate setting first where possible. Check sign-in, records, documents, payments, decisions and licence access."),
        ("n", "Reconcile work received during the interruption, avoid duplicate entries and obtain the required permission to reopen. Record what happened, how it was fixed and whether applicants need an authorised update."),
        ("p", "The support plan must name contacts, response arrangements and acceptable recovery times. These must be agreed before launch. Do not assume that a backup exists or that restoring it is safe merely because a backup button is available."),
    ]),
    ("13. Daily oversight and permission to open", [
        ("table", [
            ["When", "Responsible officers check"],
            ["Each working day", "New applications, corrections, payment questions, pending decisions, approved cases awaiting licences, failed delivery, urgent enquiries and service or backup warnings. Assign an owner to each unresolved issue."],
            ["Each week", "Delayed cases, repeated errors, uncertain imported records, access changes, incidents and open development tasks. Agree the next action and escalate decisions that are blocking work."],
            ["Each month", "Give each Registrar their office's progress report: completed work, outstanding decisions, testing results, case delays, support issues and timetable changes. Confirm who owns each follow-up."],
            ["After a change or incident", "Check affected forms, access, payment checks, approval, licences and documents. Update staff instructions and obtain the required authority before using the changed process."],
        ]),
        ("h", "Before public applications open"),
        ("n", "Approve the form, documents, applicant groups, fees, practice rules where applicable, licence dates and staff duties. Confirm these match what the platform actually does."),
        ("n", "Council staff and sample applicants must complete successful tests of normal, corrected, rejected and unusual cases. Test wrong-person access, duplicate renewal, restrictions, payments and failed delivery. Resolve serious problems before opening."),
        ("n", "Confirm the approved internet address, safe sign-in, working email, private document access, busy-period performance and recovery of saved information. Train officers and publish approved applicant instructions."),
        ("n", "Obtain written approval from the relevant Registrar and computer support authority. Nursing Council online ATP renewals target March 2028, on the date the Registrar authorises. Medical Board opening requires its separate approval."),
        ("h", "Keep this SOP current"),
        ("p", "The owners keep one approved current version, record changes and withdraw superseded copies from routine use. Review after rule, form, role or service changes and at the agreed review date. Keep staff acknowledgement and training records."),
    ]),
    ("Appendix A. Application check and handover", [
        ("p", "Office: __________________  Application type: __________________\nReference: __________________  Renewal period, if relevant: __________________\nOfficer: __________________  Check date: __________________"),
        ("table", [
            ["Check before recommending approval", "Result / reason / record reference"],
            ["Correct office, form and person; identity and registration checked", "__________________________________"],
            ["Applicant group, renewal period and restrictions checked", "__________________________________"],
            ["Required information, documents and declarations complete", "__________________________________"],
            ["Corrections checked and earlier evidence retained", "__________________________________"],
            ["Payment verified, or written authorised exception recorded", "__________________________________"],
            ["Approved practice requirements checked, where applicable", "__________________________________"],
            ["No unresolved duplicate, identity conflict or serious concern", "__________________________________"],
            ["Assessment, recommendation and decision authority recorded", "__________________________________"],
        ]),
        ("h", "Next action and handover"),
        ("p", "Next action: __________________________________________________\nResponsible officer: ____________________________________________\nWaiting for: ___________________________________________________\nFollow-up date under approved procedure: ________________________\nDocuments / decision references: _________________________________"),
        ("h", "After approval"),
        ("p", "Confirm the approved licence details and dates, whether a document already exists, who issued it and the delivery result. Record collection separately if applicable. An incomplete check remains unresolved; do not mark it complete simply to move the case forward."),
        ("p", "This sheet supports the application record. It does not itself authorise payment, approve an application or issue a licence. Store it in the correct restricted office file."),
    ]),
    ("Appendix B. Local contacts and decisions", [
        ("p", "Complete this page before the SOP takes effect. Keep personal contact details within authorised staff access. The emergency and out-of-hours arrangements must be agreed with the responsible office and support team."),
        ("table", [
            ["Contact / responsibility", "Name and approved contact route"],
            ["Nursing Council Registrar / delegate", "__________________________________"],
            ["Medical Board Registrar / delegate", "__________________________________"],
            ["Receiving and records supervisors", "__________________________________"],
            ["Finance / receipt verification", "__________________________________"],
            ["System administrator / service support", "__________________________________"],
            ["Urgent safety or access incident escalation", "__________________________________"],
            ["Backup and recovery authority", "__________________________________"],
        ]),
        ("h", "Documents to approve or confirm"),
        ("p", "Keep an approved reference for each office's forms, documents, eligibility rules, fees and exceptions, licence dates, decision and delegation limits, correction deadlines, retention and disposal, information sharing, support hours and recovery times. Do not fill gaps by copying the other office's rules."),
        ("h", "Issue or incident record"),
        ("p", "Reference / office: ______________________________________________\nReported by and time: __________________________________________\nWhat happened and what was affected: ___________________________\nImmediate action and person responsible: _________________________\nNext update / agreed follow-up: __________________________________\nResolution, checks and authority to resume: ________________________"),
        ("p", "Use an approved restricted case or issue log for continuing updates. Record decisions, evidence and closure; share only with the officers who need them."),
    ]),
]


def set_font(run, size, bold=None, color="000000"):
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(color)
    if bold is not None:
        run.bold = bold
    fonts = run._r.get_or_add_rPr().find(qn("w:rFonts"))
    if fonts is not None:
        for key in ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme"):
            fonts.attrib.pop(qn("w:" + key), None)


def heading(doc, text, level):
    p = doc.add_heading(text, level)
    for r in p.runs:
        set_font(r, 17 if level == 1 else 15, True, "12384C")
    return p


def table(doc, rows, widths=None):
    t = doc.add_table(rows=0, cols=2)
    t.style = "Colorful Shading Accent 5"
    t.autofit = False
    widths = widths or [2.13, 4.84]
    for c, w in zip(t.columns, widths):
        c.width = Inches(w)
    for index, values in enumerate(rows):
        row = t.add_row()
        for cell, value, width in zip(row.cells, values, widths):
            cell.width = Inches(width)
            cell.text = value
            for p in cell.paragraphs:
                p.paragraph_format.space_before = Pt(3)
                p.paragraph_format.space_after = Pt(5)
                p.paragraph_format.line_spacing = 1
                for r in p.runs:
                    set_font(r, 12, index == 0)
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if index == 0:
            props.append(OxmlElement("w:tblHeader"))
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    doc = Document(DESIGN)
    cover = [deepcopy(p._p) for p in doc.paragraphs[:9]]
    body = doc._element.body
    for el in list(body):
        if el.tag != qn("w:sectPr"):
            body.remove(el)
    for el in cover:
        body.insert(len(body) - 1, el)
    for i, text in [(4, "PAPUA NEW GUINEA\nREGULATORY PLATFORM"), (5, "NURSING COUNCIL & MEDICAL BOARD")]:
        p = doc.paragraphs[i]
        p.clear()
        r = p.add_run(text)
        set_font(r, 25, True, "12384C")
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(14)
    normal.paragraph_format.space_after = Pt(7)
    normal.paragraph_format.line_spacing = 1
    for style in ["Heading 1", "Heading 2"]:
        doc.styles[style].paragraph_format.space_before = Pt(9)
        doc.styles[style].paragraph_format.space_after = Pt(6)
    p = doc.add_paragraph(style="Title")
    r = p.add_run("Standard Operating Procedure\nUsing the regulatory platform")
    set_font(r, 24)
    p = doc.add_paragraph()
    r = p.add_run("Draft version 1.0 | 20 October 2026\nPrepared by: Darren\nFor review and approval by the responsible offices")
    set_font(r, 14, True)
    heading(doc, "A practical guide for applicants and staff", 2)
    doc.add_paragraph("This procedure explains how to receive and check applications, confirm payments, record decisions, issue licences, protect records and support users. It uses plain language and keeps Nursing Council and Medical Board responsibilities separate.")
    doc.add_paragraph("Immediate Nursing Council priority: complete and test the first phase for online ATP renewals in March 2028.")
    doc.add_paragraph("Draft status: this document does not authorise public opening or replace the rules approved by either office.")
    for title, blocks in PAGES:
        doc.add_page_break()
        heading(doc, title, 1)
        step = 0
        for kind, content in blocks:
            if kind == "table":
                table(doc, content, [3.65, 3.32] if title.startswith("Appendix A") else None)
            elif kind == "h":
                heading(doc, content, 2)
            elif kind == "n":
                step += 1
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Inches(.19)
                p.paragraph_format.first_line_indent = Inches(-.19)
                p.add_run(f"{step}. ").bold = True
                p.add_run(content)
            else:
                doc.add_paragraph(content)
    section = doc.sections[0]
    hp = section.header.paragraphs[0]
    hp.clear()
    set_font(hp.add_run("NURSING COUNCIL & MEDICAL BOARD | PLATFORM PROCEDURES"), 9, color="4F81BD")
    fp = section.footer.paragraphs[0]
    fp.clear()
    set_font(fp.add_run("Draft v1.0 | For approval | 20 October 2026 | Page "), 9)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    fp._p.append(field)
    doc.core_properties.title = "Regulatory Platform Standard Operating Procedure"
    doc.core_properties.subject = "Plain-language platform procedures for Nursing Council and Medical Board"
    doc.core_properties.author = "Darren"
    doc.core_properties.comments = "Draft for office approval; using the design supplied in NC_Platform Progress Report.docx."
    path = OUT / f"{NAME}.docx"
    doc.save(path)
    print(path)


if __name__ == "__main__":
    build()
