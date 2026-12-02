from .access import (
    can_manage_regulatory_operations,
    can_access_nursing_board_portal,
    is_system_admin,
    is_data_quality_reviewer,
    is_finance_reviewer,
    is_medical_board_staff,
    is_medical_board_user,
    is_nursing_council_board_member,
    is_nursing_council_staff,
    is_nursing_council_user,
    is_staff_dashboard_user,
)
from apps.documents.access import can_access_document_repository
from apps.accounts.profile_completion import build_profile_completion
from apps.accounts.operational_access import data_entry_access_context
from .platform_standards import PLATFORM_STANDARD_BADGES, PLATFORM_STANDARDS_SUMMARY
from .platform_resilience import current_platform_status


OFFICIAL_NDOH_CONTACT = {
    'office_name': 'Ministry of Health / National Department of Health',
    'address_line_1': 'AOPI Building Centre, Waigani Drive',
    'address_line_2': 'Tower One',
    'postal_address': 'P.O. Box 807, Waigani 121',
    'city': 'Port Moresby',
    'province': 'National Capital District',
    'phone': '(+675) 301 3634',
    'phone_uri': '+6753013634',
    'email': 'health_ministry@health.gov.pg',
    'website': 'https://www.health.gov.pg/index.html',
    'nursing_council_url': 'https://www.health.gov.pg/subindex.php?health_ministry=7',
}

OFFICIAL_NURSING_COUNCIL_REFERENCES = [
    'Registration forms and approved fee references',
    'Graduate nurse and midwifery pathway checklists',
    'Overseas, temporary, and provisional-to-full registration guidance',
    'Code of Ethics and Code of Professional Conduct',
    'Employer responsibility and workforce-planning policy',
    'Education standards, competencies, accreditation, and public register references',
]


def _staff_welcome_name(user, account_name):
    """A job title is presentation; an access role must never imply a job title."""
    if getattr(user, 'role', '') not in {'admin', 'registrar', 'reviewer', 'board_member', 'mobile_collector'}:
        return account_name
    job_title = ' '.join(str(getattr(user, 'job_title', '') or '').split())
    if not job_title:
        return account_name
    if job_title.casefold() in {'registrar', 'nursing council registrar', 'medical board registrar'}:
        job_title = 'Registrar'
    if account_name.casefold().startswith(job_title.casefold() + ' '):
        return account_name
    # The office has explicitly confirmed Ms Romanah's formal form of address.
    # This display-only rule never participates in permissions or office scope.
    honorific = ''
    if (job_title == 'Registrar'
            and str(getattr(user, 'first_name', '')).strip().casefold() == 'romanah'
            and str(getattr(user, 'last_name', '')).strip().casefold() == 'kuaisombi'):
        honorific = 'Ms. '
    return f'{job_title} {honorific}{account_name}'


def _dashboard_platform_title(request, user):
    path = getattr(request, 'path', '') or ''
    role = getattr(user, 'role', '')
    account_name = getattr(user, 'account_display_name', '') or getattr(user, 'username', '') or 'User'
    account_name = _staff_welcome_name(user, account_name)

    if role in {'doctor', 'chw'} or '/medical-board/' in path:
        return f'Welcome, {account_name} To Your Medical Board Online Platform Dashboard'
    if role == 'board_member' or '/board/nursing/' in path or '/nursing-council/board/' in path:
        return f'Welcome, {account_name} To Your PNG Nursing Council Board Portal'
    if role in {'nurse', 'nurse_aide', 'graduand', 'student'} or '/nursing-council/' in path:
        return f'Welcome, {account_name} To Your PNG Nursing Council Online Platform Dashboard'
    if is_medical_board_user(user) and not is_nursing_council_user(user):
        return f'Welcome, {account_name} To Your Medical Board Online Platform Dashboard'
    if is_nursing_council_user(user) and not is_medical_board_user(user):
        return f'Welcome, {account_name} to your PNG Nursing Council Platform dashboard'
    return f'Welcome, {account_name} To Your PNG Regulatory Bodies Online Platform Dashboard'


def _dashboard_platform_header_variant(title):
    if 'PNG Nursing Council Platform dashboard' in title:
        return 'nursing'
    if 'PNG Nursing Council Online Platform Dashboard' in title:
        return 'nursing'
    if 'PNG Nursing Council Board Portal' in title:
        return 'nursing'
    if 'Medical Board Online Platform Dashboard' in title:
        return 'medical'
    return 'regulatory'


def _staff_page_guide(request, user):
    """Explain each staff page the first time it is opened in a browser.

    The guide is intentionally instructional rather than a permission grant:
    staff still see only data and actions available to their approved scope.
    A generic guide covers every remaining staff page, while common workflows
    receive focused explanations for their terms and safety boundaries.
    """
    if not is_staff_dashboard_user(user):
        return None

    resolver_match = getattr(request, 'resolver_match', None)
    url_name = getattr(resolver_match, 'url_name', '') or 'staff-page'
    path = getattr(request, 'path', '') or ''
    scope_label = (
        'Medical Board'
        if is_medical_board_staff(user) and not is_nursing_council_staff(user)
        else ('Nursing Council' if is_nursing_council_staff(user) and not is_medical_board_staff(user) else 'your approved regulatory office')
    )
    guide = {
        # Increment this when guide content changes so staff receive the new
        # explanation once, even if they dismissed an earlier generic guide.
        'key': f'v2-{url_name}',
        'title': 'Page guide',
        'purpose': f'This page is available within {scope_label}. Read the information first, then use only the official action that matches your role.',
        'steps': [
            'Confirm that the records and office scope shown on the page are the ones you intend to work with.',
            'Use the page actions to open the established workflow; do not treat summaries or AI guidance as an approval decision.',
            'Check the audit trail, status, supporting evidence, and required permissions before making a material change.',
        ],
        'terms': [
            {
                'label': 'Scope',
                'description': 'The office boundary for this account. You can view and act only on information your approved role permits.',
            },
        ],
    }

    if url_name.startswith('nursing_screening_'):
        guide.update({
            'key': 'v1-nursing-full-licence-screening',
            'title': 'Full Licence Screening guide',
            'purpose': 'Use this Nursing Council register to review screening applications, source committee lists and receipt evidence before linking the application workflow.',
            'steps': [
                'Import a workbook or add a screening application. Use batch and status filters to find the records you are reviewing.',
                'Open an applicant, correct missing details, attach evidence and record review notes. Mark ready, then confirm the existing applicant match or create a pending application.',
                'Reconcile repeated receipt references and enter each actual amount. Verify only with receipt evidence. Continue approval, issuance and collection through the existing application workflow.',
            ],
            'terms': [
                {'label': 'Source approved list', 'description': 'Membership in the supplied committee worksheet. It does not automatically approve an application or issue a licence.'},
                {'label': 'Recorded payment', 'description': 'The combined source amount. Individual receipt amounts and verified collections are reported separately.'},
            ],
        })
    elif url_name == 'scope_workspace':
        guide.update({
            'title': 'My Workspace guide',
            'purpose': 'This is your personal starting point. It shows the tools, work queues, and reports that are available to your approved role and office.',
            'steps': [
                'Start with the numbered onboarding steps and open the first task that is marked as available to you.',
                'Use the linked workspace cards to enter records, reviews, reports, or support work; unavailable tools are outside your current role.',
                'Return here to see your next action and any new guided work after you complete a task.',
            ],
            'terms': [{
                'label': 'Approved scope',
                'description': 'The combination of your role and regulatory office. It determines the data, workflows, and reports you may use.',
            }],
        })
    elif url_name in {'nursing_regulatory_alignment'}:
        guide.update({
            'title': 'Nursing Council Regulatory Intelligence guide',
            'purpose': 'Use this page to compare cleaned Nursing Council analytics with source reports and identify where figures need review.',
            'steps': [
                'Check the active source file and the date the statistics were generated.',
                'Compare the report total with the cleaned live total and investigate any variance before publishing or relying on it.',
                'Open the relevant authorised workflow when a variance indicates missing, duplicate, or incorrectly classified data.',
            ],
            'terms': [
                {
                    'label': 'Cleaned Lifecycle Total',
                    'description': 'The validated total of Nursing Council lifecycle records in the active snapshot: provisional, full-licence, and ATP records. It counts lifecycle records, not necessarily unique people, because one practitioner may have more than one stage in their history.',
                },
                {
                    'label': 'Variance',
                    'description': 'The difference between a source-report figure and the active cleaned platform figure. A variance is a review signal, not proof that either source is wrong.',
                },
            ],
        })
    elif url_name in {'atp_collection_register', 'atp_collection_register_edit'}:
        guide.update({
            'title': 'ATP collection register guide',
            'purpose': 'Use this digital register book to record collection of an issued Authority to Practice. It mirrors the Nursing Council paper register and does not approve or alter a licence.',
            'steps': [
                'Select the existing Nursing Council ATP record, then confirm the applicant name and hospital, clinic, or institution.',
                'Record who collected the ATP, their contact details, the collection date, and both signature references.',
                'Attach a signed register scan when available and check the entry before saving; each saved line is audited.',
            ],
            'terms': [
                {
                    'label': 'Collection entry',
                    'description': 'Proof that an already-issued ATP was handed over or collected. It is not a licence approval, payment approval, or renewal decision.',
                },
                {
                    'label': 'Register number',
                    'description': 'The sequential number assigned to the entry for its collection year, matching the paper register-book numbering concept.',
                },
            ],
        })
    elif url_name in {'generated_report_list', 'generated_report_detail'}:
        guide.update({
            'title': 'Saved reports guide',
            'purpose': 'This area holds reports generated in your authorised office scope. Reports are retained for viewing or download instead of disappearing after one browser download.',
            'steps': [
                'Confirm the report title, scope, generation date, and author before using it.',
                'Open a PDF for in-platform viewing or download the approved file type when needed.',
                'Generate a replacement report after material data changes; do not use an old report as evidence of the current register state.',
            ],
            'terms': [
                {
                    'label': 'Report scope',
                    'description': 'The regulatory office whose data was used for the report. A Nursing Council report and Medical Board report must not be treated as interchangeable.',
                },
            ],
        })
    elif url_name in {'staff_ai_assistant', 'staff_ai_action_request_queue'}:
        guide.update({
            'title': 'Staff AI guide',
            'purpose': 'Staff AI provides scoped decision support and report preparation. It never changes a licence, record, payment, notification, or regulatory decision by itself.',
            'steps': [
                'Ask a focused question and verify the cited platform information before acting.',
                'A Registrar may generate a read-only scoped report directly and find it in My Reports.',
                'Send licence, record, payment, notification, and task proposals through the official review or record workflow; review and audit rules still apply.',
            ],
            'terms': [
                {
                    'label': 'Decision support',
                    'description': 'Guidance to help a staff member find and assess information. It is not an approval, instruction to alter a record, or substitute for professional judgement.',
                },
            ],
        })
    elif url_name in {'dashboard_search'}:
        guide.update({
            'title': 'Registry Search guide',
            'purpose': 'Use this search to find the correct practitioner, application, facility, or document before opening its approved workflow.',
            'steps': [
                'Search by a reliable identifier first, such as registration number, practitioner number, or a full name.',
                'Compare names, office scope, lifecycle stage, and source details before selecting a result.',
                'Open the result only when it matches the intended person or entity; use its official page for any change.',
            ],
            'terms': [{
                'label': 'Search result',
                'description': 'A possible match, not an identity decision. Similar names or registration numbers must be checked against the record details.',
            }],
        })
    elif url_name in {'records_home', 'record_list', 'record_detail', 'record_update', 'record_create', 'registry_archive', 'population_guide', 'registrar_individual_records', 'dashboard_license_record_table'}:
        guide.update({
            'title': 'Records Hub guide',
            'purpose': 'Use the Records Hub to view, create, update, or archive registry records through the authorised lifecycle process for your office.',
            'steps': [
                'Choose the correct record type, then identify the person using reliable registration details and supporting evidence.',
                'Read the history, current status, source information, and linked lifecycle records before editing or promoting a stage.',
                'Save only evidence-supported changes through the authorised workflow; each material edit is scope-limited and audited.',
            ],
            'terms': [
                {
                    'label': 'Lifecycle stage',
                    'description': 'The practitioner’s regulatory stage, such as provisional licence, full licence, or Authority to Practice. A change of stage must follow the official evidence and approval workflow.',
                },
            ],
        })
    elif url_name in {'review_centre', 'duplicate_review_workflow', 'data_quality_reviews_table'}:
        guide.update({
            'title': 'Data-quality review guide',
            'purpose': 'This page identifies incomplete, inconsistent, or potentially duplicate records that require governed review.',
            'steps': [
                'Read the reason, source, and severity for each review item.',
                'Verify the original record and evidence before correcting data or deciding that two records refer to the same person.',
                'Resolve only the issue supported by evidence and leave the audit trail intact.',
            ],
            'terms': [
                {
                    'label': 'Duplicate candidate',
                    'description': 'A possible match identified by the system. It is not proof that records may be merged or deleted without a human evidence review.',
                },
            ],
        })
    elif url_name in {'facilities_directory', 'facility_worker_detail', 'imported_facility_worker_detail', 'institution_graduand_detail'}:
        guide.update({
            'title': 'Facilities and institutions guide',
            'purpose': 'This section connects facilities, recognised institutions, workers, and graduands to the approved records in your office scope.',
            'steps': [
                'Use the scope filter to confirm whether you are reviewing Nursing Council, Medical Board, or shared reference information.',
                'Open the facility or institution detail and check the source, location, and linked people before relying on a count.',
                'Correct spelling, duplicates, or linkage issues only through the authorised entity or data-quality workflow.',
            ],
            'terms': [{
                'label': 'Linked workforce record',
                'description': 'A person record associated with a facility or institution. The link shows context and does not by itself confirm current employment or registration.',
            }],
        })
    elif url_name in {'nursing_council_analytics_summary', 'nursing_council_analytics_drilldown', 'nursing_cadre_detail', 'nursing_analytics_fact_detail', 'nursing_analytics_pathway_detail', 'nursing_analytics_operational_record', 'nursing_frequent_records'}:
        guide.update({
            'title': 'Nursing workforce statistics guide',
            'purpose': 'Use this section to understand Nursing Council workforce figures, cadre breakdowns, lifecycle pathways, and the source rows behind the measures.',
            'steps': [
                'Read the selected period, filters, and data source before comparing a figure with another report.',
                'Open the drill-down or pathway only to investigate the supporting records; aggregate statistics are not approval decisions.',
                'Route spelling, classification, duplicate, or missing-data concerns to Data Quality before publishing a corrected figure.',
            ],
            'terms': [{
                'label': 'Cadre breakdown',
                'description': 'A grouped count by professional category. Similar spellings are standardised to one approved cadre name so the same category is not split across totals.',
            }],
        })
    elif url_name in {'import_data', 'upload_atp_workbook_import', 'upload_full_licence_workbook_import', 'upload_provisional_workbook_import'} or '/import/' in path:
        guide.update({
            'title': 'Workbook import guide',
            'purpose': 'Use imports to stage and validate approved source workbooks. An import does not bypass data-quality, permission, or audit controls.',
            'steps': [
                'Choose the workbook and office scope that match the data you are importing.',
                'Review validation warnings, duplicate signals, and row totals before treating imported data as operationally ready.',
                'Use the authorised follow-up workflow to correct data issues and regenerate reports after approved changes.',
            ],
            'terms': [
                {
                    'label': 'Staged import',
                    'description': 'Imported workbook data held for validation and controlled processing. It is not automatically an approved public-register record.',
                },
            ],
        })
    elif url_name in {'financial_forecast_dashboard', 'export_financial_forecast_excel', 'export_financial_forecast_pdf', 'export_financial_forecast_docx'}:
        guide.update({
            'title': 'Financial forecast guide',
            'purpose': 'Use this page to view the selected office’s fee, receipt, and forecast information. It supports planning and does not authorise payment changes.',
            'steps': [
                'Confirm the office filter before reading figures or producing an export.',
                'Check the reporting period and source notes before using totals for management decisions.',
                'Use the official payment and receipt workflow for any payment correction or verification.',
            ],
            'terms': [
                {
                    'label': 'Forecast',
                    'description': 'A planning estimate derived from recorded information. It is not a payment receipt, invoice, or final financial decision.',
                },
            ],
        })
    elif url_name in {'fee_structure', 'submit_receipt', 'medical_atp_receipt_create', 'application_verify_payment'}:
        guide.update({
            'title': 'Fees and receipts guide',
            'purpose': 'Use this section to check the applicable fee and record or verify payment evidence within the official payment workflow.',
            'steps': [
                'Confirm the form, service, office scope, and current fee before requesting or recording a payment.',
                'Attach or inspect the receipt evidence and match its reference, amount, and payer to the correct application or record.',
                'Use the authorised verification action for discrepancies; never alter a payment status from a dashboard total alone.',
            ],
            'terms': [{
                'label': 'Receipt verification',
                'description': 'A staff review that checks payment evidence against the required fee. It is separate from a licence or registration approval.',
            }],
        })
    elif url_name in {'application_detail', 'application_update', 'application_submission_update', 'application_generate_checklist', 'application_review_checklist_item', 'application_supervisor_assign', 'supervisor_assignment_complete', 'application_issue_document', 'approve_application', 'reject_application'}:
        guide.update({
            'title': 'Application workflow guide',
            'purpose': 'This section manages an application from evidence review through the appropriate assigned, verification, and decision steps.',
            'steps': [
                'Confirm the applicant, form type, office scope, and submitted evidence before starting a checklist or assessment.',
                'Complete only the workflow task assigned to your role, recording evidence and reasons for any outcome.',
                'Use an approval, rejection, payment verification, or document issue action only when every required review is complete.',
            ],
            'terms': [{
                'label': 'Checklist item',
                'description': 'One required review point for an application. A completed item records a staff check; it does not replace the final authorised decision.',
            }],
        })
    elif url_name in {'staff_communications', 'notification_history', 'enquiry_inbox', 'enquiry_thread', 'enquiry_create', 'enquiry_mailbox_action', 'helpdesk'}:
        guide.update({
            'title': 'Staff inbox and communications guide',
            'purpose': 'Use this section to receive, respond to, and track service enquiries and authorised communications for your office.',
            'steps': [
                'Open the relevant enquiry and verify the sender, subject, record reference, and office scope before replying.',
                'Keep replies factual and use the related official workflow for any record, payment, or licensing action.',
                'Review communication history to avoid duplicate or conflicting messages and preserve the audit trail.',
            ],
            'terms': [{
                'label': 'Communication history',
                'description': 'The recorded sequence of messages and notifications. It provides context but does not change the linked record or application.',
            }],
        })
    elif url_name in {'complaint_case_list', 'complaint_case_create', 'complaint_case_detail', 'complaint_case_acknowledge'}:
        guide.update({
            'title': 'Complaints and ICMS guide',
            'purpose': 'Use this section to register, acknowledge, investigate, and track complaints within the incident and complaints management process.',
            'steps': [
                'Check the complainant details, subject, office scope, and any urgent risk information before creating or acknowledging a case.',
                'Record facts, evidence, and actions in the case file; keep regulatory decisions in their formal decision workflow.',
                'Use case status to track progress and protect confidential information throughout the review.',
            ],
            'terms': [{
                'label': 'Complaint case',
                'description': 'A managed record of a concern or allegation. Opening or acknowledging a case is not a finding against a practitioner.',
            }],
        })
    elif url_name in {'disciplinary_case_list', 'disciplinary_case_create', 'disciplinary_case_detail'}:
        guide.update({
            'title': 'Discipline cases guide',
            'purpose': 'Use this section to manage formal disciplinary matters after the required complaint or regulatory process has identified a case for action.',
            'steps': [
                'Review the case basis, jurisdiction, evidence, and current procedural stage before taking any action.',
                'Record notices, responses, hearings, and supporting documents in the formal case timeline.',
                'Do not record a sanction or outcome until it is authorised through the relevant formal decision process.',
            ],
            'terms': [{
                'label': 'Procedural stage',
                'description': 'The current formal step in a discipline matter. It tells staff what action may be due next; it is not an outcome by itself.',
            }],
        })
    elif url_name in {'regulatory_decision_list', 'regulatory_decision_detail'}:
        guide.update({
            'title': 'Decision register guide',
            'purpose': 'This is the formal register for authorised regulatory decisions and the evidence, conditions, and dates that support them.',
            'steps': [
                'Search for the relevant formal matter and verify the decision maker, date, scope, and supporting material.',
                'Review the published conditions and status before communicating or actioning a decision.',
                'Create or amend decisions only through the authorised decision workflow and retain the complete audit record.',
            ],
            'terms': [{
                'label': 'Formal decision',
                'description': 'An authorised regulatory outcome. A dashboard indicator, AI suggestion, complaint, or draft is not a formal decision.',
            }],
        })
    elif url_name in {'repository_home', 'repository_search', 'repository_upload', 'repository_detail', 'repository_update_metadata', 'repository_approval_action', 'repository_add_version'}:
        guide.update({
            'title': 'Document repository guide',
            'purpose': 'Use the repository to find, upload, version, and approve controlled documents for the correct office and purpose.',
            'steps': [
                'Search for an existing controlled document before uploading a replacement or new version.',
                'Check ownership, classification, version, approval state, and office scope before relying on its content.',
                'Use the document approval workflow for official publication; uploading a file alone does not approve it.',
            ],
            'terms': [{
                'label': 'Controlled version',
                'description': 'The tracked edition of a document. It lets staff distinguish an approved current document from a draft or superseded copy.',
            }],
        })
    elif url_name in {'platform_standards_alignment', 'nhwa_toolkit', 'nhwa_alignment_centre', 'nhwa_workbook_index', 'nhwa_workbook_detail'}:
        guide.update({
            'title': 'Standards and compliance guide',
            'purpose': 'Use this section to assess how platform data and workflows align with national workforce, interoperability, and regulatory standards.',
            'steps': [
                'Read the cited standard, requirement, or workbook section before interpreting the alignment signal.',
                'Compare the stated requirement with the governed source and record the evidence for any gap.',
                'Route remediation through the relevant operational owner; an alignment review does not itself change live registry data.',
            ],
            'terms': [{
                'label': 'Alignment signal',
                'description': 'An indication of how a data set or process relates to a standard. It identifies an area for review, not automatic compliance approval.',
            }],
        })
    elif url_name in {'production_readiness_dashboard', 'production_readiness_missing_review_update', 'mobile_production_readiness', 'mobile_intake_queue', 'mobile_intake_detail'}:
        guide.update({
            'title': 'Readiness and mobile intake guide',
            'purpose': 'Use this section to review whether incoming mobile or operational data is complete, safe to process, and ready for the next controlled workflow.',
            'steps': [
                'Review readiness status, missing fields, attachments, and duplicate signals before accepting a submission for follow-up.',
                'Open the source submission or review item and confirm the evidence rather than relying on the summary status alone.',
                'Resolve issues through the assigned workflow and keep the source submission linked to its audit record.',
            ],
            'terms': [{
                'label': 'Readiness status',
                'description': 'A processing signal that shows whether required checks are complete. It does not grant registration, licensing, or payment approval.',
            }],
        })
    elif url_name.startswith('board_nursing_') or url_name == 'nursing_council_board_portal':
        guide.update({
            'title': 'Nursing Council Board governance guide',
            'purpose': 'Use this governance section to prepare, review, and record board matters such as meetings, papers, decisions, committees, risks, and actions.',
            'steps': [
                'Open the specific governance item and check its meeting, committee, owner, due date, and source documents.',
                'Treat board papers and draft actions as preparation material until the authorised governance process records a decision.',
                'Use the appropriate board workflow to record outcomes, assign actions, and preserve the governance audit trail.',
            ],
            'terms': [{
                'label': 'Board paper',
                'description': 'A document prepared for governance consideration. It is not a formal decision until the relevant board process records an authorised outcome.',
            }],
        })
    elif url_name in {'medical_board_portal', 'medical_staff_portal'}:
        guide.update({
            'title': 'Medical Board dashboard guide',
            'purpose': 'This dashboard gives the Medical Board a scoped overview of medical registrations, applications, workload, and data-quality signals.',
            'steps': [
                'Read the cards as Medical Board operational signals and open the linked workflow for the underlying records.',
                'Confirm the displayed time period and office scope before comparing totals or preparing a report.',
                'Verify individual evidence and permissions before taking a record, licence, payment, or communication action.',
            ],
            'terms': [{
                'label': 'Medical Board total',
                'description': 'An aggregate count for the displayed Medical Board source and period. It must be checked in the relevant workflow before an individual decision is made.',
            }],
        })
    elif url_name in {'nursing_council_portal'}:
        guide.update({
            'title': 'Nursing Council dashboard guide',
            'purpose': 'This dashboard gives the Nursing Council a scoped overview of the nursing register, lifecycle pathways, applications, and data-quality signals.',
            'steps': [
                'Read each card as a Nursing Council operational signal, then use its linked section to see the supporting data.',
                'Confirm the source period and selected scope before comparing totals or preparing a report.',
                'Verify individual records and evidence before taking any official lifecycle or regulatory action.',
            ],
            'terms': [{
                'label': 'Lifecycle pathway',
                'description': 'The progression between provisional licence, full licence, and Authority to Practice. Each stage is governed by its own evidence and approval rules.',
            }],
        })
    elif url_name in {'advanced_dashboard', 'admin_dashboard', 'registrar_dashboard', 'professional_dashboard', 'doctor_dashboard', 'nurse_dashboard', 'nurse_aide_dashboard', 'chw_dashboard', 'student_dashboard', 'graduand_dashboard', 'viewer_dashboard', 'main_dashboard'}:
        guide.update({
            'title': 'Operational dashboard guide',
            'purpose': 'This dashboard provides a high-level view of the work, records, applications, and quality signals available in your approved office scope.',
            'steps': [
                'Read the dashboard cards as operational signals and open the linked workflow for detail.',
                'Use filters and scopes carefully; a metric is only meaningful for the office and time period shown.',
                'Verify records and evidence before taking an official action from a dashboard indicator.',
            ],
            'terms': [
                {
                    'label': 'Dashboard total',
                    'description': 'An aggregate count for the displayed scope and source period. It should be verified in the linked workflow before an individual decision is made.',
                },
            ],
        })
    elif url_name in {'workforce_flow', 'nursing_workflow_tools'}:
        guide.update({
            'title': 'Workflow and tasks guide',
            'purpose': 'Use this page to see the controlled sequence of review, assignment, evidence, and decision tasks for regulatory work.',
            'steps': [
                'Open the task that matches your assigned role and confirm the related record or application.',
                'Complete the required checks in sequence and record evidence or a reason whenever the workflow asks for it.',
                'Escalate or route a task when it requires another role; do not bypass a required step.',
            ],
            'terms': [{
                'label': 'Workflow task',
                'description': 'A defined action assigned to a role in a regulated process. Completing a task does not exceed your role or replace a final approval.',
            }],
        })
    return guide


def portal_access(request):
    user = getattr(request, 'user', None)
    path = getattr(request, 'path', '') or ''
    is_board_portal_context = path.startswith('/board/nursing/') or path.startswith('/dashboard/nursing-council/board/')
    is_board_member = is_nursing_council_board_member(user)
    has_board_access = can_access_nursing_board_portal(user)
    dashboard_platform_title = _dashboard_platform_title(request, user)
    platform_resilience_status = current_platform_status()
    profile_completion_warning = None
    if getattr(user, 'is_authenticated', False):
        completion = build_profile_completion(user)
        if not completion['is_complete']:
            profile_completion_warning = completion
    can_access_nursing_regulatory_alignment = (
        is_system_admin(user)
        or (getattr(user, 'role', '') == 'registrar' and is_nursing_council_staff(user))
    )
    return {
        'can_access_medical_board': is_medical_board_user(user),
        'can_access_nursing_council': is_nursing_council_user(user),
        'can_access_medical_board_portal': is_medical_board_staff(user),
        'can_access_nursing_council_portal': is_nursing_council_staff(user),
        'can_access_nursing_board_portal': has_board_access,
        'can_access_staff_dashboards': is_staff_dashboard_user(user),
        'is_board_portal_context': is_board_portal_context,
        'show_board_ai_assistant': has_board_access and (is_board_portal_context or is_board_member),
        'show_staff_ai_assistant': is_staff_dashboard_user(user) and not is_board_portal_context,
        'can_manage_regulatory_operations': can_manage_regulatory_operations(user),
        'data_entry_access': data_entry_access_context(user),
        'is_system_admin': is_system_admin(user),
        'is_nursing_board_member': is_board_member,
        'can_access_nursing_regulatory_alignment': can_access_nursing_regulatory_alignment,
        'is_finance_reviewer': is_finance_reviewer(user),
        'is_data_quality_reviewer': is_data_quality_reviewer(user),
        'can_access_document_repository': can_access_document_repository(user),
        'official_ndoh_contact': OFFICIAL_NDOH_CONTACT,
        'official_nursing_council_references': OFFICIAL_NURSING_COUNCIL_REFERENCES,
        'platform_standard_badges': PLATFORM_STANDARD_BADGES,
        'platform_standards_summary': PLATFORM_STANDARDS_SUMMARY,
        'dashboard_platform_title': dashboard_platform_title,
        'dashboard_platform_header_variant': _dashboard_platform_header_variant(dashboard_platform_title),
        'dashboard_account_display_name': getattr(user, 'account_display_name', '') or getattr(user, 'username', '') or 'User',
        'platform_resilience_status': platform_resilience_status,
        'profile_completion_warning': profile_completion_warning,
        'staff_page_guide': _staff_page_guide(request, user),
    }
