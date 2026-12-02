"""Trace institution submissions back to their imported workbook rows."""

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, Min, Q
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from apps.common.record_views import scoped_record_queryset
from apps.dashboard.access import is_medical_board_staff, is_nursing_council_staff
from apps.workforce.models import PracticingLicenseRecord
from apps.workforce.services.reference_normalization import canonical_institution_label


def _scope(user, requested=None):
    if getattr(user, "role", "") == "admin":
        return requested if requested in {"nursing", "medical"} else "nursing"
    if is_nursing_council_staff(user):
        return "nursing"
    if is_medical_board_staff(user):
        return "medical"
    raise Http404("Institution lists not available")


def _records(user, scope):
    records = scoped_record_queryset(PracticingLicenseRecord, user, "practicinglicenserecord")
    if scope == "medical":
        records = records.filter(
            Q(target_model__in=["medicaldoctor", "communityhealthworker"])
            | Q(target_model="other", batch__source_kind="medical_board_workbook")
        )
    else:
        records = records.filter(target_model__in=["nursingprofessional", "midwife", "nurseaide", "healthstudent"]).exclude(batch__source_kind="medical_board_workbook")
    return records.filter(batch__status="completed").exclude(institution_name="").exclude(record_type__in=["summary", "payment"])


def _groups(user, scope, query=""):
    records = _records(user, scope)
    if query:
        records = records.filter(Q(institution_name__icontains=query) | Q(batch__source_file_name__icontains=query))
    return records.values(
        "batch_id", "batch__source_file_name", "batch__started_at", "institution_name",
    ).annotate(row_count=Count("pk"), first_year=Min("record_year"), last_year=Max("record_year")).order_by(
        "-batch__started_at", "-batch_id", "institution_name",
    )


def _list_url(group, scope):
    return reverse("imported_institution_list_detail", args=[group["batch_id"]]) + "?" + urlencode(
        {"scope": scope, "institution": group["institution_name"]}
    )


def recent_institution_lists_context(user, scope):
    scope = _scope(user, scope)
    groups = _groups(user, scope)
    rows = list(groups[:8])
    for row in rows:
        row["detail_url"] = _list_url(row, scope)
    return {"recent_institution_lists": {
        "rows": rows, "total": groups.count(), "scope": scope,
        "all_url": reverse("imported_institution_lists") + "?" + urlencode({"scope": scope}),
    }}


@login_required
@require_GET
def imported_institution_lists(request):
    scope = _scope(request.user, request.GET.get("scope"))
    query = request.GET.get("q", "").strip()
    page = Paginator(_groups(request.user, scope, query), 30).get_page(request.GET.get("page"))
    for row in page.object_list:
        row["detail_url"] = _list_url(row, scope)
    return render(request, "dashboard/imported_institution_lists.html", {
        "scope": scope, "scope_label": "Medical Board" if scope == "medical" else "Nursing Council",
        "page_obj": page, "q": query,
        "query_string": urlencode({"scope": scope, "q": query}),
    })


@login_required
@require_GET
def imported_institution_list_detail(request, batch_id):
    scope = _scope(request.user, request.GET.get("scope"))
    institution = request.GET.get("institution", "")
    institution = canonical_institution_label(institution, scope=scope)
    records = _records(request.user, scope).filter(batch_id=batch_id, institution_name=institution)
    first = records.select_related("batch").first()
    if first is None:
        raise Http404("Institution list not available")
    total = records.count()
    query = request.GET.get("q", "").strip()
    if query:
        records = records.filter(
            Q(full_name__icontains=query) | Q(registration_no__icontains=query)
            | Q(practitioner_number__icontains=query) | Q(qualification_name__icontains=query)
        )
    page = Paginator(records.order_by("source_sheet_name", "source_row", "pk"), 100).get_page(request.GET.get("page"))
    return render(request, "dashboard/imported_institution_list_detail.html", {
        "scope": scope, "scope_label": "Medical Board" if scope == "medical" else "Nursing Council",
        "institution": institution, "batch": first.batch, "total": total, "page_obj": page, "q": query,
        "query_string": urlencode({"scope": scope, "institution": institution, "q": query}),
    })
