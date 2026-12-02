from datetime import date

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.forms import modelform_factory
from django.http import Http404
from django.db.models import Q, Subquery
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.views import View
from django.views.generic import TemplateView

from .record_registry import MODEL_REGISTRY
from apps.dashboard.access import (
    MEDICAL_BOARD_FORM_CODES,
    MEDICAL_BOARD_PROFESSIONAL_MODELS,
    NURSING_COUNCIL_PROFESSIONAL_MODELS,
    is_data_quality_reviewer,
    is_medical_board_staff,
    is_nursing_council_staff,
)
from apps.dashboard.reference_breakdown import build_reference_breakdown
from apps.dashboard.registry_archive import (
    active_import_record_queryset,
    active_professional_count,
    archive_context_for_request,
)
from apps.dashboard.report_freshness import mark_report_data_changed
from apps.workforce.services.medical_review_sync import medical_record_review_context, sync_medical_record_review
from apps.dashboard.forms import MedicalBoardATPReceiptForm
from apps.dashboard.models import Receipt
from apps.workforce.forms import MEDICAL_BOARD_SPECIALIST_CHOICES, MultipleDocumentFileField
from apps.complaints.models import RegulatoryDecisionRecord
from apps.workforce.models import (
    Application,
    AuditLog,
    Cadre,
    CommunityHealthWorker,
    CPDRecord,
    EmploymentRecord,
    Facility,
    HealthStudent,
    MedicalDoctor,
    Midwife,
    NurseAide,
    NursingProfessional,
    ProfessionalDocument,
    ProfessionalPhoto,
    PracticingLicenseRecord,
    TrainingInstitution,
)

MEDICAL_SPECIALIST_SLUG = "medicalspecialist"
MEDICAL_BOARD_RECORD_SLUGS = set(MEDICAL_BOARD_PROFESSIONAL_MODELS) | {MEDICAL_SPECIALIST_SLUG}
NURSING_COUNCIL_RECORD_SLUGS = set(NURSING_COUNCIL_PROFESSIONAL_MODELS) | {"graduand"}
MEDICAL_RECEIPT_ROLES = {"doctor", "chw"}
NURSING_RECEIPT_ROLES = {"nurse", "nurse_aide", "graduand", "student"}
DOMAIN_SCOPED_CONTENT_MODELS = {
    "ProfessionalDocument",
    "ProfessionalPhoto",
    "CPDRecord",
    "CompetencyAssessment",
    "DuplicateReviewQueue",
    "DeceasedRecord",
}
SPECIALIST_VALUES = {value for value, _label in MEDICAL_BOARD_SPECIALIST_CHOICES}
SPECIALIST_KEYWORDS = (
    "specialist",
    "specialty",
    "paediatric",
    "peadiatric",
    "anaest",
    "radiolog",
    "cardio",
    "obstetric",
    "gynaec",
    "gynec",
    "surgeon",
    "surgery",
    "patholog",
    "microbiolog",
    "oncolog",
    "dermatolog",
    "psychiat",
)
GENERIC_SPECIALTY_LABELS = {
    "",
    "general practice",
    "medical board practitioner",
    "medical doctor",
    "overseas medical board practitioner",
}
MODEL_CADRE_CATEGORIES = {
    "MedicalDoctor": {"medical"},
    "CommunityHealthWorker": {"chw"},
    "NursingProfessional": {"nursing"},
    "Midwife": {"midwifery"},
    "NurseAide": {"nursing"},
    "HealthStudent": {"nursing", "midwifery"},
}
REPORT_STALE_MODEL_NAMES = {
    "Application",
    "CommunityHealthWorker",
    "EmploymentRecord",
    "HealthStudent",
    "MedicalDoctor",
    "Midwife",
    "NurseAide",
    "NursingProfessional",
    "PracticingLicenseRecord",
    "ProfessionalDocument",
    "ProfessionalPhoto",
    "Qualification",
    "Receipt",
    "TrainingInstitution",
}
OPERATIONAL_AUDIT_MODEL_NAMES = {
    "CommunityHealthWorker",
    "MedicalDoctor",
    "NursingProfessional",
    "Midwife",
    "NurseAide",
    "PracticingLicenseRecord",
}
PRACTICING_LICENCE_LIFECYCLE = {
    "provisional": {
        "label": "Provisional Licence",
        "rank": 1,
        "badge": "warning",
        "detail": "Provisional registration is the current licence stage.",
    },
    # Historic imports can use either value for a Full Licence.  Treat both
    # consistently in the staff-facing lifecycle, while retaining the source
    # value for audit and import traceability.
    "full": {
        "label": "Full Licence",
        "rank": 2,
        "badge": "info",
        "detail": "Full Licence is the current licence stage.",
    },
    "full_approved": {
        "label": "Full Licence",
        "rank": 2,
        "badge": "success",
        "detail": "Full Licence has been approved and is the current licence stage.",
    },
    "practicing_license": {
        "label": "Authority to Practice (ATP)",
        "rank": 3,
        "badge": "primary",
        "detail": "Authority to Practice is the current licence stage.",
    },
    "temporary": {
        "label": "Temporary Certificate",
        "rank": 1,
        "badge": "secondary",
        "detail": "A temporary certificate is the current licence stage.",
    },
}
DEFAULT_CADRES = {
    "MedicalDoctor": (("Medical Doctor", "medical"), ("Medical Specialist", "medical")),
    "CommunityHealthWorker": (("Community Health Worker", "chw"),),
    "NursingProfessional": (("Nursing", "nursing"),),
    "Midwife": (("Midwifery", "midwifery"),),
    "NurseAide": (("Nurse Aide", "nursing"),),
    "HealthStudent": (("Nursing Graduand", "nursing"), ("Midwifery Graduand", "midwifery")),
}
EMPLOYMENT_STATUS_EDIT_MODELS = {"MedicalDoctor", "CommunityHealthWorker"}


def _report_scope_for_record_change(model, model_slug, obj=None):
    normalized_slug = (model_slug or "").lower()
    if normalized_slug in MEDICAL_BOARD_RECORD_SLUGS:
        return "medical"
    if normalized_slug in NURSING_COUNCIL_RECORD_SLUGS:
        return "nursing"
    if model.__name__ == "PracticingLicenseRecord" and obj is not None:
        target_model = (getattr(obj, "target_model", "") or "").lower()
        if target_model in MEDICAL_BOARD_RECORD_SLUGS:
            return "medical"
        if target_model in NURSING_COUNCIL_RECORD_SLUGS:
            return "nursing"
    return None


def _mark_reports_stale_for_record_change(model, model_slug, obj, action):
    if model.__name__ not in REPORT_STALE_MODEL_NAMES:
        return
    scope = _report_scope_for_record_change(model, model_slug, obj)
    source_label = f"{model.__name__} #{getattr(obj, 'pk', '')}".strip()
    mark_report_data_changed(
        scope=scope,
        reason=f"Records Hub {action}: {model.__name__}",
        source_label=source_label,
    )


def _audit_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_audit_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _audit_value(item) for key, item in value.items()}
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "pk"):
        return value.pk
    if hasattr(value, "name"):
        return value.name
    return str(value)


def _operational_record_snapshot(obj):
    return {
        field.name: _audit_value(getattr(obj, field.name))
        for field in obj._meta.fields
        if field.name not in {"id", "created_at", "updated_at"}
    }


def _request_audit_metadata(request):
    forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR", "") or "").split(",")[0].strip()
    return {
        "ip_address": forwarded or request.META.get("REMOTE_ADDR") or None,
        "user_agent": request.META.get("HTTP_USER_AGENT", ""),
    }


def _preserve_analytics_promotion_provenance(obj, old_values):
    if obj.__class__.__name__ != "PracticingLicenseRecord":
        return
    previous_payload = old_values.get("raw_payload")
    if not isinstance(previous_payload, dict):
        return
    provenance = previous_payload.get("_nursing_analytics_promotion")
    if not provenance:
        return
    payload = dict(obj.raw_payload) if isinstance(obj.raw_payload, dict) else {}
    payload["_nursing_analytics_promotion"] = provenance
    obj.raw_payload = payload


def _practicing_licence_lifecycle_status(record_or_type):
    """Return the staff-facing lifecycle stage for an imported licence row.

    The record type remains the source-of-truth persisted value.  Keeping this
    presentation status derived means a corrected record immediately shows the
    appropriate stage without a migration or a second, drifting status column.
    """
    record_type = getattr(record_or_type, "record_type", record_or_type)
    status = PRACTICING_LICENCE_LIFECYCLE.get(str(record_type or ""))
    if status:
        return {"code": record_type, **status}

    label = str(record_type or "").replace("_", " ").strip().title() or "Not specified"
    return {
        "code": record_type or "",
        "label": label,
        "rank": 0,
        "badge": "secondary",
        "detail": "This record is not part of the provisional, full-licence, or ATP lifecycle.",
    }


def _lifecycle_status_change(old_record_type, new_record_type):
    old_status = _practicing_licence_lifecycle_status(old_record_type)
    new_status = _practicing_licence_lifecycle_status(new_record_type)
    return old_status, new_status, new_status["rank"] > old_status["rank"]


MEDICAL_IMPORT_TARGET_MODELS = {"medicaldoctor", "communityhealthworker", "other"}
NURSING_IMPORT_TARGET_MODELS = {"nursingprofessional", "midwife", "nurseaide", "healthstudent"}
RECORD_PAGE_SIZE_OPTIONS = (25, 50, 100, 250)
PROFESSIONAL_MODEL_NAMES = {
    "NursingProfessional",
    "MedicalDoctor",
    "Midwife",
    "CommunityHealthWorker",
    "HealthStudent",
    "NurseAide",
}
INTERNAL_RECORD_SLUGS = {
    "user",
    "notification",
    "ocrdocument",
    "report",
    "workforcesnapshot",
}
MEDICAL_RECORD_HUB_SLUGS = {
    "application",
    "cadre",
    "communityhealthworker",
    "cpdrecord",
    "deceasedrecord",
    "documenttype",
    "duplicatereviewqueue",
    "facility",
    "location",
    "medicaldoctor",
    MEDICAL_SPECIALIST_SLUG,
    "practicinglicenserecord",
    "professionaldocument",
    "professionalphoto",
    "receipt",
    "traininginstitution",
}
NURSING_RECORD_HUB_SLUGS = {
    "application",
    "cadre",
    "competencyassessment",
    "cpdrecord",
    "deceasedrecord",
    "documenttype",
    "duplicatereviewqueue",
    "facility",
    "graduand",
    "healthstudent",
    "location",
    "midwife",
    "nurseaide",
    "nursingprofessional",
    "practicinglicenserecord",
    "professionaldocument",
    "professionalphoto",
    "receipt",
    "traininginstitution",
}


def resolve_model(model_slug):
    model = MODEL_REGISTRY.get(model_slug)
    if not model:
        raise Http404("Unknown model.")
    return model


def build_form_class(model):
    fields = [
        field.name
        for field in model._meta.fields
        if field.editable and not field.auto_created and field.name != "id"
    ]
    form_class = modelform_factory(model, fields=fields)

    class StyledForm(form_class):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            if _is_professional_model(model):
                self.fields["supporting_documents"] = MultipleDocumentFileField(
                    required=False,
                    label="Additional supporting documents (optional, multiple files)",
                    help_text=(
                        "Select all scanned pages at once. PDF, JPG, PNG, and TIFF files are accepted. "
                        "Existing attachments are retained unless they are explicitly replaced or removed."
                    ),
                )
                id_document_field = self.fields.get("id_document_image")
                if id_document_field:
                    id_document_field.label = "ID document (PDF or image)"
                    id_document_field.widget.attrs["accept"] = ".pdf,image/jpeg,image/png,image/tiff"
                if model.__name__ in EMPLOYMENT_STATUS_EDIT_MODELS:
                    self.fields["employment_status"] = forms.ChoiceField(
                        choices=[("", "---------")] + list(EmploymentRecord.EMPLOYMENT_STATUS_CHOICES),
                        required=False,
                        label="Employment status",
                    )
                    if self.instance and self.instance.pk:
                        current_employment = _current_employment_record_for_professional(self.instance)
                        if current_employment:
                            self.initial["employment_status"] = current_employment.employment_status
            elif model.__name__ == "PracticingLicenseRecord":
                self.fields["supporting_documents"] = MultipleDocumentFileField(
                    required=False,
                    label="ID documents and supporting evidence (optional, multiple files)",
                    help_text=(
                        "Upload the applicant's identification, receipt scans, certificates, or other supporting pages. "
                        "PDF, JPG, PNG, and TIFF files are accepted; existing files remain attached."
                    ),
                )
            if model.__name__ == "PracticingLicenseRecord":
                payment_labels = {
                    "reference_number": "Official receipt number / payment reference",
                    "payment_date": "Receipt payment date",
                    "amount": "Receipt amount (PGK)",
                    "payment_method": "Receipt payment method",
                }
                specialty_field = self.fields.get("specialty")
                if specialty_field:
                    specialty_field.label = "Specialty"
                    specialty_field.help_text = (
                        "Update this when the practitioner receives a recognised specialty. "
                        "Leave blank if none has been confirmed."
                    )
                qualification_field = self.fields.get("qualification_name")
                if qualification_field:
                    qualification_field.label = "Qualifications"
                    qualification_field.help_text = (
                        "Record the qualification that supports the practitioner's specialty, "
                        "or their highest relevant professional qualification."
                    )
                for field_name, label in payment_labels.items():
                    if field_name in self.fields:
                        self.fields[field_name].label = label
            for field_name, field in self.fields.items():
                if isinstance(field, forms.DateTimeField):
                    attrs = dict(field.widget.attrs)
                    attrs["autocomplete"] = "off"
                    field.widget = forms.DateTimeInput(
                        format="%Y-%m-%dT%H:%M",
                        attrs={**attrs, "type": "datetime-local"},
                    )
                    field.input_formats = (
                        "%Y-%m-%dT%H:%M",
                        "%Y-%m-%d %H:%M",
                        "%d-%m-%Y %H:%M",
                        "%d/%m/%Y %H:%M",
                    )
                    if not field.help_text:
                        field.help_text = "Select the date and time, or type DD-MM-YYYY HH:MM."
                elif isinstance(field, forms.DateField):
                    attrs = dict(field.widget.attrs)
                    attrs["autocomplete"] = "off"
                    field.widget = forms.DateInput(
                        format="%Y-%m-%d",
                        attrs={**attrs, "type": "date"},
                    )
                    field.input_formats = (
                        "%Y-%m-%d",
                        "%d-%m-%Y",
                        "%d/%m/%Y",
                        "%d.%m.%Y",
                    )
                    if not field.help_text:
                        field.help_text = "Select a date from the calendar. If typing, use DD-MM-YYYY."
                css_class = "form-control"
                if isinstance(field.widget, forms.CheckboxInput):
                    css_class = "form-check-input"
                if isinstance(field.widget, forms.FileInput):
                    css_class = "form-control-file"
                existing = field.widget.attrs.get("class", "")
                field.widget.attrs["class"] = f"{existing} {css_class}".strip()
                if isinstance(field, forms.ModelChoiceField):
                    field.queryset = field.queryset.only("id")
                    if field_name == "application":
                        field.label_from_instance = lambda obj: f"{getattr(obj, 'form_code', 'Application')} #{obj.pk}"
                    elif field_name == "user":
                        field.label_from_instance = lambda obj: getattr(obj, "username", str(obj))
                    elif field_name == "content_type":
                        field.label_from_instance = lambda obj: f"{obj.app_label}.{obj.model}"

    return StyledForm


def _current_employment_record_for_professional(professional):
    if professional is None or not getattr(professional, "pk", None):
        return None
    return (
        EmploymentRecord.objects.filter(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
        )
        .order_by("-is_current", "-created_at", "-pk")
        .first()
    )


def _save_employment_status_from_form(professional, form, request):
    if professional.__class__.__name__ not in EMPLOYMENT_STATUS_EDIT_MODELS:
        return
    if "employment_status" not in form.fields or "employment_status" not in form.cleaned_data:
        return
    if "employment_status" not in form.changed_data:
        return

    employment_status = form.cleaned_data.get("employment_status") or ""
    content_type = ContentType.objects.get_for_model(professional)
    employment = _current_employment_record_for_professional(professional)
    old_status = employment.employment_status if employment else ""
    if employment is None:
        employment = EmploymentRecord(
            content_type=content_type,
            object_id=professional.pk,
            is_current=True,
            source_type="records_hub_edit",
        )
    employment.employment_status = employment_status
    employment.save()
    AuditLog.objects.create(
        actor=request.user if request.user.is_authenticated else None,
        action="EMPLOYMENT_STATUS_UPDATED",
        entity_type=professional.__class__.__name__,
        entity_id=str(professional.pk),
        old_values_json={"employment_status": old_status},
        new_values_json={"employment_status": employment_status},
        **_request_audit_metadata(request),
    )


def _professional_identifiers(professional):
    """Return the stable identifiers used by live licence rows.

    Names are deliberately excluded.  A receipt must never be copied to a
    licence row merely because two people have similar names.
    """
    identifiers = set()
    for field_name in ("registration_no", "registration_number", "community_id"):
        value = str(getattr(professional, field_name, "") or "").strip()
        if value:
            identifiers.add(value)
    return identifiers


def _current_practicing_record_for_professional(professional):
    """Find the one current licence row for an explicitly selected person.

    This is intentionally limited to an exact professional model and an exact
    registration/practitioner identifier.  When an older full-licence row is
    being promoted to ATP, it is the appropriate current row to receive the
    staff-captured payment details.
    """
    identifiers = _professional_identifiers(professional)
    if not identifiers:
        return None

    query = Q()
    for identifier in identifiers:
        query |= Q(registration_no__iexact=identifier) | Q(practitioner_number__iexact=identifier)
    records = list(
        PracticingLicenseRecord.objects.filter(
            target_model=professional._meta.model_name,
        ).filter(query)
    )
    if not records:
        return None

    lifecycle_rank = {
        "practicing_license": 4,
        "full_approved": 3,
        "full": 2,
        "provisional": 1,
    }
    return max(
        records,
        key=lambda record: (
            lifecycle_rank.get(record.record_type, 0),
            record.record_year or 0,
            record.issued_date or date.min,
            record.payment_date or date.min,
            record.pk,
        ),
    )


def _receipt_payment_values(receipt):
    payment_date = receipt.receipt_date.date() if receipt.receipt_date else None
    return {
        "reference_number": receipt.official_receipt_no or receipt.receipt_number,
        "payment_date": payment_date,
        "amount": receipt.amount,
        "payment_method": receipt.payment_method or "",
    }


def _sync_captured_receipt_to_practicing_record(receipt, professional, request):
    """Copy a staff-captured ATP receipt to its matched live licence record.

    The capture form identifies the professional directly.  We only sync an
    exact record match, retain an evidence snapshot in the row, and create a
    separate audit event.  This keeps the tracker and edit form aligned while
    preserving the receipt as the authoritative payment evidence.
    """
    record = _current_practicing_record_for_professional(professional)
    if record is None:
        return None

    old_values = _operational_record_snapshot(record)
    changed_fields = []
    for field_name, value in _receipt_payment_values(receipt).items():
        if getattr(record, field_name) != value:
            setattr(record, field_name, value)
            changed_fields.append(field_name)

    raw_payload = dict(record.raw_payload) if isinstance(record.raw_payload, dict) else {}
    receipt_snapshot = {
        "receipt_id": receipt.pk,
        "official_receipt_no": receipt.official_receipt_no or receipt.receipt_number,
        "atp_number": receipt.atp_number,
        "amount": str(receipt.amount),
        "payment_date": receipt.receipt_date.date().isoformat() if receipt.receipt_date else "",
        "payment_method": receipt.payment_method,
        "receipt_evidence": receipt.receipt_image.name if receipt.receipt_image else "",
        "receipt_status": receipt.status,
    }
    if raw_payload.get("_captured_atp_receipt") != receipt_snapshot:
        raw_payload["_captured_atp_receipt"] = receipt_snapshot
        record.raw_payload = raw_payload
        changed_fields.append("raw_payload")

    if not changed_fields:
        return record

    record.save(update_fields=changed_fields)
    new_values = _operational_record_snapshot(record)
    AuditLog.objects.create(
        actor=request.user if request.user.is_authenticated else None,
        action="PRACTICING_LICENCE_RECEIPT_SYNCED",
        entity_type="PracticingLicenseRecord",
        entity_id=str(record.pk),
        old_values_json={field: old_values.get(field) for field in changed_fields},
        new_values_json={field: new_values.get(field) for field in changed_fields},
        **_request_audit_metadata(request),
    )
    _mark_reports_stale_for_record_change(
        PracticingLicenseRecord,
        "practicinglicenserecord",
        record,
        "payment receipt sync",
    )
    return record


def _receipts_for_practicing_record(record):
    """Return only receipts with an exact payment reference or identifier."""
    query = Q()
    reference = str(record.reference_number or "").strip()
    if reference:
        query |= Q(official_receipt_no__iexact=reference) | Q(receipt_number__iexact=reference)
    for identifier in {str(record.registration_no or "").strip(), str(record.practitioner_number or "").strip()} - {""}:
        query |= Q(practitioner_number__iexact=identifier)
    if not query:
        return Receipt.objects.none()

    receipts = Receipt.objects.filter(query).order_by("-receipt_date", "-transaction_date")
    target_model = (record.target_model or "").lower()
    if target_model in MEDICAL_IMPORT_TARGET_MODELS:
        receipts = receipts.filter(
            Q(application__form_code__in=MEDICAL_BOARD_FORM_CODES)
            | Q(payer_content_type__model__in={"medicaldoctor", "communityhealthworker"})
        )
    elif target_model in NURSING_IMPORT_TARGET_MODELS:
        receipts = receipts.filter(
            Q(application__form_code__istartswith="NC")
            | Q(application__form_code__istartswith="G")
            | Q(payer_content_type__model__in=NURSING_IMPORT_TARGET_MODELS)
        )
    return receipts.distinct()


def _hydrate_practicing_record_payment_fields(form, record, receipts):
    """Show a historical receipt in edit mode without silently changing data."""
    receipt = receipts.first()
    if receipt is None:
        return None
    for field_name, value in _receipt_payment_values(receipt).items():
        if field_name in form.fields and not getattr(record, field_name):
            form.initial[field_name] = value
            existing_help = form.fields[field_name].help_text or ""
            form.fields[field_name].help_text = (
                "Loaded from the linked ATP receipt. Save this record to retain it."
                if not existing_help else f"{existing_help} Loaded from the linked ATP receipt."
            )
    return receipt


def _save_supporting_documents_from_form(obj, form, request):
    """Persist multi-file scan uploads against a profile or licence record."""
    if not (
        _is_professional_model(obj.__class__)
        or obj.__class__.__name__ == "PracticingLicenseRecord"
    ):
        return []
    uploads = form.cleaned_data.get("supporting_documents", [])
    if not uploads:
        return []
    content_type = ContentType.objects.get_for_model(obj)
    documents = [
        ProfessionalDocument.objects.create(
            content_type=content_type,
            object_id=obj.pk,
            document_type=None,
            document_label=(
                "Licence record ID / supporting document"
                if obj.__class__.__name__ == "PracticingLicenseRecord"
                else "Supporting document"
            ),
            file=uploaded,
            is_attached=True,
        )
        for uploaded in uploads
    ]
    AuditLog.objects.create(
        actor=request.user if request.user.is_authenticated else None,
        action="PROFESSIONAL_DOCUMENTS_ATTACHED",
        entity_type=obj.__class__.__name__,
        entity_id=str(obj.pk),
        new_values_json={"document_count": len(documents), "files": [doc.file.name for doc in documents]},
        **_request_audit_metadata(request),
    )
    return documents


def _is_professional_model(model):
    return model.__name__ in PROFESSIONAL_MODEL_NAMES


def _list_fields_for_model(model):
    if model.__name__ == "PracticingLicenseRecord":
        return [
            "platform_id",
            "full_name",
            "registration_no",
            "practitioner_number",
            "record_type",
            "target_model",
            "record_year",
            "category",
            "source_sheet_name",
        ]
    if _is_professional_model(model):
        return [
            "platform_id",
            "first_name",
            "last_name",
            "registration_no",
            "registration_number",
            "applicant_type",
            "gender",
            "is_active",
        ]
    return [field.name for field in model._meta.fields[:8]]


def _canonical_model_slug(model_slug, model):
    if model.__name__ == "HealthStudent":
        return "graduand"
    return model_slug


def _model_label(model_slug, model, *, plural=False):
    if model_slug == MEDICAL_SPECIALIST_SLUG:
        return "Medical Specialists" if plural else "Medical Specialist"
    return (model._meta.verbose_name_plural if plural else model._meta.verbose_name).title()


def _specialist_record_filter():
    query = Q()
    for keyword in SPECIALIST_KEYWORDS:
        query |= Q(qualification_name__icontains=keyword)
        query |= Q(category__icontains=keyword)
        query |= Q(source_sheet_name__icontains=keyword)
    return query


def _specialist_profile_filter():
    query = Q(specialty__in=SPECIALIST_VALUES)
    for keyword in SPECIALIST_KEYWORDS:
        query |= Q(specialty__icontains=keyword)
    for label in GENERIC_SPECIALTY_LABELS:
        if label:
            query &= ~Q(specialty__iexact=label)
    specialist_registration_numbers = PracticingLicenseRecord.objects.filter(
        batch__source_kind="medical_board_workbook",
        target_model="medicaldoctor",
    ).filter(_specialist_record_filter()).exclude(registration_no="").values("registration_no")
    return query | Q(registration_no__in=Subquery(specialist_registration_numbers))


def _scope_specialist_queryset(queryset):
    return queryset.filter(_specialist_profile_filter()).distinct()


def _scope_document_type_queryset(queryset, scope):
    if scope not in {"medical", "nursing"}:
        return queryset
    medical_filter = (
        Q(description__icontains="Medical Board")
        | Q(name__icontains="Medical Board")
        | Q(documentrequirement__pathway__regulatory_body__name__icontains="Medical Board")
        | Q(documentrequirement__pathway__regulatory_body__code__icontains="medical")
    )
    nursing_filter = (
        Q(description__icontains="Nursing Council")
        | Q(name__icontains="Nursing Council")
        | Q(documentrequirement__pathway__regulatory_body__name__icontains="Nursing Council")
        | Q(documentrequirement__pathway__regulatory_body__code__icontains="nursing")
    )
    if scope == "medical":
        return queryset.filter(medical_filter).exclude(nursing_filter).distinct()
    return queryset.filter(nursing_filter).exclude(medical_filter).distinct()


def _scope_practicing_license_queryset(queryset, scope):
    if scope == "medical":
        return queryset.filter(
            Q(target_model__in={"medicaldoctor", "communityhealthworker"})
            | Q(batch__source_kind="medical_board_workbook", target_model__in=MEDICAL_IMPORT_TARGET_MODELS)
        )
    if scope == "nursing":
        return queryset.filter(
            target_model__in=NURSING_IMPORT_TARGET_MODELS,
        ).exclude(batch__source_kind="medical_board_workbook")
    return queryset


def _records_scope_for_user(user):
    if not user.is_authenticated:
        return ""
    if getattr(user, "role", "") == "admin":
        return "all"
    if is_medical_board_staff(user):
        return "medical"
    if is_nursing_council_staff(user):
        return "nursing"
    if is_data_quality_reviewer(user):
        return "all"
    return ""


def _record_hub_title(scope):
    if scope == "medical":
        return "Medical Board Records Hub"
    if scope == "nursing":
        return "Nursing Council Records Hub"
    return "All Records Hub"


def _medical_records_hub_context(user):
    medical_applications = scoped_record_queryset(Application, user, "application").filter(form_code__in=MEDICAL_BOARD_FORM_CODES)
    medical_license_records = active_import_record_queryset(
        scoped_record_queryset(PracticingLicenseRecord, user, "practicinglicenserecord").filter(
            target_model__in=MEDICAL_IMPORT_TARGET_MODELS,
        ),
        scope="medical",
    )
    active_doctors = active_professional_count(MedicalDoctor, scope="medical")
    active_chws = active_professional_count(CommunityHealthWorker, scope="medical")
    active_conditions = RegulatoryDecisionRecord.objects.filter(
        office_scope="medical",
        status="final",
    ).exclude(conditions="").filter(
        Q(expiry_date__isnull=True) | Q(expiry_date__gte=date.today())
    )
    panels = [
        {
            "label": "Public Medical Register",
            "count": active_doctors + active_chws,
            "detail": "Archive-aware doctors, specialists and CHWs available for public-safe verification.",
            "icon": "fas fa-search",
            "href": reverse("public_medical_board_register_search_root"),
            "theme": "primary",
        },
        {
            "label": "Doctors / Specialists",
            "count": active_doctors,
            "detail": "Active Medical Board profiles excluding archived old, lapsed, retired, and deceased records.",
            "icon": "fas fa-user-doctor",
            "href": reverse("record_list", args=["medicaldoctor"]),
            "theme": "danger",
        },
        {
            "label": "Community Health Workers",
            "count": active_chws,
            "detail": "Active CHW register profiles under Medical Board scope.",
            "icon": "fas fa-user-friends",
            "href": reverse("record_list", args=["communityhealthworker"]),
            "theme": "success",
        },
        {
            "label": "Practising Certificates",
            "count": medical_license_records.filter(record_type="practicing_license").count(),
            "detail": "Imported practising licence and authority-to-practise rows.",
            "icon": "fas fa-id-card",
            "href": reverse("record_list", args=["practicinglicenserecord"]),
            "theme": "info",
        },
        {
            "label": "CPD / CME Evidence",
            "count": scoped_record_queryset(CPDRecord, user, "cpdrecord").count(),
            "detail": "Professional development evidence linked to practitioner records.",
            "icon": "fas fa-graduation-cap",
            "href": reverse("record_list", args=["cpdrecord"]),
            "theme": "secondary",
        },
        {
            "label": "Active Conditions",
            "count": active_conditions.count(),
            "detail": "Final Medical Board decisions with current conditions.",
            "icon": "fas fa-scale-balanced",
            "href": reverse("regulatory_decision_list") + "?office=medical",
            "theme": "warning" if active_conditions.exists() else "success",
        },
    ]
    actions = [
        {"label": "Verify Public Register", "href": reverse("public_medical_board_register_search_root"), "icon": "fas fa-search"},
        {"label": "Medical Board Forms", "href": reverse("medical_board_register"), "icon": "fas fa-file-medical"},
        {"label": "Medical Map", "href": reverse("workforce_map") + "?office=medical", "icon": "fas fa-map-location-dot"},
        {"label": "ICMS Fitness to Practise", "href": reverse("complaint_case_list") + "?office=medical", "icon": "fas fa-scale-balanced"},
        {"label": "Registry Archives", "href": reverse("registry_archive"), "icon": "fas fa-box-archive"},
    ]
    return {
        "medical_records_panels": panels,
        "medical_records_actions": actions,
        "medical_records_pending_applications": medical_applications.filter(status="pending").count(),
        "medical_records_facility_count": scoped_record_queryset(Facility, user, "facility").count(),
        "medical_records_training_count": scoped_record_queryset(TrainingInstitution, user, "traininginstitution").count(),
    }


def _nursing_records_hub_context(user):
    nursing_applications = scoped_record_queryset(Application, user, "application").exclude(form_code__in=MEDICAL_BOARD_FORM_CODES)
    nursing_license_records = active_import_record_queryset(
        scoped_record_queryset(PracticingLicenseRecord, user, "practicinglicenserecord").filter(
            target_model__in=NURSING_IMPORT_TARGET_MODELS,
        ),
        scope="nursing",
    )
    active_nurses = active_professional_count(NursingProfessional, scope="nursing")
    active_midwives = active_professional_count(Midwife, scope="nursing")
    active_nurse_aides = active_professional_count(NurseAide, scope="nursing")
    active_graduands = active_professional_count(HealthStudent, scope="nursing")
    reference_breakdown = build_reference_breakdown()
    active_conditions = RegulatoryDecisionRecord.objects.filter(
        office_scope="nursing",
        status="final",
    ).exclude(conditions="").filter(
        Q(expiry_date__isnull=True) | Q(expiry_date__gte=date.today())
    )
    panels = [
        {
            "label": "Public Nursing Register",
            "count": active_nurses + active_midwives + active_nurse_aides,
            "detail": "Archive-aware public-safe verification for nurses, midwives and nurse aides.",
            "icon": "fas fa-search",
            "href": reverse("public_nursing_register_search_root"),
            "theme": "primary",
        },
        {
            "label": "Registered Nurses",
            "count": active_nurses,
            "detail": "Active NursingProfessional records excluding archived old, lapsed, retired, and deceased records.",
            "icon": "fas fa-user-nurse",
            "href": reverse("record_list", args=["nursingprofessional"]),
            "theme": "success",
        },
        {
            "label": "Midwives",
            "count": active_midwives,
            "detail": "Active midwifery professional register records.",
            "icon": "fas fa-baby",
            "href": reverse("record_list", args=["midwife"]),
            "theme": "info",
        },
        {
            "label": "Nurse Aides",
            "count": active_nurse_aides,
            "detail": "Active nurse aide register profiles under Nursing Council scope.",
            "icon": "fas fa-user-friends",
            "href": reverse("record_list", args=["nurseaide"]),
            "theme": "secondary",
        },
        {
            "label": "Graduands / Provisional",
            "count": active_graduands,
            "detail": "Active graduands moving into provisional licence pathways.",
            "icon": "fas fa-graduation-cap",
            "href": reverse("record_list", args=["graduand"]),
            "theme": "warning",
        },
        {
            "label": "ATP / Practising Records",
            "count": nursing_license_records.filter(record_type="practicing_license").count(),
            "detail": "Imported ATP and practising authority rows.",
            "icon": "fas fa-id-card",
            "href": reverse("record_list", args=["practicinglicenserecord"]),
            "theme": "primary",
        },
        {
            "label": "CPD Evidence",
            "count": scoped_record_queryset(CPDRecord, user, "cpdrecord").count(),
            "detail": "Professional development evidence linked to Nursing Council profiles.",
            "icon": "fas fa-book-medical",
            "href": reverse("record_list", args=["cpdrecord"]),
            "theme": "success",
        },
        {
            "label": "Active Conditions",
            "count": active_conditions.count(),
            "detail": "Final Nursing Council decisions with current conditions.",
            "icon": "fas fa-scale-balanced",
            "href": reverse("regulatory_decision_list") + "?office=nursing",
            "theme": "warning" if active_conditions.exists() else "success",
        },
    ]
    actions = [
        {"label": "Verify Public Register", "href": reverse("public_nursing_register_search_root"), "icon": "fas fa-search"},
        {"label": "Nursing Council Forms", "href": reverse("nursing_forms_portal"), "icon": "fas fa-file-signature"},
        {"label": "Nursing Map", "href": reverse("workforce_map") + "?office=nursing", "icon": "fas fa-map-location-dot"},
        {"label": "ICMS Fitness to Practise", "href": reverse("complaint_case_list") + "?office=nursing", "icon": "fas fa-scale-balanced"},
        {"label": "Registry Archives", "href": reverse("registry_archive"), "icon": "fas fa-box-archive"},
    ]
    return {
        "nursing_records_panels": panels,
        "nursing_records_actions": actions,
        "nursing_records_pending_applications": nursing_applications.filter(status="pending").count(),
        "nursing_records_school_count": reference_breakdown.get("png_nursing_school_count", 0),
        "nursing_records_facility_count": scoped_record_queryset(Facility, user, "facility").count(),
    }


def _model_allowed_for_scope(model_slug, model, scope):
    if scope in {"", "all"}:
        return bool(scope)
    slug = _canonical_model_slug(model_slug, model)
    if scope == "medical":
        return slug not in NURSING_COUNCIL_RECORD_SLUGS
    if scope == "nursing":
        return slug not in MEDICAL_BOARD_RECORD_SLUGS
    return False


def _model_visible_for_scope(model_slug, model, scope):
    if not _model_allowed_for_scope(model_slug, model, scope):
        return False
    slug = _canonical_model_slug(model_slug, model)
    if scope == "medical":
        return slug in MEDICAL_RECORD_HUB_SLUGS
    if scope == "nursing":
        return slug in NURSING_RECORD_HUB_SLUGS
    if scope == "all":
        return slug not in INTERNAL_RECORD_SLUGS or model_slug == "user"
    return False


def resolve_accessible_model(model_slug, user):
    model = resolve_model(model_slug)
    scope = _records_scope_for_user(user)
    if not _model_visible_for_scope(model_slug, model, scope):
        raise Http404("Unknown model.")
    return model


def _content_type_models_for_scope(scope):
    if scope == "medical":
        return MEDICAL_BOARD_RECORD_SLUGS
    if scope == "nursing":
        return NURSING_COUNCIL_RECORD_SLUGS
    return None


def _scope_application_queryset(queryset, scope):
    if scope == "medical":
        return queryset.filter(form_code__in=MEDICAL_BOARD_FORM_CODES)
    if scope == "nursing":
        return queryset.exclude(form_code__in=MEDICAL_BOARD_FORM_CODES)
    return queryset


def _medical_receipt_filter():
    unlinked = Q(application__isnull=True)
    medical_payer = Q(
        payer_content_type__app_label="workforce",
        payer_content_type__model__in=MEDICAL_BOARD_PROFESSIONAL_MODELS,
    )
    return (
        Q(application__form_code__in=MEDICAL_BOARD_FORM_CODES)
        | medical_payer
        | (unlinked & Q(user__role__in=MEDICAL_RECEIPT_ROLES))
        | (unlinked & Q(user__department__icontains="medical"))
    )


def _nursing_receipt_filter():
    unlinked = Q(application__isnull=True)
    linked_nursing = Q(application__isnull=False) & ~Q(application__form_code__in=MEDICAL_BOARD_FORM_CODES)
    return (
        linked_nursing
        | (unlinked & Q(user__isnull=True))
        | (unlinked & Q(user__role__in=NURSING_RECEIPT_ROLES))
        | (unlinked & Q(user__department__icontains="nursing"))
        | (unlinked & Q(user__department__icontains="nurse"))
    )


def _scope_receipt_queryset(queryset, user, scope):
    current_user_receipts = Q(application__isnull=True, user=user)
    if scope == "medical":
        return queryset.filter(_medical_receipt_filter() | current_user_receipts)
    if scope == "nursing":
        return queryset.filter(_nursing_receipt_filter() | current_user_receipts)
    return queryset


def _scope_user_queryset(queryset, user, scope):
    current_user = Q(pk=user.pk)
    if scope == "medical":
        return queryset.filter(
            Q(role__in=MEDICAL_RECEIPT_ROLES)
            | Q(department__icontains="medical")
            | current_user
        )
    if scope == "nursing":
        return queryset.filter(
            Q(role__in=NURSING_RECEIPT_ROLES)
            | Q(department__icontains="nursing")
            | Q(department__icontains="nurse")
            | current_user
        )
    return queryset


def _scope_form_code_choices(form, scope):
    form_code_field = form.fields.get("form_code")
    if not form_code_field or scope not in {"medical", "nursing"}:
        return

    choices = []
    for value, label in form_code_field.choices:
        code = str(value or "").upper()
        if not code:
            choices.append((value, label))
        elif scope == "medical" and code in MEDICAL_BOARD_FORM_CODES:
            choices.append((value, label))
        elif scope == "nursing" and code not in MEDICAL_BOARD_FORM_CODES:
            choices.append((value, label))
    form_code_field.choices = choices


def _scope_content_type_queryset(queryset, scope):
    content_type_models = _content_type_models_for_scope(scope)
    if content_type_models is None:
        return queryset
    return queryset.filter(content_type__model__in=content_type_models)


def _ensure_model_cadres(model_name):
    for name, category in DEFAULT_CADRES.get(model_name, ()):
        Cadre.objects.get_or_create(
            name=name,
            defaults={"category": category, "description": f"{name} records"},
        )


def _scope_cadre_choices(form, model):
    cadre_field = form.fields.get("cadre")
    categories = MODEL_CADRE_CATEGORIES.get(model.__name__)
    if not cadre_field or not categories:
        return
    _ensure_model_cadres(model.__name__)
    cadre_field.queryset = Cadre.objects.filter(category__in=categories).order_by("name")


def _scope_specialty_choices(form, model):
    if model.__name__ != "MedicalDoctor" or "specialty" not in form.fields:
        return
    field = form.fields["specialty"]
    choices = [("", "---------")] + list(MEDICAL_BOARD_SPECIALIST_CHOICES)
    choice_values = {str(value) for value, _label in choices}
    current_value = str(getattr(form.instance, "specialty", "") or form.initial.get("specialty", "") or "")
    if current_value and current_value not in choice_values:
        choices.append((current_value, f"{current_value} (current value)"))
    field.choices = choices
    field.widget = forms.Select(choices=choices, attrs=field.widget.attrs)
    field.required = False
    field.label = "Specialty"


def _scope_practicing_license_form(form, model, scope):
    if model.__name__ != "PracticingLicenseRecord":
        return
    batch_field = form.fields.get("batch")
    current_batch_id = getattr(getattr(form, "instance", None), "batch_id", None)
    if batch_field and scope == "medical":
        batch_queryset = batch_field.queryset.filter(source_kind="medical_board_workbook")
        if current_batch_id:
            batch_queryset = batch_queryset | batch_field.queryset.filter(pk=current_batch_id)
        batch_field.queryset = batch_queryset.distinct()
    elif batch_field and scope == "nursing":
        batch_queryset = batch_field.queryset.exclude(source_kind="medical_board_workbook")
        if current_batch_id:
            batch_queryset = batch_queryset | batch_field.queryset.filter(pk=current_batch_id)
        batch_field.queryset = batch_queryset.distinct()

    target_model_field = form.fields.get("target_model")
    if not target_model_field or scope not in {"medical", "nursing"}:
        return
    allowed_targets = MEDICAL_IMPORT_TARGET_MODELS if scope == "medical" else NURSING_IMPORT_TARGET_MODELS
    target_model_field.choices = [
        (value, label)
        for value, label in target_model_field.choices
        if not value or value in allowed_targets
    ]


def scoped_record_queryset(model, user, model_slug=None):
    scope = _records_scope_for_user(user)
    queryset = model.objects.all()

    if model_slug == MEDICAL_SPECIALIST_SLUG:
        queryset = _scope_specialist_queryset(queryset)
    if model.__name__ == "Application":
        return _scope_application_queryset(queryset, scope)
    if model.__name__ == "Receipt":
        return _scope_receipt_queryset(queryset, user, scope)
    if model.__name__ == "DocumentType":
        return _scope_document_type_queryset(queryset, scope)
    if model.__name__ == "PracticingLicenseRecord":
        return _scope_practicing_license_queryset(queryset, scope)
    if model.__name__ in DOMAIN_SCOPED_CONTENT_MODELS and any(
        field.name == "content_type" for field in model._meta.fields
    ):
        return _scope_content_type_queryset(queryset, scope)
    return queryset


def _records_hub_count(model, user, model_slug, scope):
    queryset = scoped_record_queryset(model, user, model_slug)
    if _is_professional_model(model):
        return active_professional_count(model, scope=scope)
    if model.__name__ == "PracticingLicenseRecord":
        return active_import_record_queryset(queryset, scope=scope).count()
    return queryset.count()


def _scope_record_form(form, user):
    for field in form.fields.values():
        queryset = getattr(field, "queryset", None)
        if queryset is not None and queryset.model is TrainingInstitution:
            current_id = getattr(getattr(form, "instance", None), "institution_id", None)
            field.queryset = queryset.filter(Q(is_active=True) | Q(pk=current_id))
    scope = _records_scope_for_user(user)
    model = getattr(getattr(form, "_meta", None), "model", None)
    _scope_form_code_choices(form, scope)
    if model:
        _scope_cadre_choices(form, model)
        _scope_specialty_choices(form, model)
        _scope_practicing_license_form(form, model, scope)

    user_field = form.fields.get("user")
    if user_field:
        user_field.queryset = _scope_user_queryset(user_field.queryset, user, scope)

    application_field = form.fields.get("application")
    if application_field:
        application_field.queryset = _scope_application_queryset(application_field.queryset, scope)

    content_type_field = form.fields.get("content_type")
    content_type_models = _content_type_models_for_scope(scope)
    if content_type_field and content_type_models is not None:
        content_type_field.queryset = content_type_field.queryset.filter(model__in=content_type_models)
    payer_content_type_field = form.fields.get("payer_content_type")
    if payer_content_type_field and content_type_models is not None:
        payer_content_type_field.queryset = payer_content_type_field.queryset.filter(model__in=content_type_models)
    return form


def apply_search(queryset, model, search_term):
    if not search_term:
        return queryset

    if model.__name__ == "PracticingLicenseRecord":
        return _apply_practicing_license_search(queryset, search_term)

    search_fields = [
        field.name
        for field in model._meta.fields
        if field.get_internal_type() in {"CharField", "TextField", "EmailField", "SlugField"}
    ]
    if not search_fields:
        return queryset

    filters = Q()
    for field_name in search_fields:
        filters |= Q(**{f"{field_name}__icontains": search_term})
    return queryset.filter(filters)


def _apply_practicing_license_search(queryset, search_term):
    terms = [term for term in str(search_term or "").replace(",", " ").split() if term]
    if not terms:
        return queryset

    searchable_fields = [
        "platform_id",
        "full_name",
        "first_name",
        "last_name",
        "registration_no",
        "practitioner_number",
        "source_sheet_name",
        "qualification_name",
        "category",
        "institution_name",
        "workplace_address",
        "province",
        "reference_number",
    ]
    query = Q()
    for field_name in searchable_fields:
        query |= Q(**{f"{field_name}__icontains": search_term})

    # Name searches often arrive as "first middle last" while legacy imports
    # may store only some parts or arrange them differently. Require every
    # typed word to be present somewhere on the licence row.
    token_query = Q()
    for term in terms:
        per_term = Q()
        for field_name in searchable_fields:
            per_term |= Q(**{f"{field_name}__icontains": term})
        token_query &= per_term
    query |= token_query

    professional_models = [
        (NursingProfessional, "nursingprofessional"),
        (Midwife, "midwife"),
        (NurseAide, "nurseaide"),
        (HealthStudent, "healthstudent"),
        (MedicalDoctor, "medicaldoctor"),
        (CommunityHealthWorker, "communityhealthworker"),
    ]
    for professional_model, target_model in professional_models:
        matches = apply_search(professional_model.objects.all(), professional_model, search_term)
        registration_numbers = matches.exclude(registration_no__isnull=True).exclude(registration_no="").values("registration_no")
        query |= Q(target_model=target_model, registration_no__in=Subquery(registration_numbers))

    return queryset.filter(query).distinct()


def _can_access_records(user):
    if not user.is_authenticated:
        return False
    if user.role in {"admin", "registrar"}:
        return True
    if user.role == "reviewer":
        return is_data_quality_reviewer(user)
    return False


def _can_create_records(user):
    return _can_access_records(user)


def _can_update_records(user):
    return _can_access_records(user)


def _can_delete_records(user, model_slug=None, model=None):
    if _is_system_admin(user):
        return True
    if not getattr(user, "is_authenticated", False) or getattr(user, "role", "") != "registrar":
        return False
    if model is None:
        return False
    scope = _records_scope_for_user(user)
    if model.__name__ == "PracticingLicenseRecord":
        slug = _canonical_model_slug(model_slug, model)
        if scope == "nursing":
            return slug in NURSING_RECORD_HUB_SLUGS
        if scope == "medical":
            return slug in MEDICAL_RECORD_HUB_SLUGS
    if scope == "nursing":
        return _canonical_model_slug(model_slug, model) in NURSING_COUNCIL_RECORD_SLUGS and _is_professional_model(model)
    if scope == "medical":
        return _canonical_model_slug(model_slug, model) in MEDICAL_BOARD_RECORD_SLUGS and _is_professional_model(model)
    return False


def _record_page_url(request, page_number, per_page):
    query = request.GET.copy()
    query["page"] = page_number
    query["per_page"] = per_page
    encoded = query.urlencode()
    return f"?{encoded}" if encoded else "?"


def _record_pagination_context(request, page_obj, per_page):
    return {
        "per_page": per_page,
        "page_size_options": RECORD_PAGE_SIZE_OPTIONS,
        "first_page_url": _record_page_url(request, 1, per_page),
        "previous_page_url": _record_page_url(request, page_obj.previous_page_number(), per_page) if page_obj.has_previous() else "",
        "next_page_url": _record_page_url(request, page_obj.next_page_number(), per_page) if page_obj.has_next() else "",
        "last_page_url": _record_page_url(request, page_obj.paginator.num_pages or 1, per_page),
    }


def _is_system_admin(user):
    return (
        user.is_authenticated
        and user.role == "admin"
        and user.is_superuser
    )


class RecordsHomeView(TemplateView):
    template_name = "records/index.html"

    def dispatch(self, request, *args, **kwargs):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scope = _records_scope_for_user(self.request.user)
        context.update(archive_context_for_request(self.request, scope=scope, limit=12))
        models = []
        seen_models = set()
        for slug, model in MODEL_REGISTRY.items():
            if model in seen_models and slug != MEDICAL_SPECIALIST_SLUG:
                continue
            if model.__name__ == "HealthStudent":
                slug = "graduand"
            if not _model_visible_for_scope(slug, model, scope):
                continue
            models.append({
                "slug": slug,
                "label": _model_label(slug, model, plural=True),
                "count": _records_hub_count(model, self.request.user, slug, scope),
            })
            if slug != MEDICAL_SPECIALIST_SLUG:
                seen_models.add(model)
        context["models"] = models
        context["records_hub_title"] = _record_hub_title(scope)
        context["can_create_records"] = _can_create_records(self.request.user)
        context["can_delete_records"] = _can_delete_records(self.request.user)
        if scope == "medical":
            context.update(_medical_records_hub_context(self.request.user))
        if scope == "nursing":
            context.update(_nursing_records_hub_context(self.request.user))
        return context


class RegistryArchiveView(TemplateView):
    template_name = "records/archive.html"

    def dispatch(self, request, *args, **kwargs):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scope = _records_scope_for_user(self.request.user)
        context.update(archive_context_for_request(self.request, scope=scope, limit=200))
        context["records_hub_title"] = _record_hub_title(scope)
        return context


class PopulationGuideView(TemplateView):
    template_name = "records/population_guide.html"

    def dispatch(self, request, *args, **kwargs):
        if not _is_system_admin(request.user):
            return HttpResponseForbidden("Population Guide is restricted to the System Admin.")
        return super().dispatch(request, *args, **kwargs)


class RecordListView(View):
    template_name = "records/list.html"

    def get(self, request, model_slug):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        search_term = request.GET.get("q", "").strip()
        queryset = apply_search(scoped_record_queryset(model, request.user, model_slug).order_by("-id"), model, search_term)
        try:
            per_page = int(request.GET.get("per_page", RECORD_PAGE_SIZE_OPTIONS[0]))
        except (TypeError, ValueError):
            per_page = RECORD_PAGE_SIZE_OPTIONS[0]
        if per_page not in RECORD_PAGE_SIZE_OPTIONS:
            per_page = RECORD_PAGE_SIZE_OPTIONS[0]
        paginator = Paginator(queryset, per_page)
        page_obj = paginator.get_page(request.GET.get("page"))
        object_list = page_obj.object_list
        is_professional_model = _is_professional_model(model)
        media_lookup = {}
        document_lookup = {}
        if is_professional_model:
            ct = ContentType.objects.get_for_model(model)
            object_ids = [obj.pk for obj in object_list]
            for photo in ProfessionalPhoto.objects.filter(content_type=ct, object_id__in=object_ids).order_by("-is_primary", "-uploaded_at"):
                media_lookup.setdefault(photo.object_id, photo)
            for doc in ProfessionalDocument.objects.filter(content_type=ct, object_id__in=object_ids).order_by("-uploaded_at"):
                document_lookup.setdefault(doc.object_id, doc)
        return render(
            request,
            self.template_name,
            {
                "model_slug": model_slug,
                "model": model,
                "model_label": _model_label(model_slug, model),
                "model_plural_label": _model_label(model_slug, model, plural=True),
                "objects": object_list,
                "page_obj": page_obj,
                "paginator": paginator,
                "search_term": search_term,
                "is_professional_model": is_professional_model,
                "media_lookup": media_lookup,
                "document_lookup": document_lookup,
                "extra_columns": 3 if is_professional_model else 1,
                "fields": _list_fields_for_model(model),
                "datatable_ajax_url": reverse("record_list_data", args=[model_slug]),
                "can_create_records": _can_create_records(request.user),
                "can_delete_records": _can_delete_records(request.user, model_slug, model),
                **_record_pagination_context(request, page_obj, per_page),
            },
        )


def _record_cell_value(obj, field_name):
    value = getattr(obj, field_name, "")
    if value is None or value == "":
        return "-"
    if obj.__class__.__name__ == "PracticingLicenseRecord" and field_name == "record_type":
        status = _practicing_licence_lifecycle_status(obj)
        return format_html('<span class="badge badge-{}">{}</span>', status["badge"], status["label"])
    if hasattr(value, "url"):
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', value.url, value.name or "Open file")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _media_lookups_for_objects(model, objects):
    media_lookup = {}
    document_lookup = {}
    if not _is_professional_model(model):
        return media_lookup, document_lookup
    ct = ContentType.objects.get_for_model(model)
    object_ids = [obj.pk for obj in objects]
    for photo in ProfessionalPhoto.objects.filter(content_type=ct, object_id__in=object_ids).order_by("-is_primary", "-uploaded_at"):
        media_lookup.setdefault(photo.object_id, photo)
    for doc in ProfessionalDocument.objects.filter(content_type=ct, object_id__in=object_ids).order_by("-uploaded_at"):
        document_lookup.setdefault(doc.object_id, doc)
    return media_lookup, document_lookup


def _record_action_buttons(model_slug, obj, can_delete):
    buttons = [
        format_html(
            '<a href="{}" class="btn btn-info btn-sm">View</a>',
            reverse("record_detail", args=[model_slug, obj.pk]),
        ),
        format_html(
            '<a href="{}" class="btn btn-primary btn-sm">Edit</a>',
            reverse("record_update", args=[model_slug, obj.pk]),
        ),
    ]
    if can_delete:
        buttons.append(format_html(
            '<a href="{}" class="btn btn-danger btn-sm">Delete</a>',
            reverse("record_delete", args=[model_slug, obj.pk]),
        ))
    return format_html('<div class="records-crud-actions">{}</div>', mark_safe(" ".join(str(button) for button in buttons)))


class RecordListDataView(View):
    def get(self, request, model_slug):
        if not _can_access_records(request.user):
            return JsonResponse({"error": "You do not have access to records."}, status=403)

        model = resolve_accessible_model(model_slug, request.user)
        fields = _list_fields_for_model(model)
        is_professional_model = _is_professional_model(model)
        can_delete = _can_delete_records(request.user, model_slug, model)

        queryset = scoped_record_queryset(model, request.user, model_slug)
        total_count = queryset.count()
        search_term = request.GET.get("search[value]", "").strip() or request.GET.get("q", "").strip()
        queryset = apply_search(queryset, model, search_term)
        filtered_count = queryset.count()

        order_column = request.GET.get("order[0][column]", "")
        order_direction = request.GET.get("order[0][dir]", "desc")
        column_name = ""
        if order_column.isdigit():
            column_name = request.GET.get(f"columns[{order_column}][name]", "")
        if column_name in fields:
            order_field = column_name if order_direction == "asc" else f"-{column_name}"
            queryset = queryset.order_by(order_field, "-id" if order_direction == "asc" else "id")
        else:
            queryset = queryset.order_by("-id")

        try:
            start = max(int(request.GET.get("start", 0)), 0)
        except (TypeError, ValueError):
            start = 0
        try:
            length = int(request.GET.get("length", 25))
        except (TypeError, ValueError):
            length = 25
        if length < 1:
            length = 25
        length = min(length, 250)

        objects = list(queryset[start:start + length])
        media_lookup, document_lookup = _media_lookups_for_objects(model, objects)
        data = []
        for obj in objects:
            row = {}
            if is_professional_model:
                photo = media_lookup.get(obj.pk)
                if photo and photo.image:
                    row["image"] = format_html(
                        '<a href="{}" target="_blank" rel="noopener"><img src="{}" alt="Image" class="img-thumbnail records-table-thumb"></a>',
                        photo.image.url,
                        photo.image.url,
                    )
                else:
                    row["image"] = '<span class="text-muted">No image</span>'
            for field in fields:
                row[field] = _record_cell_value(obj, field)
            if is_professional_model:
                doc = document_lookup.get(obj.pk)
                if doc and doc.file:
                    row["document"] = format_html(
                        '<a href="{}" target="_blank" rel="noopener" class="btn btn-outline-info btn-sm">View</a>',
                        doc.file.url,
                    )
                else:
                    row["document"] = '<span class="text-muted">No file</span>'
            row["actions"] = _record_action_buttons(model_slug, obj, can_delete)
            data.append(row)

        try:
            draw = int(request.GET.get("draw", 0))
        except (TypeError, ValueError):
            draw = 0
        return JsonResponse({
            "draw": draw,
            "recordsTotal": total_count,
            "recordsFiltered": filtered_count,
            "data": data,
        })


class RecordDetailView(View):
    template_name = "records/detail.html"

    def get(self, request, model_slug, pk):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        scoped_queryset = scoped_record_queryset(model, request.user, model_slug)
        obj = scoped_queryset.filter(pk=pk).first()
        record_is_in_scope = obj is not None
        if obj is None:
            raise Http404(f"No {model.__name__} matches the given query.")
        media_fields = [
            field.name
            for field in model._meta.fields
            if field.get_internal_type() in {"ImageField", "FileField"}
        ]
        related_photos = []
        related_documents = []
        related_receipts = []
        medical_atp_receipt_url = ""
        atp_collection_register_url = ""
        if _is_professional_model(model) or model.__name__ == "PracticingLicenseRecord":
            ct = ContentType.objects.get_for_model(model)
            if _is_professional_model(model):
                related_photos = ProfessionalPhoto.objects.filter(content_type=ct, object_id=obj.pk).order_by("-is_primary", "-uploaded_at")
            related_documents = ProfessionalDocument.objects.filter(content_type=ct, object_id=obj.pk).order_by("-uploaded_at")
            if (
                _records_scope_for_user(request.user) == "medical"
                and model.__name__ in {"MedicalDoctor", "CommunityHealthWorker"}
            ):
                related_receipts = Receipt.objects.filter(
                    payer_content_type=ct,
                    payer_object_id=obj.pk,
                ).order_by("-transaction_date")
                if _can_update_records(request.user):
                    medical_atp_receipt_url = reverse(
                        "medical_atp_receipt_create",
                        args=[model_slug, obj.pk],
                    )
        if (
            model.__name__ == "PracticingLicenseRecord"
            and obj.record_type == "practicing_license"
            and obj.target_model in NURSING_IMPORT_TARGET_MODELS
            and is_nursing_council_staff(request.user)
        ):
            collection_entry = getattr(obj, "atp_collection_register_entry", None)
            atp_collection_register_url = (
                reverse("atp_collection_register_edit", args=[collection_entry.pk])
                if collection_entry else f"{reverse('atp_collection_register')}?record={obj.pk}"
            )
        return render(
            request,
            self.template_name,
            {
                "model_slug": model_slug,
                "model": model,
                "model_label": _model_label(model_slug, model),
                "model_plural_label": _model_label(model_slug, model, plural=True),
                "object": obj,
                "fields": [field.name for field in model._meta.fields],
                "media_fields": media_fields,
                "related_photos": related_photos,
                "related_documents": related_documents,
                "related_receipts": related_receipts,
                "medical_atp_receipt_url": medical_atp_receipt_url,
                "atp_collection_register_url": atp_collection_register_url,
                "lifecycle_status": (
                    _practicing_licence_lifecycle_status(obj)
                    if model.__name__ == "PracticingLicenseRecord"
                    else None
                ),
                "can_update_records": record_is_in_scope and _can_update_records(request.user),
                "medical_record_review": medical_record_review_context(obj),
                "can_delete_records": _can_delete_records(request.user, model_slug, model),
            },
        )


class MedicalBoardATPReceiptCreateView(View):
    """Capture an ATP payment receipt against a Medical Board practitioner."""

    template_name = "records/medical_atp_receipt_form.html"

    def _professional(self, request, model_slug, pk):
        if not _can_update_records(request.user):
            return None
        model = resolve_accessible_model(model_slug, request.user)
        if (
            _records_scope_for_user(request.user) != "medical"
            or model.__name__ not in {"MedicalDoctor", "CommunityHealthWorker"}
        ):
            raise Http404("Medical Board ATP receipt capture is not available for this record.")
        return get_object_or_404(scoped_record_queryset(model, request.user, model_slug), pk=pk)

    def _render(self, request, model_slug, professional, form):
        return render(request, self.template_name, {
            "form": form,
            "model_slug": model_slug,
            "professional": professional,
        })

    def get(self, request, model_slug, pk):
        professional = self._professional(request, model_slug, pk)
        if professional is None:
            return HttpResponseForbidden("You do not have permission to capture ATP receipts.")
        return self._render(
            request,
            model_slug,
            professional,
            MedicalBoardATPReceiptForm(practitioner=professional),
        )

    def post(self, request, model_slug, pk):
        professional = self._professional(request, model_slug, pk)
        if professional is None:
            return HttpResponseForbidden("You do not have permission to capture ATP receipts.")
        form = MedicalBoardATPReceiptForm(
            request.POST,
            request.FILES,
            practitioner=professional,
        )
        if not form.is_valid():
            return self._render(request, model_slug, professional, form)

        receipt = form.save(commit=False)
        content_type = ContentType.objects.get_for_model(professional)
        receipt.user = request.user if request.user.is_authenticated else None
        receipt.status = "pending"
        receipt.payer_content_type = content_type
        receipt.payer_object_id = professional.pk
        receipt.payer_match_confidence = "practitioner_number"
        receipt.payer_match_rule = "staff_entered_medical_atp_receipt"
        receipt.payer_match_notes = "Captured from the Medical Board professional record."
        receipt.application = Application.objects.filter(
            content_type=content_type,
            object_id=professional.pk,
            form_code__in=MEDICAL_BOARD_FORM_CODES,
        ).order_by("-submitted_date", "-pk").first()
        receipt.save()
        synced_record = _sync_captured_receipt_to_practicing_record(
            receipt,
            professional,
            request,
        )
        AuditLog.objects.create(
            actor=request.user if request.user.is_authenticated else None,
            action="MEDICAL_ATP_RECEIPT_CAPTURED",
            entity_type=professional.__class__.__name__,
            entity_id=str(professional.pk),
            new_values_json={
                "receipt_id": receipt.pk,
                "receipt_number": receipt.receipt_number,
                "official_receipt_no": receipt.official_receipt_no,
                "amount": str(receipt.amount),
                "atp_number": receipt.atp_number,
                "synced_practicing_record_id": synced_record.pk if synced_record else None,
            },
            **_request_audit_metadata(request),
        )
        _mark_reports_stale_for_record_change(Receipt, "receipt", receipt, "create")
        if synced_record:
            messages.success(
                request,
                "ATP receipt captured and its payment details are now shown on the linked licence record.",
            )
        else:
            messages.success(request, "ATP receipt captured and queued for staff verification.")
        return redirect("record_detail", model_slug=model_slug, pk=professional.pk)


class RecordCreateView(View):
    template_name = "records/form.html"

    def get(self, request, model_slug):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        form_class = build_form_class(model)
        initial = {
            key: value
            for key, value in request.GET.items()
            if key in form_class.base_fields
        }
        form = _scope_record_form(form_class(initial=initial), request.user)
        return render(request, self.template_name, {
            "form": form,
            "model_slug": model_slug,
            "model": model,
            "model_label": _model_label(model_slug, model),
            "is_create": True,
        })

    def post(self, request, model_slug):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        form = _scope_record_form(build_form_class(model)(request.POST, request.FILES), request.user)
        if form.is_valid():
            obj = form.save(commit=False)
            if model.__name__ == "Receipt" and request.user.is_authenticated and not getattr(obj, "user_id", None):
                obj.user = request.user
            if hasattr(obj, "created_by") and request.user.is_authenticated and not getattr(obj, "created_by", None):
                obj.created_by = request.user
            if hasattr(obj, "updated_by") and request.user.is_authenticated:
                obj.updated_by = request.user
            obj.save()
            _save_employment_status_from_form(obj, form, request)
            _save_supporting_documents_from_form(obj, form, request)
            sync_medical_record_review(obj, create=True, actor=request.user)
            _mark_reports_stale_for_record_change(model, model_slug, obj, "create")
            return redirect("record_detail", model_slug=model_slug, pk=obj.pk)
        return render(request, self.template_name, {
            "form": form,
            "model_slug": model_slug,
            "model": model,
            "model_label": _model_label(model_slug, model),
            "is_create": True,
        })


class RecordUpdateView(View):
    template_name = "records/form.html"

    def get(self, request, model_slug, pk):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        obj = get_object_or_404(scoped_record_queryset(model, request.user, model_slug), pk=pk)
        form = _scope_record_form(build_form_class(model)(instance=obj), request.user)
        captured_atp_receipt = None
        if model.__name__ == "PracticingLicenseRecord":
            captured_atp_receipt = _hydrate_practicing_record_payment_fields(
                form,
                obj,
                _receipts_for_practicing_record(obj),
            )
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "model_slug": model_slug,
                "model": model,
                "model_label": _model_label(model_slug, model),
                "object": obj,
                "is_create": False,
                "captured_atp_receipt": captured_atp_receipt,
            },
        )

    def post(self, request, model_slug, pk):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        obj = get_object_or_404(scoped_record_queryset(model, request.user, model_slug), pk=pk)
        old_values = _operational_record_snapshot(obj) if model.__name__ in OPERATIONAL_AUDIT_MODEL_NAMES else {}
        old_record_type = getattr(obj, "record_type", "")
        form = _scope_record_form(build_form_class(model)(request.POST, request.FILES, instance=obj), request.user)
        if form.is_valid():
            obj = form.save(commit=False)
            if hasattr(obj, "updated_by") and request.user.is_authenticated:
                obj.updated_by = request.user
            _preserve_analytics_promotion_provenance(obj, old_values)
            obj.save()
            _save_employment_status_from_form(obj, form, request)
            _save_supporting_documents_from_form(obj, form, request)
            sync_medical_record_review(obj, create=True, actor=request.user)
            if old_values:
                changed_fields = [field for field in form.changed_data if field in old_values]
                if changed_fields:
                    new_values = _operational_record_snapshot(obj)
                    old_audit_values = {field: old_values[field] for field in changed_fields}
                    new_audit_values = {field: new_values.get(field) for field in changed_fields}
                    if model.__name__ == "PracticingLicenseRecord" and "record_type" in changed_fields:
                        old_status, new_status, upgraded = _lifecycle_status_change(old_record_type, obj.record_type)
                        old_audit_values["lifecycle_status"] = old_status["label"]
                        new_audit_values["lifecycle_status"] = new_status["label"]
                        if upgraded:
                            messages.success(
                                request,
                                f"Licence status upgraded from {old_status['label']} to {new_status['label']}.",
                            )
                        else:
                            messages.success(
                                request,
                                f"Licence status updated from {old_status['label']} to {new_status['label']}.",
                            )
                    audit_metadata = _request_audit_metadata(request)
                    AuditLog.objects.create(
                        actor=request.user if request.user.is_authenticated else None,
                        action="OPERATIONAL_RECORD_UPDATED",
                        entity_type=model.__name__,
                        entity_id=str(obj.pk),
                        old_values_json=old_audit_values,
                        new_values_json=new_audit_values,
                        **audit_metadata,
                    )
            _mark_reports_stale_for_record_change(model, model_slug, obj, "update")
            return redirect("record_detail", model_slug=model_slug, pk=obj.pk)
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "model_slug": model_slug,
                "model": model,
                "model_label": _model_label(model_slug, model),
                "object": obj,
                "is_create": False,
            },
        )


class RecordDeleteView(View):
    template_name = "records/confirm_delete.html"

    def get(self, request, model_slug, pk):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        if not _can_delete_records(request.user, model_slug, model):
            return HttpResponseForbidden("You do not have permission to delete this record from the Records Hub.")
        obj = get_object_or_404(scoped_record_queryset(model, request.user, model_slug), pk=pk)
        return render(request, self.template_name, {
            "model_slug": model_slug,
            "model": model,
            "model_label": _model_label(model_slug, model),
            "object": obj,
        })

    def post(self, request, model_slug, pk):
        if not _can_access_records(request.user):
            return HttpResponseForbidden("You do not have access to records.")
        model = resolve_accessible_model(model_slug, request.user)
        if not _can_delete_records(request.user, model_slug, model):
            return HttpResponseForbidden("You do not have permission to delete this record from the Records Hub.")
        obj = get_object_or_404(scoped_record_queryset(model, request.user, model_slug), pk=pk)
        _mark_reports_stale_for_record_change(model, model_slug, obj, "delete")
        obj.delete()
        return redirect("record_list", model_slug=model_slug)
