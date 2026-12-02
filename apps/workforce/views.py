from datetime import date, timedelta
from io import BytesIO
from tempfile import NamedTemporaryFile
import pandas as pd
import qrcode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import Http404, HttpResponse, JsonResponse
from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse, reverse_lazy
from django.views.generic import View, DetailView, UpdateView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.views.decorators.http import require_POST

from .forms import (
    ApplicationForm,
    CouncilApplicationForm,
    GraduateMidwifeBatchListForm,
    GraduateMidwivesChecklistForm,
    GraduateNurseBatchListForm,
    GraduateNursesChecklistForm,
    GraduateVitaeForm,
    ImportForm,
    MidwifeCompetencyStatementForm,
    NC10ChildNursingCompetencyForm,
    NC11DoubleMajorChecklistForm,
    NC1ProvisionalLicenceForm,
    NC2FullLicenceForm,
    NC2FullRegistrationChecklistForm,
    NC3RenewalLicenceForm,
    NC4ProvisionalChecklistForm,
    NC5OverseasFullRegistrationForm,
    NC6NursingCompetencyForm,
    NC7MidwiferyCompetencyForm,
    NC8TemporaryLicenceForm,
    NC9TemporaryChecklistForm,
    NurseCompetencyStatementForm,
    NursingPublicRegistrationForm,
    NursingFullLicenseForm,
    NursingRenewalForm,
    ChwPublicRegistrationForm,
    MedicalDoctorPublicRegistrationForm,
    MedicalBoardAccreditationChecklistForm,
    MedicalBoardChwRegistrationForm,
    HealthExtensionOfficerRegistrationForm,
    MedicalBoardPrivateHealthFacilityChecklistForm,
    MedicalBoardRenewalRegistrationForm,
    MedicalBoardSpecialistApplicationForm,
    MedicalBoardTrainingCollegeFacilityForm,
    HealthStudentPublicRegistrationForm,
    NurseAidePublicRegistrationForm,
    ProfessionalPhotoForm,
    ProfessionalDocumentForm,
    _payload_value,
)
from .models import (
    NursingProfessional, MedicalDoctor, Midwife, CommunityHealthWorker, NurseAide,
    HealthStudent, Application, ApplicationFormResponse, DataImportBatch, ProfessionalDocument, ProfessionalPhoto, PostingHistory, CPDRecord,
    Qualification, ApplicationChecklistItem, DeceasedNotification, EmployerVerificationRequest, SupervisorAssignment,
    PracticingLicenseRecord,
)
from ..complaints.models import RegulatoryDecisionRecord
from ..accounts.models import User
from ..accounts.professional_linking import (
    get_next_url_name_for_role,
    link_authenticated_user_to_submission,
    mark_users_linked_for_professional,
)
from ..dashboard.models import Receipt
from ..dashboard.access import (
    can_manage_regulatory_operations,
    can_access_application_record,
    can_access_professional_record,
    is_data_quality_reviewer,
    is_medical_board_user,
    is_nursing_council_user,
    is_staff_dashboard_user,
)
from ..documents.access import can_view_document
from ..documents.models import Document
from ..notifications.views import send_application_status_email
from .services.ndata_workbook_import import DEFAULT_WORKBOOK, NDataWorkbookImporter
from .services.medical_board_workbook_import import (
    DEFAULT_MEDICAL_BOARD_WORKBOOK,
    MedicalBoardWorkbookImporter,
    is_medical_board_chw_workbook,
)
from .services.medical_board_legacy_import import MedicalBoardLegacyWorkbookImporter
from .services.nursing_council_workflows import (
    approve_deceased_notification,
    approve_nursing_application,
    audit_action,
    build_public_form_guide,
    complete_supervisor_competency,
    create_deceased_notification,
    create_employer_verification_request,
    create_supervisor_assignment,
    generate_application_checklist,
    is_nursing_council_application,
    prepare_nursing_application_submission,
    reject_nursing_application,
    review_checklist_item,
    search_public_nursing_register,
    verify_application_payment,
)
from .services.licence_issuance import issue_application_licence_document
from .services.data_quality import quality_approved_import_records
from .profile_updates import build_professional_identity_context


IMPORT_CONFIRMATION_VALUES = {"1", "true", "yes", "on", "confirmed"}
IMPORT_CONFIRMATION_FIELD_NAMES = {"confirmed", "import_confirmed", "confirmation"}


def _has_import_confirmation(request):
    return any(
        str(request.POST.get(name, "")).strip().lower() in IMPORT_CONFIRMATION_VALUES
        for name in IMPORT_CONFIRMATION_FIELD_NAMES
    )


def _professional_queryset(model, user):
    if getattr(user, "professional_record_status", "") != "linked":
        return model.objects.none()

    linked_professional = getattr(user, "professional_record", None)
    if linked_professional and isinstance(linked_professional, model):
        return model.objects.filter(pk=linked_professional.pk)

    identifiers = [
        value for value in [
            getattr(user, "registration_number", None),
            getattr(user, "license_number", None),
            user.username,
        ]
        if value
    ]
    email = str(getattr(user, "email", "") or "").strip()
    if not identifiers and not email:
        return model.objects.none()

    query = Q()
    if identifiers:
        query |= Q(registration_no__in=identifiers)
    if email:
        query |= Q(email__iexact=email)
    if not query:
        return model.objects.none()
    return model.objects.filter(query)


def _application_queryset_for(obj):
    if not obj:
        return Application.objects.none()
    ct = ContentType.objects.get_for_model(obj)
    return Application.objects.filter(content_type=ct, object_id=obj.id)


def _get_professional_by_pk(pk):
    for model in [NursingProfessional, MedicalDoctor, Midwife, CommunityHealthWorker, NurseAide, HealthStudent]:
        obj = model.objects.filter(pk=pk).first()
        if obj:
            return obj
    return None


def _model_form_instance_for_user(user, form_class):
    model = getattr(getattr(form_class, "Meta", None), "model", None)
    professional = getattr(user, "professional_record", None)
    if model and professional and isinstance(professional, model):
        return professional
    return None


def _can_access_professional_detail(user, professional):
    if can_access_professional_record(user, professional):
        return True
    if not getattr(user, "is_authenticated", False):
        return False
    return is_data_quality_reviewer(user)


# ====================== IMPORT VIEW ======================

class ImportDataView(LoginRequiredMixin, View):
    template_name = "workforce/import.html"

    def dispatch(self, request, *args, **kwargs):
        if not is_staff_dashboard_user(request.user):
            return redirect("main_dashboard")
        return super().dispatch(request, *args, **kwargs)

    def _import_scope(self, user):
        if is_medical_board_user(user) and not is_nursing_council_user(user):
            return "medical"
        return "nursing"

    def _recent_batches(self, user):
        source_kinds = ["medical_board_workbook"] if self._import_scope(user) == "medical" else ["ndata_workbook", "nursing_license_workbook"]
        batches = DataImportBatch.objects.filter(source_kind__in=source_kinds).order_by('-started_at')[:8]
        batch_rows = []
        for batch in batches:
            total_steps = batch.total_rows or batch.total_sheets or 0
            completed_steps = batch.processed_rows or batch.processed_sheets or 0
            progress = 100 if batch.status == 'completed' else int((completed_steps / total_steps) * 100) if total_steps else 0
            batch_rows.append({
                'batch': batch,
                'progress': max(0, min(progress, 100)),
            })
        return batch_rows

    def _render(self, request, form):
        import_scope = self._import_scope(request.user)
        default_workbook = DEFAULT_MEDICAL_BOARD_WORKBOOK if import_scope == "medical" else DEFAULT_WORKBOOK
        return render(request, self.template_name, {
            "form": form,
            "recent_batches": self._recent_batches(request.user),
            "default_workbook": str(default_workbook),
            "default_workbook_exists": default_workbook.exists(),
            "import_scope": import_scope,
        })

    def get(self, request):
        return self._render(request, ImportForm())

    def post(self, request):
        import_mode = request.POST.get("import_mode", "generic")
        import_scope = self._import_scope(request.user)
        if not _has_import_confirmation(request):
            messages.error(request, "Confirm the import before it starts.")
            return self._render(request, ImportForm())
        if import_mode in {"default_workbook", "ndata_default"}:
            try:
                if import_scope == "medical":
                    batch = MedicalBoardWorkbookImporter(
                        workbook_path=DEFAULT_MEDICAL_BOARD_WORKBOOK,
                        initiated_by=request.user,
                    ).import_workbook()
                    messages.success(request, f'Medical Board CHW workbook imported successfully in batch #{batch.id}.')
                else:
                    batch = NDataWorkbookImporter(
                        workbook_path=DEFAULT_WORKBOOK,
                        initiated_by=request.user,
                    ).import_workbook()
                    messages.success(request, f'N-DATA workbook imported successfully in batch #{batch.id}.')
            except Exception as exc:
                messages.error(request, f'Workbook import failed: {exc}')
            return redirect("main_dashboard")

        form = ImportForm(request.POST, request.FILES)
        if not form.is_valid():
            return self._render(request, form)

        file = request.FILES["file"]

        try:
            if file.name.lower().endswith((".xlsx", ".xlsm", ".xls")):
                with NamedTemporaryFile(delete=False, suffix=file.name[file.name.rfind("."):]) as temp_file:
                    for chunk in file.chunks():
                        temp_file.write(chunk)
                    temp_path = temp_file.name

                try:
                    is_medical_workbook = is_medical_board_chw_workbook(temp_path)
                    if import_scope == "medical":
                        if is_medical_workbook:
                            batch = MedicalBoardWorkbookImporter(
                                workbook_path=temp_path,
                                initiated_by=request.user,
                            ).import_workbook()
                            messages.success(request, f'Medical Board CHW workbook imported successfully in batch #{batch.id}.')
                        else:
                            batch = MedicalBoardLegacyWorkbookImporter(
                                workbook_paths=[temp_path],
                                initiated_by=request.user,
                            ).import_workbooks()
                            messages.success(request, f'Medical Board legacy workbook imported successfully in batch #{batch.id}.')
                    elif is_medical_workbook:
                        batch = MedicalBoardWorkbookImporter(
                            workbook_path=temp_path,
                            initiated_by=request.user,
                        ).import_workbook()
                        messages.success(request, f'Medical Board CHW workbook imported successfully in batch #{batch.id}.')
                    else:
                        batch = NDataWorkbookImporter(
                            workbook_path=temp_path,
                            initiated_by=request.user,
                            source_file_name=file.name,
                        ).import_workbook()
                        if batch.processed_rows:
                            messages.success(request, f'Imported {batch.processed_rows} rows from {file.name} in batch #{batch.id}.')
                        else:
                            messages.warning(request, f'No rows imported from {file.name} in batch #{batch.id}. Check the worksheet format and skipped sheets.')
                    if batch.source_file_name != file.name:
                        batch.source_file_name = file.name
                        batch.save(update_fields=["source_file_name"])
                    return redirect("main_dashboard")
                finally:
                    try:
                        import os
                        os.unlink(temp_path)
                    except OSError:
                        pass

            if file.name.endswith(".csv"):
                df = pd.read_csv(file)
            else:
                messages.error(request, "Unsupported file format.")
                return redirect("import_data")

            REQUIRED_COLUMNS = ["first_name", "last_name"]

            for col in REQUIRED_COLUMNS:
                if col not in df.columns:
                    messages.error(request, f"Missing required column: {col}")
                    return redirect("import_data")

            imported_count = 0

            with transaction.atomic():
                for _, row in df.iterrows():
                    registration_no = row.get("registration_no") or row.get("national_id")
                    if not registration_no:
                        continue

                    NursingProfessional.objects.update_or_create(
                        registration_no=registration_no,
                        defaults={
                            "first_name": row.get("first_name", ""),
                            "last_name": row.get("last_name", ""),
                            "email": row.get("email", ""),
                            "primary_phone": row.get("primary_phone", ""),
                        }
                    )
                    imported_count += 1

            messages.success(request, f"Imported {imported_count} records.")
            return redirect("main_dashboard")

        except Exception as exc:
            messages.error(request, f"Import failed: {exc}")
            return self._render(request, form)


# ====================== PUBLIC REGISTRATION ======================

class PublicRegistrationView(View):
    template_name = "workforce/public_register.html"
    medical_template_name = "workforce/medical_board_register.html"

    FORM_MAP = {
        "G1": GraduateNursesChecklistForm,
        "G2": GraduateNurseBatchListForm,
        "G3": GraduateVitaeForm,
        "G4": NurseCompetencyStatementForm,
        "G5": MidwifeCompetencyStatementForm,
        "G6": GraduateMidwivesChecklistForm,
        "G7": GraduateMidwifeBatchListForm,
        "NC1": NC1ProvisionalLicenceForm,
        "NC2": NC2FullLicenceForm,
        "NC2C": NC2FullRegistrationChecklistForm,
        "NC3": NC3RenewalLicenceForm,
        "NC4": NC4ProvisionalChecklistForm,
        "NC5": NC5OverseasFullRegistrationForm,
        "NC6": NC6NursingCompetencyForm,
        "NC7": NC7MidwiferyCompetencyForm,
        "NC8": NC8TemporaryLicenceForm,
        "NC9": NC9TemporaryChecklistForm,
        "NC10": NC10ChildNursingCompetencyForm,
        "NC11": NC11DoubleMajorChecklistForm,
        "MD1": MedicalDoctorPublicRegistrationForm,
        "MD2": MedicalBoardRenewalRegistrationForm,
        "HEO1": HealthExtensionOfficerRegistrationForm,
        "MBSP": MedicalBoardSpecialistApplicationForm,
        "MBRN": MedicalBoardRenewalRegistrationForm,
        "MBAC": MedicalBoardAccreditationChecklistForm,
        "MBPF": MedicalBoardPrivateHealthFacilityChecklistForm,
        "MBTC": MedicalBoardTrainingCollegeFacilityForm,
        "CHW1": MedicalBoardChwRegistrationForm,
    }
    LEGACY_FORM_MAP = {
        "public_nurse_provisional_register": "NC1",
        "public_nurse_register": "NC1",
        "public_nurse_full_license": "NC2",
        "public_nurse_renewal": "NC3",
        "public_graduand_register": "G3",
        "public_chw_register": ChwPublicRegistrationForm,
        "public_doctor_register": MedicalDoctorPublicRegistrationForm,
        "public_nurse_aide_register": NurseAidePublicRegistrationForm,
    }
    LEGACY_APPLICATION_CODES = {
        "public_chw_register": "CHW1",
        "public_doctor_register": "MD1",
        "public_nurse_aide_register": "NC2",
    }
    MEDICAL_BOARD_CODES = {"MD1", "MD2", "HEO1", "CHW1", "MBSP", "MBRN", "MBAC", "MBPF", "MBTC"}
    FORM_GUIDE = {
        "local_nursing_graduate": [
            ("G1", "Graduate Nurses Checklist"),
            ("G2", "List of New Graduate Nurses for Provisional Licence"),
            ("G3", "Graduate Vitae"),
            ("G4", "Statement of Competency (Nurses)"),
            ("NC1", "Application for Provisional Licence"),
            ("NC6", "Competency for Full Licence Nursing"),
            ("NC2", "NC2b (2026) - Application for Full Licence"),
            ("NC2C", "Full Nursing Registration Checklist (Revised 2026)"),
            ("NC3", "NC3 (2026) - Renewal of Licence"),
        ],
        "local_midwifery_graduate": [
            ("G6", "Graduate Midwives Checklist"),
            ("G7", "List of Graduate Midwives for Licence to Practise"),
            ("G3", "Graduate Vitae"),
            ("G5", "Statement of Competency (Midwives)"),
            ("NC1", "Application for Provisional Licence"),
            ("NC7", "Competency for Full Licence Midwifery"),
            ("NC2", "NC2b (2026) - Application for Full Licence"),
            ("NC2C", "Full Nursing Registration Checklist (Revised 2026)"),
            ("NC3", "NC3 (2026) - Renewal of Licence"),
        ],
        "overseas_nurse": [
            ("NC1", "Application for Provisional Licence"),
            ("NC4", "Checklist for Provisional Licence"),
            ("NC6", "Competency for Full Licence Nursing"),
            ("NC5", "Application for Full Registration & Licence"),
            ("NC2C", "Full Nursing Registration Checklist (Revised 2026)"),
            ("NC10", "Competency for Full Licence Child Nursing"),
            ("NC8", "Application for Temporary Licence"),
            ("NC9", "Temporary Licence to Practise Criteria for Overseas Nurses Checklist (Revised 2023)"),
        ],
        "overseas_midwife": [
            ("NC1", "Application for Provisional Licence"),
            ("NC4", "Checklist for Provisional Licence"),
            ("NC7", "Competency for Full Licence Midwifery"),
            ("NC5", "Application for Full Registration & Licence"),
            ("NC8", "Application for Temporary Licence"),
            ("NC9", "Temporary Licence to Practise Criteria for Overseas Nurses Checklist (Revised 2023)"),
        ],
        "special_case": [
            ("NC11", "Double Major Full Registration Checklist"),
        ],
        "Special application forms": [
            ("NC9", "Temporary Licence to Practise Criteria for Overseas Nurses Checklist (Revised 2023)"),
        ],
    }
    MEDICAL_BOARD_FORM_GUIDE = {
        "Initial registration": [
            ("MD1", "Initial Medical Practitioner Registration"),
            ("HEO1", "Health Extension Officer Registration"),
            ("CHW1", "Community Health Worker Registration"),
        ],
        "Renewal and practising certificate": [
            ("MBRN", "Renewal Registration for Doctors, Specialists, and CHWs"),
            ("MD2", "Medical Practitioner Renewal"),
        ],
        "Specialist registration": [
            ("MBSP", "Application for Specialist Registration"),
        ],
        "Facility accreditation": [
            ("MBAC", "Accreditation Checklist for Facilities"),
            ("MBPF", "Private Health Facilities Checklist"),
        ],
        "Training facility": [
            ("MBTC", "Training Colleges Facilities Form"),
        ],
    }
    FORM_USAGE_GUIDANCE = {
        "NC1": {
            "purpose": "Use NC1 to apply for a provisional Nursing Council licence. It is normally used before a nurse, midwife, or approved graduate moves to full licence review.",
            "prepare": [
                "Your legal name and contact details.",
                "Training institution and qualification details.",
                "Identity evidence and any required signed source application.",
                "Supporting graduate, competency, or institution evidence where requested.",
            ],
            "steps": [
                "Complete each section using the same legal name shown on your identity and training documents.",
                "Upload the signed paper application or supporting evidence where the form asks for it.",
                "Submit only when required fields are complete; the Council will review documents before any licence is issued.",
            ],
        },
        "NC2": {
            "purpose": "Use NC2 to apply for full Nursing Council registration using NC2b (Revised 2026), only for undergraduates of General Nursing programmes in PNG.",
            "prepare": [
                "Your provisional licence or old registration number, if already issued.",
                "Competency statement, qualification certificate, transcript, and identity document.",
                "Receipt details and signed paper application evidence.",
                "Current contact, institution, facility, cadre, and graduation information.",
            ],
            "steps": [
                "Link the application back to the provisional record wherever possible.",
                "Check names, dates, registration numbers, practitioner numbers, and uploaded documents before submitting.",
                "After submission, staff verify identity, receipt ownership, duplicate warnings, documents, and registrar approval before numbers are issued.",
            ],
        },
        "NC3": {
            "purpose": "Use NC3 (Revised 2026) to renew an existing Nursing Council licence or Authority to Practise. Prepare primary nursing qualifications, registration category, specialties, additional qualifications, employment details and applicant signature.",
            "prepare": [
                "Current registration or practitioner number.",
                "Latest practice, employment, CPD, receipt, and contact details.",
                "Any required evidence for the renewal period.",
            ],
            "steps": [
                "Enter the existing registration details exactly as held by the Council.",
                "Confirm the renewal period, payment evidence, and supporting documents.",
                "Submit for staff review; renewal is only valid after official approval and issuing workflow completion.",
            ],
        },
        "NC5": {
            "purpose": "Use NC5 for overseas full registration and licence pathways where Nursing Council review of qualification, identity, and competency evidence is required.",
            "prepare": [
                "Passport or national identity evidence.",
                "Overseas registration, qualification, transcript, and verification documents.",
                "Competency and receipt evidence requested by the Council.",
            ],
            "steps": [
                "Enter overseas training and registration details clearly.",
                "Upload all supporting evidence so staff can verify authenticity and equivalence.",
                "Expect manual review before any full registration or licence decision is made.",
            ],
        },
        "NC8": {
            "purpose": "Use NC8 for temporary Nursing Council licence applications where temporary practice approval is being requested.",
            "prepare": [
                "Identity evidence, qualification evidence, and reason for temporary practice.",
                "Employer or placement details, dates, and supporting documents.",
                "Receipt or fee evidence if required.",
            ],
            "steps": [
                "State the temporary practice reason and dates accurately.",
                "Attach documents that prove qualification, identity, and placement.",
                "Submit for Council review; temporary authority is not active until approved and issued.",
            ],
        },
        "MD1": {
            "purpose": "Use MD1 for initial Medical Board practitioner registration.",
            "prepare": [
                "Identity evidence, qualification and transcript documents.",
                "Internship, supervision, registration, or employment details where applicable.",
                "Receipt and supporting Medical Board documents.",
            ],
            "steps": [
                "Complete practitioner identity, training, registration, and contact sections.",
                "Upload supporting documents for staff verification.",
                "Submit to the Medical Board review workflow; chat guidance cannot approve registration.",
            ],
        },
        "HEO1": {
            "purpose": "Use HEO1 for Health Extension Officer registration through the Medical Board workflow.",
            "prepare": [
                "Identity evidence and current contact details.",
                "Health Extension Officer qualification, transcript, certificate, and training institution details.",
                "Existing Medical Board registration or practitioner number, if already issued.",
                "Receipt and supporting Medical Board documents where required.",
            ],
            "steps": [
                "Enter the applicant's legal name, HEO qualification, contact details, and any existing registration number exactly as shown on source documents.",
                "Upload identity, qualification, transcript/certificate, and supporting evidence for staff verification.",
                "Submit to the Medical Board review workflow; HEO registration is only official after authorised staff and registrar approval.",
            ],
        },
        "CHW1": {
            "purpose": "Use CHW1 for Community Health Worker registration through the Medical Board workflow.",
            "prepare": [
                "Identity evidence and CHW training information.",
                "Institution, facility, province, receipt, and supporting documents.",
            ],
            "steps": [
                "Enter training and practice details as shown on official documents.",
                "Attach required evidence and check names and numbers before submitting.",
                "Medical Board staff review the application before any registration outcome.",
            ],
        },
        "MBRN": {
            "purpose": "Use MBRN for Medical Board renewal registration for doctors, specialists, and CHWs.",
            "prepare": [
                "Existing registration or practitioner number.",
                "Current practice, facility, receipt, and renewal evidence.",
            ],
            "steps": [
                "Use the exact existing identifier so the renewal can link to the correct record.",
                "Confirm payment and practice information.",
                "Submit for Medical Board review and approval.",
            ],
        },
        "MD2": {
            "purpose": "Use MD2 for Medical Board practising certificate or renewal workflows.",
            "prepare": [
                "Current practitioner number and registration details.",
                "Practice location, receipt, and renewal period evidence.",
            ],
            "steps": [
                "Enter the existing practitioner record details exactly.",
                "Attach required payment and practice documents.",
                "Wait for Medical Board verification before relying on the renewed certificate.",
            ],
        },
        "MBSP": {
            "purpose": "Use MBSP to apply for specialist registration through the Medical Board.",
            "prepare": [
                "Primary medical registration details.",
                "Specialist qualification, college/fellowship, credential, and supporting evidence.",
                "Receipt and practice details.",
            ],
            "steps": [
                "Enter the existing practitioner details and requested specialty.",
                "Upload specialist evidence for credential verification.",
                "The Medical Board must review and approve specialist recognition before it becomes official.",
            ],
        },
        "MBAC": {
            "purpose": "Use MBAC for Medical Board facility accreditation checklist review.",
            "prepare": [
                "Facility name, ownership, location, service, staffing, and safety evidence.",
                "Inspection, compliance, and supporting documents where available.",
            ],
            "steps": [
                "Complete facility sections accurately and attach evidence.",
                "Check that facility name and address match official records.",
                "Submit for Medical Board accreditation review; the form does not grant accreditation automatically.",
            ],
        },
        "MBPF": {
            "purpose": "Use MBPF for private health facility checklist review.",
            "prepare": [
                "Facility identity, owner/operator details, services, staffing, and compliance evidence.",
                "Supporting documents for inspection and approval.",
            ],
            "steps": [
                "Enter facility and operator details clearly.",
                "Upload required checklist documents.",
                "Submit for Medical Board review before any facility decision is recorded.",
            ],
        },
        "MBTC": {
            "purpose": "Use MBTC for training college facility assessment by the Medical Board.",
            "prepare": [
                "Training institution details, programme information, staff, facility, and evidence documents.",
                "Inspection or accreditation information where available.",
            ],
            "steps": [
                "Complete institution and programme sections.",
                "Attach evidence for facility and training capacity review.",
                "Submit for Medical Board assessment; approval remains a staff and Board workflow decision.",
            ],
        },
    }

    def get_form_usage_guidance(self, form_code, is_medical_board=False):
        code = (form_code or "").upper()
        fallback = {
            "purpose": (
                "Use this form to submit information for official review by the Medical Board."
                if is_medical_board
                else "Use this form to submit information for official review by the Nursing Council."
            ),
            "prepare": [
                "Your legal name and current contact details.",
                "Any existing registration, practitioner, or application number.",
                "Identity, qualification, receipt, and supporting documents requested by the form.",
            ],
            "steps": [
                "Complete required fields marked with an asterisk.",
                "Use the same name and numbers shown on your official documents.",
                "Submit for staff review; the form itself does not approve, issue, renew, or change a licence.",
            ],
        }
        guidance = self.FORM_USAGE_GUIDANCE.get(code, fallback)
        return {
            **guidance,
            "code": code or ("Medical Board" if is_medical_board else "Nursing Council"),
            "read_aloud_text": " ".join([
                guidance["purpose"],
                "Before you start, prepare " + "; ".join(guidance["prepare"]) + ".",
                "How to use the form: " + "; ".join(guidance["steps"]) + ".",
            ]),
        }

    def dispatch(self, request, *args, **kwargs):
        form_code = kwargs.get("form_code")
        url_name = request.resolver_match.url_name
        is_medical_board = self.is_medical_board_request(form_code, url_name)
        if request.user.is_authenticated:
            role = getattr(request.user, "role", "")
            if role == 'graduand':
                form_class = self.get_form_class(form_code, url_name)
                selected_code = getattr(form_class, 'form_code', '')
                if selected_code not in {'NC1', 'NC2'}:
                    if request.method in {'GET', 'HEAD'} and not form_class and not form_code:
                        return redirect('graduand_licensing_portal')
                    from django.http import HttpResponseForbidden
                    return HttpResponseForbidden('Graduands may submit only NC1 provisional and NC2 full licence applications.')
            if role in {"doctor", "chw"} and not is_medical_board:
                messages.info(request, "Medical Board users should use the Medical Board registration forms.")
                return redirect("medical_board_register")
            if role in {"nurse", "nurse_aide", "graduand", "student"} and is_medical_board:
                messages.info(request, "Nursing Council users should use the Nursing Council registration forms.")
                return redirect("nursing_forms_portal")
        if request.user.is_authenticated and request.user.role == 'registrar':
            if is_medical_board and not is_medical_board_user(request.user):
                messages.warning(request, "Medical Board forms are restricted to Medical Board staff and administrators.")
                return redirect('registrar_dashboard')
            if not is_medical_board and not is_nursing_council_user(request.user):
                messages.warning(request, "Nursing Council forms are restricted to Nursing Council staff and administrators.")
                return redirect('registrar_dashboard')
        return super().dispatch(request, *args, **kwargs)

    def is_medical_board_request(self, form_code="", url_name=""):
        return url_name in {"medical_board_register", "medical_board_form_register"} or form_code in self.MEDICAL_BOARD_CODES

    def template_for_request(self, form_code="", url_name=""):
        if self.is_medical_board_request(form_code, url_name):
            return self.medical_template_name
        return self.template_name

    def get_form_class(self, form_code, url_name):
        if form_code:
            return self.FORM_MAP.get(form_code)
        legacy = self.LEGACY_FORM_MAP.get(url_name)
        if isinstance(legacy, str):
            return self.FORM_MAP.get(legacy)
        return legacy

    def get_form_descriptor(self, form_class, url_name=""):
        if not form_class:
            return None
        return {
            "code": getattr(form_class, "form_code", ""),
            "title": getattr(form_class, "form_title", "Online Registration"),
            "help": f"Complete all required sections for {getattr(form_class, 'form_title', 'this application')}.",
        }

    def get(self, request, *args, **kwargs):
        form_code = kwargs.get("form_code")
        url_name = request.resolver_match.url_name
        form_class = self.get_form_class(form_code, url_name)
        template_name = self.template_for_request(form_code, url_name)
        is_medical_board = self.is_medical_board_request(form_code, url_name)
        nursing_form_guide = build_public_form_guide() or self.FORM_GUIDE
        if not form_class:
            return render(request, template_name, {
                "form": None,
                "flow_title": "Medical Board Forms" if is_medical_board else "Nursing Council Forms",
                "flow_help": "Choose the correct Medical Board practitioner or facility form below." if is_medical_board else "Choose the correct applicant pathway and form code below.",
                "form_guide": self.MEDICAL_BOARD_FORM_GUIDE if is_medical_board else nursing_form_guide,
                "is_medical_board": is_medical_board,
                "form_usage_guidance": self.get_form_usage_guidance("", is_medical_board),
            })

        descriptor = self.get_form_descriptor(form_class, url_name)
        return render(request, template_name, {
            "form": form_class(),
            "flow_title": f"{descriptor['code']} - {descriptor['title']}",
            "flow_help": descriptor["help"],
            "form_code": descriptor["code"],
            "form_guide": self.MEDICAL_BOARD_FORM_GUIDE if is_medical_board else nursing_form_guide,
            "is_medical_board": is_medical_board,
            "form_usage_guidance": self.get_form_usage_guidance(descriptor["code"], is_medical_board),
        })

    def post(self, request, *args, **kwargs):
        form_code = kwargs.get("form_code")
        url_name = request.resolver_match.url_name
        form_class = self.get_form_class(form_code, url_name)
        descriptor = self.get_form_descriptor(form_class, url_name)
        form_instance = _model_form_instance_for_user(request.user, form_class)
        if form_instance is not None:
            form = form_class(request.POST, request.FILES, instance=form_instance)
        else:
            form = form_class(request.POST, request.FILES)
        template_name = self.template_for_request(form_code, url_name)
        is_medical_board = self.is_medical_board_request(form_code, url_name)
        nursing_form_guide = build_public_form_guide() or self.FORM_GUIDE

        if form.is_valid():
            result = form.save()
            if isinstance(result, Application) and request.user.is_authenticated:
                result.submitted_by = request.user
                result.save(update_fields=["submitted_by"])
                ApplicationFormResponse.objects.filter(application=result).update(submitted_by=request.user)
            if isinstance(result, Application) and result.form_code == "NC2":
                audit_action(
                    "NC2_ELECTRONIC_ATTESTED",
                    result,
                    actor=request.user if request.user.is_authenticated else None,
                    request=request,
                    new_values={
                        "atp_number": result.atp_number,
                        "paper_application_attached": bool(result.paper_application),
                    },
                )
            link_authenticated_user_to_submission(request.user, result)
            if not isinstance(form, CouncilApplicationForm) and not isinstance(result, Application):
                application_code = self.LEGACY_APPLICATION_CODES.get(url_name)
                if not application_code and is_medical_board and descriptor and descriptor.get("code"):
                    application_code = descriptor["code"]
                if application_code:
                    Application.objects.create(
                        content_type=ContentType.objects.get_for_model(result),
                        object_id=result.id,
                        form_code=application_code,
                        form_title=descriptor["title"] if descriptor else "",
                        status="pending",
                        reviewer_notes="Submitted via public portal",
                    )
            messages.success(request, "Registration submitted successfully.")
            if form_code:
                if isinstance(result, Application) and result.form_code == "NC2":
                    return redirect("application_verification", token=result.verification_token)
                if is_medical_board:
                    return redirect("medical_board_form_register", form_code=form_code)
                return redirect("public_form_code_register", form_code=form_code)
            return redirect(request.resolver_match.url_name)

        return render(request, template_name, {
            "form": form,
            "flow_title": f"{descriptor['code']} - {descriptor['title']}" if descriptor else "Online Registration",
            "flow_help": descriptor["help"] if descriptor else "Submit your registration details below.",
            "form_code": descriptor["code"] if descriptor else "",
            "form_guide": self.MEDICAL_BOARD_FORM_GUIDE if is_medical_board else nursing_form_guide,
            "is_medical_board": is_medical_board,
            "form_usage_guidance": self.get_form_usage_guidance(descriptor["code"] if descriptor else "", is_medical_board),
        })


def application_verification(request, token):
    application = get_object_or_404(
        Application.objects.select_related("content_type", "reviewed_by", "submitted_by"),
        verification_token=token,
        form_code="NC2",
    )
    return render(request, "workforce/application_verification.html", {
        "application": application,
        "professional": application.professional,
    })


def application_verification_qr(request, token):
    application = get_object_or_404(Application, verification_token=token, form_code="NC2")
    verification_url = request.build_absolute_uri(
        reverse("application_verification", kwargs={"token": application.verification_token})
    )
    qr_image = qrcode.make(verification_url)
    output = BytesIO()
    qr_image.save(output, format="PNG")
    return HttpResponse(output.getvalue(), content_type="image/png")


# ====================== DETAIL VIEW (FIXED) ======================

def _staff_editable_submission_form_class(application):
    """Return the original form class only for forms that can be safely corrected."""
    form_class = PublicRegistrationView.FORM_MAP.get((application.form_code or "").upper())
    if not form_class or not issubclass(form_class, CouncilApplicationForm):
        return None
    return form_class


def _staff_submission_edit_form(application, *, data=None, files=None):
    """Load the original form without forcing staff to complete every field at once."""
    form_class = _staff_editable_submission_form_class(application)
    if not form_class:
        return None

    prototype = form_class()
    file_field_names = {
        name for name, field in prototype.fields.items()
        if isinstance(field, forms.FileField)
    }
    initial = dict(application.payload or {})
    for field_name in file_field_names:
        initial.pop(field_name, None)

    form = form_class(data=data, files=files, initial=initial)
    form.allow_incomplete_staff_edit = True
    for field in form.fields.values():
        field.required = False
        field.widget.attrs.pop("required", None)
        field.widget.attrs["aria-required"] = "false"
    return form


class ApplicationSubmissionUpdateView(LoginRequiredMixin, View):
    """Allow an authorised registrar to correct the submitted pending form evidence."""
    template_name = "workforce/application_submission_form.html"

    def dispatch(self, request, *args, **kwargs):
        if not is_registrar(request.user):
            raise Http404("Application not found")
        self.application = get_object_or_404(Application, pk=kwargs["pk"])
        if not can_access_application_record(request.user, self.application):
            raise Http404("Application not found")
        if self.application.status != "pending":
            raise Http404("Only pending applications can have submitted form data corrected")
        if not _staff_editable_submission_form_class(self.application):
            raise Http404("This submitted form cannot be corrected in the platform")
        return super().dispatch(request, *args, **kwargs)

    def _existing_documents(self):
        professional = self.application.professional
        if not professional:
            return []
        content_type = ContentType.objects.get_for_model(professional)
        return ProfessionalDocument.objects.filter(
            content_type=content_type,
            object_id=professional.pk,
        ).order_by("-uploaded_at")[:20]

    def _render(self, request, form):
        return render(request, self.template_name, {
            "application": self.application,
            "form": form,
            "existing_documents": self._existing_documents(),
        })

    def get(self, request, *args, **kwargs):
        return self._render(request, _staff_submission_edit_form(self.application))

    def post(self, request, *args, **kwargs):
        form = _staff_submission_edit_form(
            self.application,
            data=request.POST,
            files=request.FILES,
        )
        if not form.is_valid():
            return self._render(request, form)

        application = self.application
        previous_payload = dict(application.payload or {})
        updated_payload = dict(previous_payload)
        changed_fields = []
        attached_files = []
        professional = application.professional

        for field_name, field in form.fields.items():
            value = form.cleaned_data.get(field_name)
            if isinstance(field, forms.FileField):
                uploads = value if isinstance(value, (list, tuple)) else [value]
                uploads = [upload for upload in uploads if upload]
                if not uploads:
                    continue
                if field_name == "paper_application":
                    application.paper_application = uploads[-1]
                elif professional:
                    content_type = ContentType.objects.get_for_model(professional)
                    for upload in uploads:
                        ProfessionalDocument.objects.create(
                            content_type=content_type,
                            object_id=professional.pk,
                            document_type=None,
                            document_label=str(field.label or "Submitted form supporting document")[:150],
                            file=upload,
                            is_attached=True,
                        )
                value = _payload_value(uploads[-1] if len(uploads) == 1 else uploads)
                attached_files.extend(getattr(upload, "name", "") for upload in uploads)
            else:
                value = _payload_value(value)

            if previous_payload.get(field_name) != value:
                changed_fields.append(field_name)
            updated_payload[field_name] = value

        with transaction.atomic():
            application.payload = updated_payload
            update_fields = ["payload"]
            if "paper_application" in form.cleaned_data and form.cleaned_data.get("paper_application"):
                update_fields.append("paper_application")
            if "applicant_e_signature" in updated_payload:
                application.applicant_e_signature = updated_payload["applicant_e_signature"] or ""
                update_fields.append("applicant_e_signature")
            application.save(update_fields=update_fields)
            from .services.medical_case_workflow import reset_after_revision
            reset_after_revision(application, request.user)
            ApplicationFormResponse.objects.update_or_create(
                application=application,
                form_code=application.form_code,
                form_version="2026.1",
                defaults={"response_json": updated_payload},
            )
            checklist_count = 0
            if is_nursing_council_application(application):
                checklist_count = len(generate_application_checklist(application))
                if application.form_code == "NC2" and application.paper_application:
                    ApplicationChecklistItem.objects.filter(
                        application=application,
                        document_requirement__document_type_code="signed_nc2_application",
                        status__in={"not_uploaded", "uploaded"},
                    ).update(status="verification_pending")
            audit_action(
                "APPLICATION_SUBMISSION_UPDATED",
                application,
                actor=request.user,
                request=request,
                old_values={"changed_fields": changed_fields},
                new_values={
                    "changed_fields": changed_fields,
                    "attached_files": attached_files,
                    "checklist_items": checklist_count,
                },
            )

        messages.success(request, "Submitted form data and supporting documents were updated. The application remains pending review.")
        return redirect("application_detail", pk=application.pk)

class ProfessionalDetailView(LoginRequiredMixin, DetailView):
    template_name = 'workforce/professional_detail.html'
    context_object_name = 'object'

    def get_object(self, **kwargs):
        pk = self.kwargs.get("pk")
        obj = _get_professional_by_pk(pk)
        if obj and _can_access_professional_detail(self.request.user, obj):
            return obj
        raise Http404("Professional not found")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        obj = self.object

        ct = ContentType.objects.get_for_model(obj)

        context.update({
            "model_slug": obj.__class__.__name__.lower(),
            "documents": ProfessionalDocument.objects.filter(content_type=ct, object_id=obj.id),
            "photos": ProfessionalPhoto.objects.filter(content_type=ct, object_id=obj.id),
            "postings": PostingHistory.objects.filter(content_type=ct, object_id=obj.id),
            "cpd_count": CPDRecord.objects.filter(content_type=ct, object_id=obj.id).count(),
            "can_upload_professional_media": can_manage_regulatory_operations(self.request.user),
            "qualification_records": Qualification.objects.filter(
                content_type=ct,
                object_id=obj.id,
            ).select_related("institution").order_by("-date_completed", "-completion_year", "qualification_name"),
            "photo_form": ProfessionalPhotoForm(),
            "document_form": ProfessionalDocumentForm(),
        })

        return context


class ApplicationDetailView(LoginRequiredMixin, DetailView):
    model = Application
    template_name = 'workforce/application_detail.html'

    def get_object(self, queryset=None):
        application = super().get_object(queryset=queryset)
        if not can_access_application_record(self.request.user, application):
            raise Http404("Application not found")
        return application

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit_application"] = is_registrar(self.request.user)
        application = self.object
        context["can_edit_submitted_form"] = (
            context["can_edit_application"]
            and application.status == "pending"
            and bool(_staff_editable_submission_form_class(application))
        )
        if is_nursing_council_application(application):
            prepare_nursing_application_submission(application, actor=self.request.user, request=self.request)
        app_ct = ContentType.objects.get_for_model(application)
        repository_evidence = list(
            Document.objects.filter(
                related_content_type=app_ct,
                related_object_id=application.pk,
            ).select_related("folder", "document_type").prefetch_related("versions").order_by("-updated_at")
        )
        professional = getattr(application, "professional", None)
        if professional:
            professional_ct = ContentType.objects.get_for_model(professional)
            repository_evidence.extend(
                Document.objects.filter(
                    related_content_type=professional_ct,
                    related_object_id=professional.pk,
                ).select_related("folder", "document_type").prefetch_related("versions").order_by("-updated_at")[:10]
            )
        context["repository_evidence"] = [
            document for document in repository_evidence
            if can_view_document(self.request.user, document)
        ]
        context["checklist_items"] = ApplicationChecklistItem.objects.filter(
            application=application,
        ).select_related("document_requirement", "document", "verified_by")
        context["application_receipts"] = Receipt.objects.filter(application=application).order_by("-transaction_date")
        context["issued_documents"] = application.issued_documents.select_related(
            "issued_by",
            "recipient_user",
            "mailbox_thread",
            "practicing_record",
        )
        context["can_issue_licence_document"] = context["can_edit_application"] and application.status == "approved"
        context["status_history"] = application.status_history.select_related("changed_by").all()[:20]
        context["supervisor_assignments"] = SupervisorAssignment.objects.filter(application=application).select_related("supervisor_user")
        context["is_nursing_application"] = is_nursing_council_application(application)
        return context


class ApplicationUpdateView(LoginRequiredMixin, UpdateView):
    model = Application
    form_class = ApplicationForm
    template_name = 'workforce/application_form.html'

    def dispatch(self, request, *args, **kwargs):
        if not is_registrar(request.user):
            raise Http404("Application not found")
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        application = super().get_object(queryset=queryset)
        from .services.medical_case_workflow import pathway
        if pathway(application):
            raise Http404("Use the Medical Board case workflow and submitted-form correction screen.")
        if not can_access_application_record(self.request.user, application):
            raise Http404("Application not found")
        return application

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        application = self.object
        context["can_edit_submitted_form"] = (
            application.status == "pending"
            and bool(_staff_editable_submission_form_class(application))
        )
        return context

    def form_valid(self, form):
        old_application = self.get_object()
        old_status = old_application.status
        application = form.save(commit=False)
        if application.status == "approved" and old_status != "approved":
            application.status = old_status
            application.save()
            result = approve_nursing_application(application, actor=self.request.user, request=self.request)
            if not result.get("approved"):
                for error in result.get("errors", []):
                    messages.error(self.request, error)
                return redirect('application_detail', pk=application.pk)
            mark_users_linked_for_professional(application.professional)
            messages.success(self.request, "Application approved through the configured workflow.")
            return redirect('application_detail', pk=application.pk)
        if application.status == "rejected" and old_status != "rejected":
            application.status = old_status
            application.save()
            reject_nursing_application(application, actor=self.request.user, request=self.request, reason=application.reviewer_notes)
            messages.success(self.request, "Application rejected through the configured workflow.")
            return redirect('application_detail', pk=application.pk)
        if application.status in {'approved', 'rejected'} and not application.reviewed_by:
            application.reviewed_by = self.request.user
        application.save()
        if application.status == "approved":
            mark_users_linked_for_professional(application.professional)
        messages.success(self.request, "Application updated successfully.")
        return redirect('application_detail', pk=application.pk)


@login_required
def upload_professional_media(request, pk):
    if not can_manage_regulatory_operations(request.user):
        raise Http404("Professional not found")

    professional = _get_professional_by_pk(pk)
    if not professional or not can_access_professional_record(request.user, professional):
        raise Http404("Professional not found")

    ct = ContentType.objects.get_for_model(professional)
    if request.method == "POST":
        media_type = request.POST.get("media_type")
        if media_type == "photo":
            form = ProfessionalPhotoForm(request.POST, request.FILES)
            if form.is_valid():
                photo = form.save(commit=False)
                photo.content_type = ct
                photo.object_id = professional.id
                photo.save()
        else:
            form = ProfessionalDocumentForm(request.POST, request.FILES)
            if form.is_valid():
                doc = form.save(commit=False)
                doc.content_type = ct
                doc.object_id = professional.id
                doc.save()
        return redirect("professional_detail", pk=professional.id)

    return redirect("professional_detail", pk=professional.id)


# ====================== DASHBOARDS ======================

@login_required
def professional_dashboard(request):
    professional = getattr(request.user, "professional_record", None)
    if professional is None:
        for model in [NursingProfessional, MedicalDoctor, Midwife, CommunityHealthWorker, NurseAide, HealthStudent]:
            professional = _professional_queryset(model, request.user).first()
            if professional:
                break
    applications = _application_queryset_for(professional)

    context = {
        'applications': applications,
        'professional': professional,
        'professional_record_status': getattr(request.user, 'professional_record_status', 'unmatched'),
        'professional_link_review_note': getattr(request.user, 'professional_link_review_note', ''),
        'next_registration_url_name': get_next_url_name_for_role(getattr(request.user, 'role', '')),
    }
    context.update(build_professional_identity_context(professional))
    return render(request, 'workforce/professional_dashboard.html', context)


@login_required
def admin_dashboard(request):
    return redirect('/dashboard/admin/')


@login_required
def registrar_dashboard(request):
    return redirect('/dashboard/registrar/')


# ====================== APPROVAL (SECURED) ======================

def is_registrar(user):
    return can_manage_regulatory_operations(user) or (
        user.is_authenticated
        and user.is_active
        and user.groups.filter(name="Registrar").exists()
    )


@login_required
@user_passes_test(is_registrar)
def approve_application(request, pk):
    if request.method != "POST":
        return redirect("registrar_dashboard")

    app = get_object_or_404(Application, pk=pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")

    result = approve_nursing_application(app, actor=request.user, request=request)
    if not result.get("approved"):
        for error in result.get("errors", []):
            messages.error(request, error)
        messages.warning(request, "Application was not approved because required workflow checks are incomplete.")
        return redirect('application_detail', pk=app.pk)

    send_application_status_email(app)
    mark_users_linked_for_professional(app.professional)

    if app.form_code == "NC3":
        messages.success(request, "NC3 renewal approved. Confirm the certificate details and validity dates, then preview before issuing.")
        return redirect("nc3_certificate_prepare", pk=app.pk)
    messages.success(request, "Application approved. You can now issue the official practice document.")
    return redirect('application_detail', pk=app.pk)


@login_required
@user_passes_test(is_registrar)
@require_POST
def issue_application_document(request, pk):
    app = get_object_or_404(Application, pk=pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")

    try:
        issued = issue_application_licence_document(
            app,
            issuer=request.user,
            delivery_channel=request.POST.get("delivery_channel", "both"),
            request=request,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        delivery = issued.get_delivery_channel_display().lower()
        if issued.status == "sent":
            messages.success(request, f"{issued.get_document_type_display()} issued and sent by {delivery}.")
        else:
            messages.warning(request, f"{issued.get_document_type_display()} was generated, but delivery by {delivery} did not complete.")
    return redirect('application_detail', pk=app.pk)


@login_required
@user_passes_test(is_registrar)
def reject_application(request, pk):
    if request.method != "POST":
        return redirect("registrar_dashboard")

    app = get_object_or_404(Application, pk=pk)
    from .services.medical_case_workflow import pathway, ensure_case
    if pathway(app):
        if not is_medical_board_staff(request.user):raise Http404
        case=ensure_case(app)
        if case:return redirect('medical_case_detail',pk=case.pk)
        messages.error(request,"Final Medical Board decisions require the governed correction workflow.")
        return redirect('application_detail',pk=app.pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")

    reject_nursing_application(app, actor=request.user, request=request, reason=request.POST.get("reason", "Rejected by registrar"))
    send_application_status_email(app)
    messages.success(request, "Application rejected.")
    return redirect('application_detail', pk=app.pk)


@login_required
@user_passes_test(is_registrar)
@require_POST
def generate_application_checklist_view(request, pk):
    app = get_object_or_404(Application, pk=pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")
    items = generate_application_checklist(app)
    messages.success(request, f"Generated or refreshed {len(items)} checklist items.")
    return redirect("application_detail", pk=app.pk)


@login_required
@user_passes_test(is_registrar)
@require_POST
def review_application_checklist_item(request, pk, item_id):
    app = get_object_or_404(Application, pk=pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")
    item = get_object_or_404(ApplicationChecklistItem, pk=item_id, application=app)
    status = request.POST.get("status", "accepted")
    if status not in {"accepted", "rejected", "waived", "verification_pending"}:
        messages.error(request, "Invalid checklist status.")
        return redirect("application_detail", pk=app.pk)
    review_checklist_item(
        item,
        status=status,
        actor=request.user,
        request=request,
        rejection_reason=request.POST.get("rejection_reason", ""),
    )
    messages.success(request, f"Checklist item marked as {status.replace('_', ' ')}.")
    return redirect("application_detail", pk=app.pk)


@login_required
@user_passes_test(is_registrar)
@require_POST
def verify_application_payment_view(request, pk):
    app = get_object_or_404(Application, pk=pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")
    updated = verify_application_payment(app, actor=request.user, request=request)
    if updated:
        messages.success(request, f"Verified {updated} receipt record(s).")
    else:
        messages.info(request, "No pending receipt records were found for this application.")
    return redirect("application_detail", pk=app.pk)


@login_required
@user_passes_test(is_registrar)
@require_POST
def create_supervisor_assignment_view(request, pk):
    app = get_object_or_404(Application, pk=pk)
    if not can_access_application_record(request.user, app):
        raise Http404("Application not found")
    supervisor_name = request.POST.get("supervisor_name", "").strip()
    if not supervisor_name:
        messages.error(request, "Supervisor name is required.")
        return redirect("application_detail", pk=app.pk)
    create_supervisor_assignment(
        application=app,
        supervisor_name=supervisor_name,
        supervisor_registration_number=request.POST.get("supervisor_registration_number", ""),
        employer_name=request.POST.get("employer_name", ""),
        actor=request.user,
        request=request,
    )
    messages.success(request, "Supervisor assignment created.")
    return redirect("application_detail", pk=app.pk)


@login_required
@user_passes_test(is_registrar)
@require_POST
def complete_supervisor_assignment_view(request, assignment_id):
    assignment = get_object_or_404(SupervisorAssignment, pk=assignment_id)
    if not can_access_application_record(request.user, assignment.application):
        raise Http404("Supervisor assignment not found")
    complete_supervisor_competency(
        assignment=assignment,
        actor=request.user,
        result=request.POST.get("result", "competent"),
        comments=request.POST.get("comments", ""),
        request=request,
    )
    messages.success(request, "Supervisor competency assessment completed.")
    return redirect("application_detail", pk=assignment.application.pk)


def _medical_public_licence_status(professional):
    if not getattr(professional, "is_active", True):
        return "Inactive"
    expiry = getattr(professional, "license_expiry_date", None)
    if expiry:
        return "Active" if expiry >= date.today() else "Expired"
    if isinstance(professional, CommunityHealthWorker):
        return "Registered"
    return "Registration recorded"


def _medical_professional_conditions(professional):
    registration_number = (getattr(professional, "registration_no", "") or "").strip()
    content_type = ContentType.objects.get_for_model(professional)
    query = Q(subject_content_type=content_type, subject_object_id=professional.pk)
    if registration_number:
        query |= Q(subject_identifier__iexact=registration_number)
    return RegulatoryDecisionRecord.objects.filter(
        query,
        office_scope="medical",
        status="final",
    ).exclude(conditions="").filter(
        Q(expiry_date__isnull=True) | Q(expiry_date__gte=date.today())
    )


def _safe_public_medical_professional(professional, category):
    status = _medical_public_licence_status(professional)
    conditions_count = _medical_professional_conditions(professional).count()
    specialty_or_training = getattr(professional, "specialty", "") or getattr(professional, "training_level", "")
    return {
        "full_name": f"{professional.first_name} {professional.last_name}".strip(),
        "registration_number": professional.registration_no or "",
        "practitioner_number": professional.registration_number or getattr(professional, "community_id", "") or "",
        "professional_category": category,
        "specialty_or_training": specialty_or_training or "",
        "licence_status": status,
        "licence_expiry_date": getattr(professional, "license_expiry_date", None).isoformat() if getattr(professional, "license_expiry_date", None) else "",
        "eligible_to_practice": status in {"Active", "Registered"},
        "conditions_summary": "Active conditions recorded" if conditions_count else "No active public conditions recorded",
        "source": "Operational Medical Board register",
    }


def _medical_import_record_status(record):
    if record.record_type == "practicing_license":
        return "Practising certificate"
    if record.record_type in {"full", "full_approved", "workforce_listing"}:
        return "Registered"
    return record.get_record_type_display()


def _safe_public_medical_import_record(record):
    status = _medical_import_record_status(record)
    category = "Community Health Worker" if record.target_model == "communityhealthworker" else "Medical Doctor / Specialist"
    if record.target_model == "other":
        category = record.category or "Medical Board practitioner"
    return {
        "full_name": record.full_name,
        "registration_number": record.registration_no or "",
        "practitioner_number": record.practitioner_number or "",
        "professional_category": category,
        "specialty_or_training": record.qualification_name or record.category or "",
        "licence_status": status,
        "licence_expiry_date": "",
        "eligible_to_practice": status in {"Practising certificate", "Registered"},
        "conditions_summary": "Check with Medical Board for current conditions",
        "source": f"Medical Board import {record.record_year or ''}".strip(),
    }


def _medical_public_row_identity(row):
    return (
        (row.get("registration_number") or "").strip().upper(),
        (row.get("practitioner_number") or "").strip().upper(),
        (row.get("full_name") or "").strip().upper(),
        (row.get("professional_category") or "").strip().upper(),
    )


def search_public_medical_board_register(*, query="", registration_number="", practitioner_number="", professional_category="", licence_status=""):
    rows = []
    model_category = [
        (MedicalDoctor, "Medical Doctor / Specialist"),
        (CommunityHealthWorker, "Community Health Worker"),
    ]
    for model, category in model_category:
        queryset = model.objects.all()
        if query:
            queryset = queryset.filter(
                Q(first_name__icontains=query)
                | Q(last_name__icontains=query)
                | Q(registration_no__icontains=query)
                | Q(registration_number__icontains=query)
            )
            if model is CommunityHealthWorker:
                queryset = queryset | model.objects.filter(community_id__icontains=query)
            if model is MedicalDoctor:
                queryset = queryset | model.objects.filter(specialty__icontains=query)
        if registration_number:
            queryset = queryset.filter(registration_no__icontains=registration_number)
        if practitioner_number:
            filters = Q(registration_number__icontains=practitioner_number)
            if model is CommunityHealthWorker:
                filters |= Q(community_id__icontains=practitioner_number)
            queryset = queryset.filter(filters)
        if professional_category and professional_category.lower() not in category.lower():
            continue
        for obj in queryset.distinct().order_by("last_name", "first_name")[:100]:
            safe = _safe_public_medical_professional(obj, category)
            if licence_status and safe["licence_status"].lower() != licence_status.lower():
                continue
            rows.append(safe)

    imported_records = quality_approved_import_records(
        PracticingLicenseRecord.objects.filter(
            batch__source_kind="medical_board_workbook",
            target_model__in=["medicaldoctor", "communityhealthworker", "other"],
            record_type__in=["full", "full_approved", "workforce_listing", "practicing_license"],
        )
    )
    if query:
        imported_records = imported_records.filter(
            Q(full_name__icontains=query)
            | Q(registration_no__icontains=query)
            | Q(practitioner_number__icontains=query)
            | Q(category__icontains=query)
            | Q(qualification_name__icontains=query)
        )
    if registration_number:
        imported_records = imported_records.filter(registration_no__icontains=registration_number)
    if practitioner_number:
        imported_records = imported_records.filter(practitioner_number__icontains=practitioner_number)
    if professional_category:
        imported_records = imported_records.filter(
            Q(category__icontains=professional_category)
            | Q(target_model__icontains=professional_category.replace(" ", "").lower())
        )

    for record in imported_records.order_by("-record_year", "-issued_date", "full_name")[:150]:
        safe = _safe_public_medical_import_record(record)
        if licence_status and safe["licence_status"].lower() != licence_status.lower():
            continue
        rows.append(safe)

    deduped = []
    seen = set()
    for row in rows:
        identity = _medical_public_row_identity(row)
        if identity in seen:
            continue
        seen.add(identity)
        deduped.append(row)
    return deduped[:100]


def public_medical_board_register_search(request):
    search_params = {
        "q": request.GET.get("name", "") or request.GET.get("q", ""),
        "registration_number": request.GET.get("registration_number", ""),
        "practitioner_number": request.GET.get("practitioner_number", ""),
        "professional_category": request.GET.get("professional_category", ""),
        "licence_status": request.GET.get("licence_status", ""),
    }
    rows = search_public_medical_board_register(
        query=search_params["q"],
        registration_number=search_params["registration_number"],
        practitioner_number=search_params["practitioner_number"],
        professional_category=search_params["professional_category"],
        licence_status=search_params["licence_status"],
    )
    payload = {"count": len(rows), "results": rows}
    wants_json = (
        request.GET.get("format") == "json"
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )
    if wants_json:
        return JsonResponse(payload)

    searched = any(value.strip() for value in search_params.values())
    return render(request, "workforce/public_medical_board_register_search.html", {
        "search_params": search_params,
        "results": rows,
        "result_count": len(rows),
        "searched": searched,
    })


def public_nursing_register_search(request):
    search_params = {
        "q": request.GET.get("name", "") or request.GET.get("q", ""),
        "registration_number": request.GET.get("registration_number", ""),
        "practitioner_number": request.GET.get("practitioner_number", ""),
        "professional_category": request.GET.get("professional_category", ""),
        "licence_status": request.GET.get("licence_status", ""),
    }
    rows = search_public_nursing_register(
        query=search_params["q"],
        registration_number=search_params["registration_number"],
        practitioner_number=search_params["practitioner_number"],
        professional_category=search_params["professional_category"],
        licence_status=search_params["licence_status"],
    )
    payload = {"count": len(rows), "results": rows}
    wants_json = (
        request.GET.get("format") == "json"
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )
    if wants_json:
        return JsonResponse(payload)

    searched = any(value.strip() for value in search_params.values())
    return render(request, "workforce/public_nursing_register_search.html", {
        "search_params": search_params,
        "results": rows,
        "result_count": len(rows),
        "searched": searched,
    })


@login_required
@user_passes_test(is_registrar)
def nursing_workflow_tools(request):
    employer_result = None
    deceased_result = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "employer_verify":
            employer_result = create_employer_verification_request(
                actor=request.user,
                registration_number=request.POST.get("registration_number", ""),
                practitioner_number=request.POST.get("practitioner_number", ""),
                employer_name=request.POST.get("employer_name", ""),
                facility_name=request.POST.get("facility_name", ""),
                comments=request.POST.get("comments", ""),
                request=request,
            )
            messages.success(request, "Employer verification request recorded.")
        elif action == "deceased_notice":
            date_value = request.POST.get("date_of_death")
            try:
                date_of_death = date.fromisoformat(date_value)
            except (TypeError, ValueError):
                messages.error(request, "A valid date of death is required.")
                return redirect("nursing_workflow_tools")
            deceased_result = create_deceased_notification(
                actor=request.user,
                name_at_report=request.POST.get("name_at_report", ""),
                date_of_death=date_of_death,
                registration_number=request.POST.get("registration_number", ""),
                practitioner_number=request.POST.get("practitioner_number", ""),
                workforce_category=request.POST.get("workforce_category", ""),
                facility_name=request.POST.get("facility_name", ""),
                comments=request.POST.get("comments", ""),
                request=request,
            )
            messages.success(request, "Deceased notification recorded for registrar approval.")

    return render(request, "workforce/nursing_workflow_tools.html", {
        "employer_result": employer_result,
        "deceased_result": deceased_result,
        "recent_employer_requests": EmployerVerificationRequest.objects.order_by("-created_at")[:10],
        "recent_deceased_notifications": DeceasedNotification.objects.order_by("-created_at")[:10],
    })


@login_required
@user_passes_test(is_registrar)
@require_POST
def approve_deceased_notification_view(request, pk):
    notification = get_object_or_404(DeceasedNotification, pk=pk)
    approve_deceased_notification(notification, actor=request.user, request=request)
    messages.success(request, "Deceased notification approved and practitioner removed from active workforce counts.")
    return redirect("nursing_workflow_tools")
