"""Filter and paginate recently added Medical Board data on the home dashboard."""

from django.contrib.contenttypes.models import ContentType
from django.core.paginator import Paginator
from django.db.models import Case, CharField, OuterRef, Subquery, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, NullIf, Trim

from apps.dashboard.access import MEDICAL_BOARD_FORM_CODES
from apps.workforce.models import Application, CommunityHealthWorker, MedicalDoctor


def _nonempty(expression):
    return NullIf(Trim(expression), Value(""))


def recent_medical_applications():
    profiles = {}
    for model in (MedicalDoctor, CommunityHealthWorker):
        profiles[model] = (
            ContentType.objects.get_for_model(model).pk,
            model.objects.filter(pk=OuterRef("object_id")),
        )
    cadre_cases = [
        When(content_type_id=ct, then=Subquery(qs.values("cadre__name")[:1]))
        for ct, qs in profiles.values()
    ]
    doctor_ct, doctors = profiles[MedicalDoctor]
    return Application.objects.filter(form_code__in=MEDICAL_BOARD_FORM_CODES).annotate(
        recent_cadre=Coalesce(
            _nonempty(Case(*cadre_cases, output_field=CharField())),
            _nonempty("profession_track"),
            _nonempty(KeyTextTransform("cadre", "payload")),
            Case(
                When(form_code="HEO1", then=Value("Health Extension Officer")),
                When(form_code__in=["CHW1", "CHWP", "CHWF"], then=Value("Community Health Worker")),
                When(form_code__in=["MBAC", "MBPF"], then=Value("Facility")),
                When(form_code="MBTC", then=Value("Training Institution")),
                When(content_type_id=profiles[CommunityHealthWorker][0], then=Value("Community Health Worker")),
                When(form_code__in=["MD1", "MD2", "MBSP"], then=Value("Medical Doctor")),
                When(content_type_id=doctor_ct, then=Value("Medical Doctor")),
                default=Value("Not recorded"),
            ),
            output_field=CharField(),
        ),
        recent_specialty=Coalesce(
            _nonempty(KeyTextTransform("specialty", "payload")),
            _nonempty(Case(When(content_type_id=doctor_ct, then=Subquery(doctors.values("specialty")[:1])))),
            Value("Not recorded"),
            output_field=CharField(),
        ),
    ).select_related("content_type").prefetch_related("professional").order_by("-submitted_date", "-pk")


def recent_medical_records(queryset):
    return queryset.annotate(
        recent_cadre=Coalesce(
            _nonempty("category"),
            Case(
                When(target_model="medicaldoctor", then=Value("Medical Doctor")),
                When(target_model="communityhealthworker", then=Value("Community Health Worker")),
                default=Value("Allied Health / Other"),
            ),
            output_field=CharField(),
        ),
        recent_specialty=Coalesce(_nonempty("specialty"), Value("Not recorded"), output_field=CharField()),
    ).order_by("-created_at", "-pk")


def recent_section(request, queryset, prefix, anchor):
    """Keep filtering in SQL and preserve other dashboard filters when paging."""
    selected = {field: request.GET.get(f"{prefix}_{field}", "").strip() for field in ("cadre", "specialty")}
    options = {
        field: list(queryset.order_by(f"recent_{field}").values_list(f"recent_{field}", flat=True).distinct())
        for field in selected
    }
    for field, value in selected.items():
        if value:
            queryset = queryset.filter(**{f"recent_{field}": value})
    page = Paginator(queryset, 15).get_page(request.GET.get(f"{prefix}_page"))
    params = request.GET.copy()
    for key in (f"{prefix}_page", f"{prefix}_cadre", f"{prefix}_specialty"):
        params.pop(key, None)
    context = {"page": page, "prefix": prefix, "anchor": anchor, "selected": selected, "options": options,
               "hidden_params": list(params.items()), "reset_url": f"?{params.urlencode()}#{anchor}"}
    for direction, available, number in (
        ("previous", page.has_previous(), page.number - 1),
        ("next", page.has_next(), page.number + 1),
    ):
        if available:
            paging = request.GET.copy()
            paging[f"{prefix}_page"] = number
            context[f"{direction}_url"] = f"?{paging.urlencode()}#{anchor}"
    return context
