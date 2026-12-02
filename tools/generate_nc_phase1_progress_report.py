"""Build the Registrar review pack from the 20 October 2026 repository review."""
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "phase1_atp_renewal"
STEM = "NC_Phase1_Progress_Report_2026-10-20"

PRIORITIES = [
    ["Registrar's priority", "Current position", "Next requirement"],
    ["Platform ready for March 2028", "Development foundation exists; public production readiness has not been established.", "Complete the renewal journey, Council UAT and operational release gates."],
    ["Applicant information and documents", "NC3 form, uploads and configured checklists exist. Form and approval field names are inconsistent.", "Approve a revised NC3 and one field/document specification; implement it consistently."],
    ["Eligibility and renewal procedures", "Some payment, declaration and employment checks exist. The approved 2028 rules are not established by this review.", "Registrar to confirm categories, eligibility, cycle dates, fees, exceptions and evidence."],
    ["Application, verification and approval", "Submission, checklist review, payment verification, approval, audit and PDF issuance components exist.", "Finish identity protection, correction handling, role separation and complete journey testing."],
]

PROGRESS = [
    ["Area", "Evidence found", "Readiness assessment"],
    ["Renewal entry", "NC3 renewal form and PNG_RENEWAL pathway are implemented.", "Needs revised Council form and applicant journey validation."],
    ["Supporting evidence", "Receipt, employment/workplace confirmation and ethics declaration are configured as required checklist items.", "Existing configuration is not evidence of approval for 2028; conditional requirements need review."],
    ["Payments", "Pending receipts and a payment verification function exist; approval checks for a completed receipt or waiver.", "Confirm fee schedule, reconciliation, waiver authority and receipt reuse controls for NC3."],
    ["Decisions and audit", "Registrar approval/rejection functions, review metadata, status history and audit events exist.", "Define approvers and return-for-correction stages; extend NC3 decision safeguards."],
    ["ATP documents", "Approved applications can produce an ATP PDF, with mailbox/email delivery status recorded.", "Approve layout, signatory, numbering and validity dates; test real delivery and recovery."],
    ["Accounts and staff access", "Account roles, office scope, MFA controls and an operational access request mechanism exist.", "Approve named staff permissions. Applicants must not need administrative access to renew."],
    ["Legacy records", "Import, review, reconciliation and collection-register tools exist.", "Validate the renewal population and identifiers. An imported row or collection entry is not proof of current ATP eligibility."],
    ["Hosting and operations", "Private/UAT hosting and production-control documentation exist.", "Approved public hosting, real email, off-host recovery and external assurance remain release gates."],
]

ACTIONS = [
    ["ID", "Priority / finding", "Required action and completion evidence", "Proposed owner", "Target", "Status"],
    ["A01", "P0: approved scope and rules outstanding", "Sign Phase 1 scope, eligibility, fee/waiver rules, validity dates, revised NC3 and document matrix. Record version and effective date.", "Registrar / NC focal officers", "20 Nov 2026", "Open - Council decision"],
    ["A02", "P0: register protection on submission", "Replace generic licence-number/email matching and direct master-record updates with verified account-to-practitioner linkage and staged changes. Prove another applicant cannot alter an existing record.", "Development lead / NC records lead", "18 Dec 2026", "Open - engineering"],
    ["A03", "P0: form-to-approval employment mismatch", "Align NC3 fields and stored payload. Approval expects facility_name, position_title and start_date, absent from the form. Map employer/workplace aliases and test employed/unemployed browser journeys.", "Development lead / NC forms focal officer", "18 Dec 2026", "Open - engineering"],
    ["A04", "P0: eligibility and protected status", "Implement approved prior-registration/category and restriction checks. Current NC3 validation lacks the explicit identity-assurance gate used for several other forms; approval lifecycle sets is_active=True. Prove deceased/restricted records cannot be renewed or reactivated improperly.", "Registrar / development lead", "29 Jan 2027", "Open - policy + engineering"],
    ["A05", "P0: renewal cycle and duplicate prevention", "Replace approval-year expiry assumption with approved cycle rules. Prevent duplicate person/cycle approvals and repeat-submit/approve races; make retries safe. Prove issue/effective/expiry dates and licence history remain correct.", "Development lead / Registrar", "29 Jan 2027", "Open - policy + engineering"],
    ["A06", "P1: office fields and payment authority", "Remove officer, stamp and allocated ATP/practitioner fields from applicant control. Keep receipt claims distinct from verified payments. Enforce approved finance/review/approval permissions and audited waivers server-side.", "Development lead / finance focal officer", "18 Dec 2026", "Open - engineering + roles"],
    ["A07", "P1: correction and exception workflow", "Add clear stages, queues, owners, reasons, applicant correction/resubmission and escalation. Current Application status choices are pending/approved/rejected; staff editing alone does not prove applicant correction handling.", "Development lead / NC operations", "26 Feb 2027", "Open - engineering"],
    ["A08", "P1: category and document consistency", "Confirm supported categories, including midwife/nurse aide/overseas cases if in scope. NC3 currently targets NursingProfessional. Resolve mandatory employer evidence for unemployed applicants and approve conditional alternatives.", "Registrar / NC records and forms leads", "20 Nov 2026 decisions; 26 Feb 2027 build", "Open - Council decision + build"],
    ["A09", "P1: issuance and delivery", "Approve ATP template, numbering, signatory and public verification scope. Test NC3 certificate verification separately: existing token/QR application views are restricted to NC2. Record delivery failures, retries and controlled replacements.", "Registrar / development lead / ICT", "26 Feb 2027 build; 31 May 2027 validation", "Open - engineering + approval"],
    ["A10", "P1: renewal record reconciliation", "Agree renewal cohort and reconcile registration/practitioner identifiers, restrictions, duplicates and current licences. Keep uncertain matches in a staffed exception queue with source provenance.", "NC records lead", "31 May 2027 baseline; refresh before launch", "Open - records review"],
    ["A11", "P0 release gate: UAT and hosting", "Secure approved HTTPS/domain/hosting and real email; validate staff MFA, private documents, capacity, security assessment and off-host recovery. Complete signed NC UAT with representative applicants.", "NDOH ICT / development lead / NC UAT lead", "30 Nov 2027 assurance; 31 Jan 2028 sign-off", "Open - organisational dependency"],
    ["A12", "P1: operating readiness", "Assign queue owners, support roster, escalation, training and outage procedures; agree performance/recovery thresholds, reporting and a controlled March launch plan. Rehearse failure and recovery.", "Registrar / NC operations / ICT", "31 Jan 2028 preparation; Feb 2028 rehearsal", "Open - operational planning"],
]

WORKFLOW = [
    ["Step / proposed stage", "Owner", "Required gate and action", "Recorded result"],
    ["1. Account and identity", "Applicant / identity reviewer", "Applicant registers/signs in and verifies contact. Link to one existing practitioner through a controlled match. Uncertain or conflicting identity goes to manual review; no renewal-created duplicate practitioner.", "Verified link, or identity-review case."],
    ["2. Renewal eligibility", "System / NC reviewer", "Check approved registration category, renewal cycle and restrictions. Do not infer eligibility from a spreadsheet row. Route expired, lapsed or exceptional cases under Council-approved rules.", "Eligible to apply, or reasoned hold/referral."],
    ["3. Draft NC3 application", "Applicant", "Prepopulate verified identity/registration. Capture approved contact, employment and conditional evidence fields. Keep identity corrections staged; office decision and allocation fields are staff-controlled.", "Saved draft with form/rule version and cycle."],
    ["4. Submission", "Applicant / system", "Validate required information, file types/limits and declarations. Freeze a submission snapshot, allocate a reference, acknowledge receipt and prevent repeat-submit duplicates.", "Submitted application and receipt of submission, not an ATP approval."],
    ["5. Completeness review", "NC intake officer", "Review legibility and required/conditional attachments. Return itemised deficiencies with a response route and Council-approved response period. Do not require a new application to correct the same case.", "Intake complete, or returned for correction."],
    ["6. Correction and resubmission", "Applicant / intake officer", "Applicant amends only permitted fields/documents. Retain earlier versions and reasons; recheck affected items. Escalate overdue responses under the approved procedure.", "Resubmitted version with full history."],
    ["7. Payment reconciliation", "Authorised finance verifier", "Reconcile receipt and approved amount, category and cycle; check reuse/mismatch. An uploaded receipt is a claim until verified. Only an authorised officer can approve a documented waiver.", "Payment verified/waived, or payment query."],
    ["8. Regulatory assessment", "NC reviewer", "Check identity, registration, status, evidence and practice/CPD requirements only where Council has approved them. Resolve exceptions; record an assessment and recommendation. Recheck any status changed since submission.", "Assessment complete and recommendation, or documented hold."],
    ["9. Registrar decision", "Registrar / formally delegated approver", "Require completed gates and an explicit authenticated decision with reasons. Approve, return or reject under approved procedure. Apply signed role separation; prohibit unauthorised self-approval.", "Audited decision and applicant notification."],
    ["10. Issue ATP", "System / authorised issuing officer", "Create one authorised ATP for the person/cycle using approved number, category, effective and expiry dates, signatory and template. Preserve prior history; protect against concurrent issue/retry duplicates.", "Issued document linked to decision; licence status follows approved dates."],
    ["11. Delivery and verification", "System / support officer", "Provide secure applicant access and approved notification. Track mailbox/email separately; queue failures for retry. Public verification shows only approved safe licence facts and reflects expiry/restrictions.", "Issued, delivery outcome and verification record tracked separately."],
    ["12. Monitoring and support", "NC operations / ICT", "Monitor queue age, returns, payment queries, approvals, unissued approvals and failed delivery. Run backups, incident and outage procedures; export only authorised operational reports.", "Daily operational dashboard, exception log and audit trail."],
]

REQUIREMENTS = [
    ["Requirement", "What needs approval", "Implementation / acceptance evidence"],
    ["Eligibility and population", "Categories eligible in Phase 1; existing-registration proof; treatment of lapsed, overseas, restricted and exceptional cases.", "One approved eligibility decision table; positive/negative tests for every branch."],
    ["Identity and identifiers", "Authoritative registration/practitioner identifier, identity evidence, account claim and name/identity correction process.", "Verified account link; no master-record change before approval; reviewer audit."],
    ["Renewal period", "Opening/closing dates, licence period and effective date, early/late applications and any grace or reinstatement process.", "Named cycle and date-bound rules; duplicate person/cycle and boundary-date tests."],
    ["Applicant fields", "Revised NC3 and required/optional/conditional identity, contact, address, province, category and employment fields.", "Signed field dictionary, matching form/payload/reviewer/PDF mapping and version control."],
    ["Supporting documents", "Which identity/current ATP/employment/practice documents and declarations are mandatory; alternatives for unemployed or other categories.", "Conditional checklist, approved upload standards and item-specific return/review reasons."],
    ["Practice / CPD", "Whether any practice or CPD evidence or threshold applies, applicable categories, period, exemptions and verification method.", "Implement only approved rules. No threshold is assumed in this report."],
    ["Payments and waivers", "Approved fee schedule, collection channel, reconciliation evidence, late fees/refunds if applicable and waiver authority.", "Verified amount/category/cycle; reused receipt and waiver tests; no applicant-set verification."],
    ["Review and decisions", "Intake, finance, assessment, approval and issuance responsibilities; delegation; corrections, response periods, escalation and reconsideration route if applicable.", "Signed role matrix and SOP; unauthorised access denied; all decisions/reasons logged."],
    ["ATP and public verification", "Approved template, signatory, identifiers, effective/expiry dates and limited facts permitted for public display.", "Registrar-approved samples and tests of issue, download, expiry, restriction and replacement."],
    ["Privacy and operations", "Retention/access rules, support ownership, service hours, expected volumes, turnaround goals and recovery tolerances.", "Approved operating plan and measured security, load, monitoring and recovery evidence."],
]

MILESTONES = [
    ["Proposed period", "Milestone / accountable roles", "Exit evidence"],
    ["20 Oct - 20 Nov 2026", "Registrar/NC focal officers: confirm scope, revised NC3, requirements, rules, roles and sign-off owners. Development: reproduce defects and prepare journey tests.", "Signed Phase 1 baseline and prioritised implementation backlog."],
    ["23 Nov - 18 Dec 2026", "Development/NC: correct form mapping, protect master records, separate office fields and demonstrate employed/unemployed renewal paths in UAT.", "Reviewed demonstration, negative tests and resolved A02/A03/A06 findings."],
    ["Jan - Feb 2027", "Development/NC: finish cycle, eligibility, corrections, approvals, issuance and notification workflow.", "Feature-complete Phase 1 candidate by 26 Feb 2027 against approved baseline."],
    ["Mar - May 2027", "Development/NC records/ICT: integrate the full journey, reconcile renewal records and test categories, exceptions, privacy and payment controls.", "End-to-end evidence and reviewable UAT candidate by 31 May 2027."],
    ["Jun - Aug 2027", "NC UAT lead: representative staff/applicants test a controlled pilot; development resolves findings and repeats affected tests.", "Written UAT results and resolved critical journey defects by 31 Aug 2027."],
    ["Sep - Nov 2027", "ICT/development/NC: production-like security, capacity, real email, monitoring and off-host recovery validation.", "Infrastructure and assurance evidence by 30 Nov 2027; pilot fixes retested."],
    ["Dec 2027 - Jan 2028", "Registrar/ICT/operations: final acceptance, approved production configuration, record refresh, staff training and support arrangements.", "Signed functional and operational readiness package by 31 Jan 2028."],
    ["February 2028", "NC/ICT: opening-day rehearsal, failure recovery, user communications and formal go/no-go review.", "Named owners sign the release decision before opening applications."],
    ["March 2028", "Open ATP renewal applications on the date authorised by the Registrar, with daily monitoring and support.", "Controlled launch; queue, payment, issuance and delivery monitoring active."],
]

ACCEPTANCE = [
    ["Gate", "Evidence required before opening applications"],
    ["Approved regulatory baseline", "Registrar-approved NC3, eligibility table, categories, document rules, fees/waivers, licence dates, role matrix and SOP are versioned and implemented."],
    ["Complete applicant journey", "All agreed critical scenarios pass from applicant account through decision, ATP issuance and delivery, including corrections, unemployment, late/exception cases and rejection. No unresolved critical or high-severity launch blockers."],
    ["Register integrity", "Verified account linkage; no unauthorised master-record updates, duplicate person/cycle ATPs or improper restricted/deceased-record reactivation. Concurrent submission/approval and recovery tests pass."],
    ["Payment and approval authority", "Correct fees and receipt reconciliation, receipt reuse detection, authorised waivers and enforced staff permissions. Audit evidence identifies actor, time, changes and reasons."],
    ["Documents and privacy", "Approved ATP samples; correct category/dates/numbering; secure upload/download; minimal public verification; access tested across applicants and both regulatory offices."],
    ["Production assurance", "Approved HTTPS/domain/hosting, real email delivery and staff MFA, agreed load thresholds, external security assessment and resolved findings, monitoring, scheduled off-host backups and demonstrated restore within agreed recovery targets."],
    ["Operational acceptance", "Written NC UAT and ICT sign-off, named support and queue owners, trained officers, incident/outage/recovery runbooks, approved applicant instructions and a formal go/no-go decision."],
]

EVIDENCE = [
    ["Evidence", "Review conclusion / limitation"],
    ["apps/workforce/forms.py: NC3RenewalLicenceForm; CouncilApplicationForm.save_professional", "Confirms current form fields, office-labelled editable fields, NursingProfessional target and generic record matching/updating on submission. Source review, not a live security exercise."],
    ["apps/workforce/services/nursing_council_workflows.py: DOCUMENT_REQUIREMENTS; NursingCouncilValidationService; approve_nursing_application; _calculated_expiry; _apply_licence_lifecycle", "Confirms checklist, payment/declaration checks, missing form-to-validator field alignment, NC3 identity gate gap, approval-year expiry and activation behaviour."],
    ["apps/workforce/models.py: Application; ApplicationStatusHistory; IssuedLicenceDocument", "Application status choices are pending/approved/rejected. Separate history and issued-document records exist; the proposed richer stages are not claimed as complete."],
    ["apps/workforce/views.py: PublicRegistrationView; application_verification; approval/payment/checklist views", "Confirms submission and staff review routes. The NC2 token/QR verification route is not evidence of equivalent NC3 support."],
    ["apps/workforce/services/licence_issuance.py; apps/dashboard/access.py; apps/accounts/urls.py", "Confirms approved-only document generation, delivery flags, role/office controls and an operational access request route; production effectiveness needs validation."],
    ["docs/PRODUCTION_READINESS.md; docs/UAT_DOCKER_HOSTING.md", "Historical local checks recorded 24 Sep 2026; public production approval outstanding. UAT email capture is not proof of real email delivery."],
    ["Targeted verification on 20 Oct 2026", "49 tests passed in isolated SQLite settings; Django system check reported no issues. Form introspection independently confirmed missing employment keys and visible office-labelled fields."],
]

PAGES = [
    ("Progress report: Phase 1 online ATP renewal", [
        ("p", "To: Romanah Kuaisombi, Registrar, Papua New Guinea Nursing Council\nPrepared by: Darren | Reporting date: 20 October 2026\nStatus: Draft for Registrar review | Target: first online ATP renewal applications in March 2028"),
        ("h", "Overall position"),
        ("p", "The platform has a working development foundation for online ATP renewal, but Phase 1 is not yet demonstrated as ready for public use. Renewal forms, document checklists, payment verification, Registrar decisions, audit records and ATP document generation are present. The immediate task is to complete and validate one consistent applicant-to-ATP workflow against requirements formally approved by the Council."),
        ("p", "This assessment is based on the current local source, release documentation and targeted automated checks. It is not a production certification or a percentage-complete estimate. No approved 2028 eligibility, fee or form baseline was established by this review."),
        ("table", PRIORITIES),
        ("h", "Scope and information-sharing direction"),
        ("p", "Prioritise Nursing Council ATP renewal implementation and testing. Defer education analytics, additional stakeholder data requests and other feature expansion. Keep Medical Board workflow refinement on its separate backlog, except shared controls essential to Phase 1 security and operation."),
        ("p", "Refer Council information requests formally through the Office of the Registrar. Do not release Council information without prior authorisation, and do not progress stakeholder data-sharing arrangements ahead of the appropriate MOUs, including with DHERST. Public verification fields also require explicit Council approval. This direction must be reflected in staff procedures and access/export controls; this report does not establish that every export route already enforces it."),
    ]),
    ("Current development progress and verification", [
        ("table", PROGRESS),
        ("h", "Verification completed for this report"),
        ("p", "On 20 October 2026, 49 selected automated tests passed, covering Nursing Council workflow configuration, NC2 forms, identity assurance, staff MFA and production controls. The Django system check reported no issues. The tests used an isolated SQLite test database, local-memory email and disabled external AI. They did not change operational records or send external messages."),
        ("p", "Passing these component tests does not establish completion of NC3 renewal. The renewal approval test constructs its employment payload directly, which can bypass the mismatch in the actual form. No current full-suite/PostgreSQL run, browser acceptance exercise, load test, external security assessment or real SMTP delivery was completed for this report. The September readiness results remain historical evidence."),
        ("h", "Training findings remain relevant"),
        ("p", "The previously identified need to review Nursing Council forms before incorporation remains an immediate Phase 1 dependency. The Medical Board's need for more precise workflow capture should continue separately and must not expand the Nursing Council renewal release scope."),
    ]),
    ("Immediate technical priorities and outstanding decisions", [
        ("p", "The following findings require closure before Phase 1 acceptance. P0 denotes critical work or a release gate; P1 denotes essential completion work. Dates and owners are proposed for agreement, not existing commitments. The accompanying workbook contains the full action register."),
        ("table", [["ID / priority", "Finding", "Required closure"]] + [[r[0] + " / " + r[1].split(":")[0], r[1].split(":", 1)[-1].strip(), r[2]] for r in ACTIONS[1:7]]),
        ("h", "Further essential work"),
        ("p", "A07: add explicit correction, resubmission, hold and exception handling. A08: confirm categories and conditional documents, particularly unemployed applicants and any midwife/nurse aide route. A09: finish approved ATP output, NC3 verification and delivery recovery. A10: reconcile the eligible renewal population. A11: complete UAT and production assurance. A12: establish support, queue ownership and opening-day procedures."),
        ("p", "No fee amount, CPD minimum, practice threshold, grace period or licence duration is treated as approved policy in this report. Current seed values and approval-year expiry behaviour must be checked against the Registrar's approved decisions."),
    ]),
    ("Refined workflow: applicant entry through payment", [
        ("p", "The workflow below is the proposed Phase 1 operating model. It combines existing components with required completion work; it must be reviewed and signed off by the Registrar before being treated as the Council's procedure."),
        ("table", WORKFLOW[:1] + WORKFLOW[1:8]),
        ("h", "Applicant access and records"),
        ("p", "A practitioner should reach a clear Renew ATP action after ordinary account verification and account-to-practitioner linking. Request access to admin operational tools is a separate staff process. It must require explicit authorisation and scoped permissions; it must not be a prerequisite for applicants to submit their own renewals."),
        ("p", "An identity or legacy-record problem should produce a trackable manual-review case, not an automatic new practitioner or a direct overwrite of the existing register. Retain the original source and every authorised correction."),
    ]),
    ("Refined workflow: assessment, decision and ATP", [
        ("table", WORKFLOW[:1] + WORKFLOW[8:]),
        ("h", "State and accountability model"),
        ("p", "Proposed application stages: draft; submitted; identity/intake review; returned for correction; resubmitted; payment query or verified; regulatory assessment; awaiting Registrar decision; approved, rejected or withdrawn. Holds and their reasons must be visible. These are proposed stages, not the current three Application status choices."),
        ("p", "Track licence issuance and delivery separately: approval is a regulatory decision; issuance creates the authorised document; delivery records notification/download availability; active or expired status follows the approved validity dates and restrictions. Failed email delivery must not silently reverse an approval or create a second ATP."),
        ("p", "The Registrar approves the responsibility matrix. Intake checks completeness, finance verifies payment, a reviewer assesses compliance, and an authorised Registrar/delegate decides. The system enforces the approved separation. Technical administrators maintain the service and receive no automatic regulatory decision authority solely from their maintenance role."),
    ]),
    ("Requirements requiring Council confirmation", [
        ("p", "Use this matrix to finalise the revised NC3, checklist, decision table and standard operating procedure together. Each item needs a named approver, approved version and effective date. Additional category-specific requirements should be conditional, not imposed on every applicant."),
        ("table", REQUIREMENTS),
        ("h", "Immediate next 30 days"),
        ("p", "By 20 November 2026, agree the Phase 1 baseline and revised form; nominate NC forms, records, finance and UAT focal officers; approve the role matrix; and confirm ICT ownership of hosting, email, security and recovery. In parallel, reproduce and prepare fixes for the confirmed field mapping and register-protection issues. Demonstrate progress against the action register weekly."),
    ]),
    ("Proposed delivery timeline and challenges", [
        ("p", "March 2028 is the Registrar's target month for first online renewal applications. The dates below are a proposed planning baseline, subject to Council decisions, staffing and ICT availability. They deliberately place functional completion and testing ahead of the opening month; March is not the intended month to begin acceptance testing."),
        ("table", MILESTONES),
        ("h", "Challenges and management response"),
        ("p", "Unapproved forms/rules can cause rework: resolve A01 first and control later changes. Identity and legacy-data ambiguity can cause incorrect matches: protect the master register and staff the exception queue. Limited reviewer/finance/ICT availability can delay acceptance: nominate owners and book testing windows now. Public hosting, email, security and recovery depend on organisational decisions: secure sponsorship early and require evidence before release."),
        ("p", "Applicant connectivity and digital confidence also need validation through representative UAT, clear instructions and an assisted submission process with the same verification controls. An outage process must preserve applications and payment evidence without unapproved offline licensing or automatic approval."),
    ]),
    ("Acceptance, governance and reporting", [
        ("table", ACCEPTANCE),
        ("h", "Progress reporting and escalation"),
        ("p", "Maintain a weekly delivery register during scope confirmation and active build: action ID, owner, due date, status, evidence and blocker. Provide the Registrar a monthly summary of completed work, outstanding decisions, critical defects, testing results and forecast changes. Escalate any threatened milestone promptly with its impact and a recovery proposal."),
        ("p", "Once piloting begins, report application counts by stage, queue age, return reasons, payment exceptions, pending Registrar decisions, approved-but-unissued cases, failed delivery, support issues and incidents. Keep reports within approved internal access. Do not treat dashboards, imported totals or a green test result alone as regulatory or launch approval."),
        ("h", "Decisions requested from the Registrar"),
        ("p", "Confirm the Phase 1 scope and categories; authorise the revised form/rules review; nominate accountable focal officers and approvers; agree the proposed timeline and UAT participation; and support the required ICT decisions. Confirm the exact March 2028 opening date during release planning. External information requests remain subject to the Registrar's separate authorisation and MOU direction."),
    ]),
    ("Technical evidence and review boundaries", [
        ("table", EVIDENCE),
        ("h", "Reproducible targeted test command"),
        ("p", "From PNG_NC_MB, use .venv/Scripts/python.exe manage.py test with these labels: apps.workforce.tests.NursingCouncilWorkflowConfigurationTests; apps.workforce.tests.NursingCouncilNC2FormTests; apps.workforce.tests.NursingIdentityAssuranceTests; apps.accounts.tests.StaffMFATests; apps.common.test_production_controls. Options: --settings=NDOH_regulatory_bodies.test_settings --noinput. Result on 20 October 2026: 49 tests passed."),
        ("h", "Limits of this assessment"),
        ("p", "This is a review of the local working tree, not a certification of a deployed release or the completeness of imported practitioner records. It does not independently verify approved regulatory requirements, signed MOUs, the live public environment or external stakeholder arrangements. No operational data, policy settings or deployed code were changed to prepare the report; no information was sent externally."),
        ("p", "The companion workbook provides editable Actions, Workflow, Requirements, Milestones and Acceptance sheets. Open actions represent required follow-up, not completed remediation. All suggested owners, dates and operating stages remain subject to Registrar agreement."),
    ]),
]


def render_docx():
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.27), Inches(11.69)
    section.top_margin = section.bottom_margin = Inches(.65)
    section.left_margin = section.right_margin = Inches(.65)
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Calibri", Pt(10)
    style.paragraph_format.space_after = Pt(6)
    for name in ("Title", "Heading 1", "Heading 2"):
        doc.styles[name].font.color.rgb = RGBColor.from_string("12384C")
    header = section.header.paragraphs[0]
    header.text = "PAPUA NEW GUINEA NURSING COUNCIL | PHASE 1 ATP RENEWAL"
    header.style = doc.styles["Caption"]
    footer = section.footer.paragraphs[0]
    footer.text = "Draft for Registrar review | 20 October 2026 | Page "
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    for index, (title, blocks) in enumerate(PAGES):
        if index:
            doc.add_page_break()
        doc.add_heading(title, 0 if index == 0 else 1)
        for kind, value in blocks:
            if kind == "h":
                doc.add_heading(value, 2)
            elif kind == "p":
                doc.add_paragraph(value)
            else:
                table = doc.add_table(rows=0, cols=len(value[0]))
                table.style = "Light Shading Accent 1"
                for row_index, row in enumerate(value):
                    cells = table.add_row().cells
                    for cell, content in zip(cells, row):
                        cell.text = content
                        for p in cell.paragraphs:
                            p.paragraph_format.space_after = Pt(4)
                            for r in p.runs:
                                r.font.size = Pt(9)
                                r.bold = row_index == 0
                    props = table.rows[-1]._tr.get_or_add_trPr()
                    props.append(OxmlElement("w:cantSplit"))
                    if row_index == 0:
                        props.append(OxmlElement("w:tblHeader"))
                doc.add_paragraph().paragraph_format.space_after = Pt(0)
    doc.core_properties.title = "Nursing Council Phase 1 ATP Renewal: Progress Report"
    doc.core_properties.subject = "Registrar review of development progress, workflow and March 2028 readiness"
    doc.core_properties.author = "Darren"
    doc.save(OUT / f"{STEM}.docx")


def render_pdf():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportBody", fontName="Helvetica", fontSize=9.2, leading=12.1, spaceAfter=7))
    styles.add(ParagraphStyle(name="ReportCell", fontName="Helvetica", fontSize=8.1, leading=10.2))
    styles.add(ParagraphStyle(name="ReportHeader", fontName="Helvetica-Bold", fontSize=8.1, leading=10.2, textColor=colors.white))
    styles["Heading1"].fontSize, styles["Heading1"].leading = 17, 20
    styles["Heading1"].textColor = colors.HexColor("#12384C")
    styles["Heading2"].fontSize, styles["Heading2"].leading = 11, 14
    styles["Heading2"].textColor = colors.HexColor("#12384C")
    def para(text, style="ReportBody"):
        return Paragraph(escape(text).replace("\n", "<br/>"), styles[style])
    story = []
    width = A4[0] - 76
    for index, (title, blocks) in enumerate(PAGES):
        if index:
            story.append(PageBreak())
        story.append(para(title, "Heading1"))
        for kind, value in blocks:
            if kind == "h":
                story.append(para(value, "Heading2"))
            elif kind == "p":
                story.append(para(value))
            else:
                cols = len(value[0])
                proportions = {2: [.30, .70], 3: [.23, .36, .41], 4: [.19, .16, .45, .20]}[cols]
                rows = [[para(c, "ReportHeader" if i == 0 else "ReportCell") for c in row] for i, row in enumerate(value)]
                table = Table(rows, colWidths=[width * p for p in proportions], repeatRows=1, hAlign="LEFT")
                table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#12384C")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F0F4F7")]),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LINEBELOW", (0, 0), (-1, 0), .5, colors.HexColor("#12384C")),
                    ("LINEBELOW", (0, 1), (-1, -1), .25, colors.HexColor("#D9E1E8")),
                ]))
                story.extend([table, Spacer(1, 9)])
    def page(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#52636F"))
        canvas.drawString(38, A4[1] - 27, "PNG NURSING COUNCIL | PHASE 1 ATP RENEWAL")
        canvas.drawString(38, 25, "Draft for Registrar review | 20 October 2026")
        canvas.drawRightString(A4[0] - 38, 25, f"Page {document.page}")
        canvas.restoreState()
    SimpleDocTemplate(str(OUT / f"{STEM}.pdf"), pagesize=A4, leftMargin=38, rightMargin=38,
                      topMargin=44, bottomMargin=42, title="Nursing Council Phase 1 ATP Renewal: Progress Report",
                      author="Darren").build(story, onFirstPage=page, onLaterPages=page)


def render_workbook():
    wb = Workbook()
    ws = wb.active
    ws.title = "Read me"
    for row in [
        ["Nursing Council Phase 1 ATP renewal", "Working register - 20 October 2026"],
        ["Purpose", "Track the proposed workflow and work required before opening online ATP renewal applications in March 2028."],
        ["Approval status", "Draft for Registrar review. Owners, dates, policy choices and stages are proposed; no rule/fee/launch approval is implied."],
        ["Verification", "49 selected automated tests passed on 20 October 2026 in isolated SQLite settings. This does not certify the full renewal journey or public deployment."],
        ["Scope", "Prioritise NC ATP Phase 1. Defer education analytics, additional stakeholder data requests and separate MB expansion."],
        ["Information sharing", "Refer requests through the Registrar. No Council information release without prior authorisation; await appropriate stakeholder MOUs, including DHERST."],
        ["Priorities", "P0: critical work or release gate. P1: essential completion work. All actions are open pending recorded completion evidence."],
        ["Update practice", "Add actual assigned owner, agreed due date, status, evidence location and blocker to the Actions sheet; review weekly and report monthly to the Registrar."],
    ]:
        ws.append(row)
    for title, rows in [("Actions", ACTIONS), ("Workflow", WORKFLOW), ("Requirements", REQUIREMENTS), ("Milestones", MILESTONES), ("Acceptance", ACCEPTANCE), ("Evidence", EVIDENCE)]:
        sheet = wb.create_sheet(title)
        for row in rows:
            sheet.append(row)
        if title == "Actions":
            for column, header in enumerate(["Assigned person", "Agreed due date", "Completion evidence", "Blocker / latest update"], start=7):
                sheet.cell(1, column, header)
    for sheet in wb:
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
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.font = Font(name="Calibri", size=11)
                if cell.row == 1:
                    cell.fill = PatternFill("solid", fgColor="12384C")
                    cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
                elif cell.row % 2:
                    cell.fill = PatternFill("solid", fgColor="F0F4F7")
            sheet.row_dimensions[row[0].row].height = 32 if row[0].row == 1 else (110 if sheet.title == "Actions" else 90)
        for column in range(1, sheet.max_column + 1):
            width = 38 if column == 1 else 65
            if sheet.title == "Actions":
                width = [9, 40, 95, 38, 39, 32, 28, 24, 48, 48][column - 1]
            elif sheet.title == "Workflow":
                width = [32, 28, 100, 48][column - 1]
            sheet.column_dimensions[get_column_letter(column)].width = width
    wb.save(OUT / "NC_Phase1_Workflow_and_Action_Register_2026-10-20.xlsx")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    render_docx()
    render_pdf()
    render_workbook()
    for path in sorted(OUT.iterdir()):
        if path.suffix in {".docx", ".pdf", ".xlsx"}:
            print(f"{path.name}: {path.stat().st_size:,} bytes")
