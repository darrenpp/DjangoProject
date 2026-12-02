from django.db.models import Q
from django.urls import reverse

from apps.dashboard.access import MEDICAL_BOARD_FORM_CODES
from apps.dashboard.models import Receipt
from apps.workforce.models import Application, MissingDataReview, PracticingLicenseRecord
from apps.dashboard.review_queries import open_data_quality_reviews, receipts_for_scope


NURSING_FORM_CODES = {
    "G1",
    "G2",
    "G3",
    "G4",
    "G5",
    "G6",
    "G7",
    "NC1",
    "NC2",
    "NC3",
    "NC4",
    "NC5",
    "NC6",
    "NC7",
    "NC8",
    "NC9",
    "NC10",
    "NC11",
    "GD",
    "PG",
}

NURSING_TARGET_MODELS = {"nursingprofessional", "midwife", "nurseaide", "healthstudent"}
MEDICAL_TARGET_MODELS = {"medicaldoctor", "communityhealthworker"}
NURSING_REVIEW_TYPES = {
    "Nursing Professional",
    "Midwife",
    "Nurse Aide",
    "Graduand",
    "Health Student",
    "Practicing License Record",
}
MEDICAL_REVIEW_TYPES = {"Medical Doctor", "Community Health Worker", "Facility", "Training Institution"}


def _review_url(scope, queue="applications"):
    return f"{reverse('review_centre')}?scope={scope}&queue={queue}"


def _application_queryset(scope):
    queryset = Application.objects.all()
    if scope == "nursing":
        return queryset.filter(form_code__in=NURSING_FORM_CODES)
    if scope == "medical":
        return queryset.filter(form_code__in=MEDICAL_BOARD_FORM_CODES)
    return queryset


def _record_queryset(scope):
    queryset = PracticingLicenseRecord.objects.all()
    if scope == "nursing":
        return queryset.filter(target_model__in=NURSING_TARGET_MODELS)
    if scope == "medical":
        return queryset.filter(target_model__in=MEDICAL_TARGET_MODELS)
    return queryset


def _missing_review_queryset(scope):
    return open_data_quality_reviews(scope)


def _receipt_queryset(scope):
    queryset = Receipt.objects.select_related("application")
    if scope == "nursing":
        return queryset.filter(
            Q(application__form_code__in=NURSING_FORM_CODES)
            | (Q(application__isnull=True) & Q(user__role__in=["nurse", "nurse_aide", "graduand", "student"]))
            | (Q(application__isnull=True) & Q(user__department__icontains="nursing"))
        )
    if scope == "medical":
        return queryset.filter(
            Q(application__form_code__in=MEDICAL_BOARD_FORM_CODES)
            | (Q(application__isnull=True) & Q(user__role__in=["doctor", "chw"]))
            | (Q(application__isnull=True) & Q(user__department__icontains="medical"))
        )
    return queryset


def _tile(label, value, help_text="", href="", tone="primary"):
    return {
        "label": label,
        "value": value,
        "help": help_text,
        "href": href,
        "tone": tone,
    }


def build_scoped_kpis(user, scope=None):
    """Build operational KPIs for the current regulatory scope."""
    normalized_scope = scope if scope in {"nursing", "medical", "finance"} else "all"
    application_qs = _application_queryset(None if normalized_scope == "all" else normalized_scope)
    record_qs = _record_queryset(None if normalized_scope == "all" else normalized_scope)
    missing_qs = open_data_quality_reviews(None if normalized_scope == "all" else normalized_scope)
    receipt_qs = receipts_for_scope(None if normalized_scope == "all" else normalized_scope)

    pending_apps = application_qs.filter(status="pending")
    manual_identity = application_qs.filter(identity_verification_status="manual_review")
    pending_receipts = receipt_qs.filter(status="pending")

    title = {
        "nursing": "Nursing Council KPIs",
        "medical": "Medical Board KPIs",
        "finance": "Finance KPIs",
        "all": "Platform KPIs",
    }[normalized_scope]

    if normalized_scope == "finance":
        groups = [
            {
                "title": "Receipt Control",
                "items": [
                    _tile("Pending receipt reviews", pending_receipts.count(), "Receipts not yet completed.", reverse("financial_forecast_dashboard"), "warning"),
                    _tile("Unlinked receipts", receipt_qs.filter(payer_match_confidence="unlinked").count(), "Payments with no confirmed owner.", reverse("financial_forecast_dashboard"), "danger"),
                    _tile("Completed receipts", receipt_qs.filter(status="completed").count(), "Finance rows already cleared.", reverse("financial_forecast_dashboard"), "success"),
                ],
            }
        ]
    else:
        scope_param = normalized_scope if normalized_scope in {"nursing", "medical"} else "all"
        groups = [
            {
                "title": "Registration Workload",
                "items": [
                    _tile("Pending applications", pending_apps.count(), "Applications awaiting an approval or rejection decision. Saving a registry record does not decide an application.", _review_url(scope_param), "primary"),
                    _tile("Identity manual reviews", manual_identity.count(), "Applicants flagged by fraud and duplicate checks.", _review_url(scope_param), "danger"),
                    _tile("Pending receipt reviews", pending_receipts.count(), "Payments needing finance or registrar confirmation.", reverse("financial_forecast_dashboard"), "warning"),
                ],
            },
            {
                "title": "Registry Coverage",
                "items": [
                    _tile("ATP / practice source records", record_qs.filter(record_type="practicing_license").count(), "Source classifications; current validity and confirmed employment require independent evidence.", reverse("data_processing_visualization") + f"?scope={scope_param}", "success"),
                    _tile("Full-licence records", record_qs.filter(record_type__in=["full", "full_approved"]).count(), "Full-licence applicants and approvals.", reverse("records_home"), "info"),
                    _tile("Data-quality reviews", missing_qs.count(), "Missing or inconsistent registry fields.", reverse("data_quality_review_queue") + f"?scope={scope_param}", "secondary"),
                ],
            },
        ]
        if normalized_scope == "nursing":
            groups[0]["items"].insert(
                1,
                _tile("ATP renewals pending", pending_apps.filter(form_code="NC3").count(), "NC3 renewals waiting for registrar approval.", _review_url("nursing", "atp_applications"), "success"),
            )
        if normalized_scope == "medical":
            groups[0]["items"].insert(
                1,
                _tile("Specialist apps pending", pending_apps.filter(form_code="MBSP").count(), "Specialist applications waiting for Medical Board decision.", _review_url("medical"), "info"),
            )

    return {
        "scope": normalized_scope,
        "title": title,
        "groups": groups,
    }
