"""Audited, human-approved operation helpers for the Staff AI Assistant.

These helpers intentionally prepare only bounded drafts and summaries.  They
do not issue a licence, edit a registry row, submit a payment, send a message,
or generate an official report.  Those actions remain in the existing staff
workflows after a person has reviewed an AI action request.
"""

from __future__ import annotations

from collections import Counter

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.urls import reverse

from apps.common.models import DuplicateReviewQueue
from apps.common.record_views import scoped_record_queryset
from apps.dashboard.models import ReportFreshnessState
from apps.dashboard.regulatory_ai_agents import (
    SCOPE_ALL,
    SCOPE_MEDICAL,
    SCOPE_NURSING,
    resolve_regulatory_ai_scope,
)
from apps.workforce.models import MissingDataReview, PracticingLicenseRecord


LIFECYCLE_RECORD_TYPES = {
    "provisional",
    "full",
    "full_approved",
    "temporary",
    "practicing_license",
}
LIFECYCLE_STAGE_LABELS = {
    "provisional": "Provisional Licence",
    "full": "Full Licence",
    "full_approved": "Full Licence",
    "temporary": "Temporary Certificate",
    "practicing_license": "Authority to Practice (ATP)",
}
SCOPE_TARGET_MODELS = {
    SCOPE_NURSING: {"nursingprofessional", "midwife", "nurseaide", "healthstudent"},
    SCOPE_MEDICAL: {"medicaldoctor", "communityhealthworker", "other"},
}
SCOPE_MODEL_NAMES = {
    SCOPE_NURSING: {"nursingprofessional", "midwife", "nurseaide", "healthstudent"},
    SCOPE_MEDICAL: {"medicaldoctor", "communityhealthworker"},
}
TASK_ROUTE_OPTIONS = {
    "data_quality": {
        "label": "Data-quality review",
        "summary": "Review the governed missing-data and validation queue, then use the established Records Hub or review workflow for any correction.",
    },
    "duplicate_review": {
        "label": "Duplicate-record review",
        "summary": "Review duplicate candidates in the approved duplicate workflow. No record merge is permitted from the AI assistant.",
    },
    "registration_review": {
        "label": "Registration review",
        "summary": "Review the application, evidence, and registry record in the existing registrar workflow before any approval decision.",
    },
    "report_review": {
        "label": "Report review",
        "summary": "Review the governed metrics, freshness notes, and report draft before an authorised person generates or distributes an official output.",
    },
}
REPORT_DRAFT_OPTIONS = {
    "monthly_analytics": {
        "label": "Monthly analytics report",
        "url_name": "export_monthly_analytics_pdf",
    },
    "yearly_analytics": {
        "label": "Yearly analytics report",
        "url_name": "export_yearly_analytics_pdf",
    },
    "registered_nurses": {
        "label": "Registered nurses report",
        "url_name": "export_registered_nurses_excel",
    },
    "financial_forecast": {
        "label": "Financial forecast report",
        "url_name": "export_financial_forecast_pdf",
    },
    "minister_brief": {
        "label": "Minister briefing",
        "url_name": "export_minister_brief_docx",
    },
    "registrar_secretary_brief": {
        "label": "Registrar / Secretary briefing",
        "url_name": "export_registrar_secretary_brief_docx",
    },
}


def authorised_scope(user):
    scope = resolve_regulatory_ai_scope(user)
    return scope if scope in {SCOPE_ALL, SCOPE_NURSING, SCOPE_MEDICAL} else ""


def scope_label(scope):
    return {
        SCOPE_ALL: "All Regulatory Offices",
        SCOPE_NURSING: "Nursing Council",
        SCOPE_MEDICAL: "Medical Board",
    }.get(scope, "Restricted")


def _scoped_import_record_ids(scope):
    if scope == SCOPE_ALL:
        return PracticingLicenseRecord.objects.values("pk")
    return PracticingLicenseRecord.objects.filter(
        target_model__in=SCOPE_TARGET_MODELS.get(scope, set()),
    ).values("pk")


def _scoped_review_filter(scope):
    if scope == SCOPE_ALL:
        return Q()
    model_names = SCOPE_MODEL_NAMES.get(scope, set())
    record_type = ContentType.objects.get_for_model(PracticingLicenseRecord)
    return (
        Q(content_type__model__in=model_names)
        | Q(content_type=record_type, object_id__in=_scoped_import_record_ids(scope))
    )


def scoped_missing_data_reviews(scope):
    queryset = MissingDataReview.objects.exclude(status="resolved")
    return queryset.filter(_scoped_review_filter(scope)) if scope != SCOPE_ALL else queryset


def scoped_duplicate_reviews(scope):
    queryset = DuplicateReviewQueue.objects.all()
    if scope == SCOPE_ALL:
        return queryset
    model_names = SCOPE_MODEL_NAMES.get(scope, set())
    record_type = ContentType.objects.get_for_model(PracticingLicenseRecord)
    return queryset.filter(
        Q(content_type__model__in=model_names)
        | Q(suspected_duplicate__target_model__in=SCOPE_TARGET_MODELS.get(scope, set()))
        | Q(content_type=record_type, object_id__in=_scoped_import_record_ids(scope))
    )


def data_quality_summary_for_user(user):
    """Return aggregate-only data-quality signals for the signed-in scope."""
    scope = authorised_scope(user)
    if not scope:
        return {"status": "denied", "scope": "restricted"}

    missing_reviews = scoped_missing_data_reviews(scope)
    duplicate_reviews = scoped_duplicate_reviews(scope).filter(status="pending")
    missing_by_severity = {
        severity: missing_reviews.filter(severity=severity).count()
        for severity in ("high", "medium", "low")
    }
    top_fields = Counter()
    for fields in missing_reviews.values_list("missing_fields", flat=True)[:500]:
        for field in fields or []:
            normalized = " ".join(str(field or "").split())[:120]
            if normalized:
                top_fields[normalized] += 1

    return {
        "status": "ok",
        "scope": scope,
        "scope_label": scope_label(scope),
        "open_missing_reviews": missing_reviews.count(),
        "pending_duplicate_reviews": duplicate_reviews.count(),
        "missing_by_severity": missing_by_severity,
        "top_missing_fields": [
            {"field": field, "count": count}
            for field, count in top_fields.most_common(5)
        ],
        "redactions": ["names", "registration_numbers", "contact_details", "raw_import_payloads"],
    }


def data_quality_agent_response(user):
    summary = data_quality_summary_for_user(user)
    if summary.get("status") != "ok":
        return {
            "title": "Data Quality Access Boundary",
            "answer": "This account is not authorised to inspect the Staff AI data-quality summary.",
            "bullets": ["No review queue or registry data was retrieved."],
            "links": [],
            "sources": [],
            "_skip_live_model": True,
        }

    top_fields = summary["top_missing_fields"]
    bullets = [
        f"Open missing-data reviews: {summary['open_missing_reviews']}.",
        f"Pending duplicate-review candidates: {summary['pending_duplicate_reviews']}.",
        (
            "Severity queue: "
            f"{summary['missing_by_severity']['high']} high, "
            f"{summary['missing_by_severity']['medium']} medium, "
            f"{summary['missing_by_severity']['low']} low."
        ),
        *[
            f"{row['field']}: {row['count']} open review(s)."
            for row in top_fields
        ],
        "These are aggregate review signals only. Open the authorised review workflow before correcting, notifying, merging, or approving any record.",
    ]
    return {
        "title": "Scoped Data Quality Review",
        "answer": (
            f"The {summary['scope_label']} review queue has {summary['open_missing_reviews']} active missing-data review(s) and "
            f"{summary['pending_duplicate_reviews']} pending duplicate candidate(s)."
        ),
        "bullets": bullets[:8],
        "links": [
            ("Review Centre", "review_centre"),
            ("Duplicate Review Workflow", "duplicate_review_workflow"),
        ],
        "sources": [{
            "label": "Governed data-quality review queues",
            "detail": "Aggregate-only missing-data and duplicate-review counts within the signed-in staff scope.",
            "url": reverse("review_centre"),
        }],
        "data_quality_summary": summary,
        "action_draft": task_routing_draft("data_quality", summary["scope"]),
        "_skip_live_model": True,
    }


def lifecycle_stage_label(record_type):
    return LIFECYCLE_STAGE_LABELS.get(record_type, "Licence record")


def scoped_practicing_record_for_user(user, record_id):
    scope = authorised_scope(user)
    if not scope:
        return None
    return scoped_record_queryset(
        PracticingLicenseRecord,
        user,
        "practicinglicenserecord",
    ).filter(pk=record_id).first()


def licence_update_draft(record, proposed_record_type, scope):
    """Build a non-executable draft for a verified record and proposed stage."""
    if proposed_record_type not in LIFECYCLE_RECORD_TYPES:
        return None
    current_type = str(getattr(record, "record_type", "") or "")
    if current_type == proposed_record_type:
        return None
    return {
        "action_type": "licence_update",
        "scope": scope,
        "record_id": record.pk,
        "current_record_type": current_type,
        "current_stage": lifecycle_stage_label(current_type),
        "proposed_record_type": proposed_record_type,
        "proposed_stage": lifecycle_stage_label(proposed_record_type),
        "title": f"Review licence lifecycle update for record #{record.pk}",
        "summary": (
            f"Proposed lifecycle stage: {lifecycle_stage_label(current_type)} to "
            f"{lifecycle_stage_label(proposed_record_type)}. This draft cannot update the record."
        ),
        "review_required": True,
    }


def task_routing_draft(route, scope):
    option = TASK_ROUTE_OPTIONS.get(route, TASK_ROUTE_OPTIONS["registration_review"])
    normalized_route = route if route in TASK_ROUTE_OPTIONS else "registration_review"
    return {
        "action_type": "task_routing",
        "scope": scope,
        "route": normalized_route,
        "title": f"Route {option['label'].lower()} task",
        "summary": option["summary"],
        "review_required": True,
    }


def report_draft(report_key, scope):
    option = REPORT_DRAFT_OPTIONS.get(report_key, REPORT_DRAFT_OPTIONS["monthly_analytics"])
    normalized_key = report_key if report_key in REPORT_DRAFT_OPTIONS else "monthly_analytics"
    freshness_scopes = [scope] if scope in {SCOPE_NURSING, SCOPE_MEDICAL} else [SCOPE_ALL, SCOPE_NURSING, SCOPE_MEDICAL]
    freshness_rows = list(
        ReportFreshnessState.objects.filter(
            report_key=normalized_key,
            scope__in=freshness_scopes,
        ).order_by("scope")
    )
    freshness = [
        {
            "scope": item.scope,
            "data_version": item.data_version,
            "is_stale": item.is_stale,
            "last_generated_at": item.last_generated_at.isoformat() if item.last_generated_at else "",
        }
        for item in freshness_rows
    ]
    return {
        "action_type": "report_draft",
        "scope": scope,
        "report_key": normalized_key,
        "report_label": option["label"],
        "title": f"Prepare {option['label'].lower()}",
        "summary": (
            "Prepare a reviewable report draft from governed aggregate metrics and freshness metadata. "
            "An authorised staff member must review it before any official output is generated or distributed."
        ),
        "freshness": freshness,
        "review_required": True,
    }


def report_output_url(action_request):
    report_key = (action_request.action_payload or {}).get("report_key", "")
    option = REPORT_DRAFT_OPTIONS.get(report_key)
    if not option:
        return ""
    try:
        return reverse(option["url_name"])
    except Exception:
        return ""
