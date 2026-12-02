"""Stable, platform-generated identifiers and their privacy-safe audit.

The values in this module identify a platform row; they are deliberately
separate from practitioner and registration numbers supplied by a regulator
or legacy workbook.
"""

from collections import Counter

from django.db.models import Count, Q
from django.utils import timezone


NURSING_PROFILE_PREFIXES = {
    "nursingprofessional": "NC-NUR",
    "midwife": "NC-MID",
    "nurseaide": "NC-NA",
    "healthstudent": "NC-GRD",
}
MEDICAL_PROFILE_PREFIXES = {
    "medicaldoctor": "MB-MD",
    "communityhealthworker": "MB-CHW",
}
NURSING_IMPORT_TARGETS = frozenset(NURSING_PROFILE_PREFIXES)
MEDICAL_IMPORT_TARGETS = frozenset((*MEDICAL_PROFILE_PREFIXES, "other"))


def platform_id_for_profile(model_name, primary_key):
    """Return the immutable, human-readable ID for a live profile row."""

    normalized_name = str(model_name or "").lower()
    prefix = NURSING_PROFILE_PREFIXES.get(normalized_name) or MEDICAL_PROFILE_PREFIXES.get(normalized_name)
    if not prefix:
        raise ValueError(f"No platform identifier prefix is configured for {model_name!r}.")
    return f"{prefix}-{int(primary_key):06d}"


def platform_id_for_import(target_model, primary_key):
    """Return the immutable ID for an imported activity row."""

    normalized_target = str(target_model or "").lower()
    prefix = "NC-IMP" if normalized_target in NURSING_IMPORT_TARGETS else "MB-IMP"
    return f"{prefix}-{int(primary_key):09d}"


def _missing_platform_id_queryset(queryset):
    return queryset.filter(Q(platform_id__isnull=True) | Q(platform_id=""))


def _duplicate_platform_id_count(queryset):
    return (
        queryset.exclude(platform_id__isnull=True)
        .exclude(platform_id="")
        .values("platform_id")
        .annotate(total=Count("pk"))
        .filter(total__gt=1)
        .count()
    )


def _future_import_periods(queryset):
    """Return future source periods without exposing personal record data."""

    today = timezone.localdate()
    periods = Counter()
    for record in queryset.only("record_year", "issued_date", "payment_date").iterator(chunk_size=1000):
        source_date = record.issued_date or record.payment_date
        if source_date and source_date > today:
            periods[source_date.strftime("%Y-%m")] += 1
        elif record.record_year and record.record_year > today.year:
            periods[f"{record.record_year}-01"] += 1
    return [{"period": period, "rows": total} for period, total in sorted(periods.items())]


def build_platform_id_audit(office_keys):
    """Build read-only identifier coverage counts for reports and checks."""

    # Lazy import prevents a models/module import cycle.
    from apps.workforce.models import (
        CommunityHealthWorker,
        HealthStudent,
        MedicalDoctor,
        Midwife,
        NurseAide,
        NursingProfessional,
        PracticingLicenseRecord,
    )

    profile_models = {
        "nursing": [
            ("Registered Nurses", NursingProfessional),
            ("Midwives", Midwife),
            ("Nurse Aides", NurseAide),
            ("Graduands", HealthStudent),
        ],
        "medical": [
            ("Medical Doctors", MedicalDoctor),
            ("Community Health Workers", CommunityHealthWorker),
        ],
    }
    target_models = {"nursing": NURSING_IMPORT_TARGETS, "medical": MEDICAL_IMPORT_TARGETS}
    audit = {}
    for office_key in office_keys:
        if office_key not in profile_models:
            raise ValueError(f"Unknown regulatory office {office_key!r}.")
        profile_rows = []
        all_profile_ids = []
        for label, model in profile_models[office_key]:
            queryset = model.objects.all()
            identifiers = list(
                queryset.exclude(platform_id__isnull=True)
                .exclude(platform_id="")
                .values_list("platform_id", flat=True)
            )
            all_profile_ids.extend(identifiers)
            profile_rows.append(
                {
                    "label": label,
                    "total": queryset.count(),
                    "with_platform_id": len(identifiers),
                    "missing_platform_id": _missing_platform_id_queryset(queryset).count(),
                    "duplicate_platform_id": _duplicate_platform_id_count(queryset),
                }
            )

        imported_queryset = PracticingLicenseRecord.objects.filter(target_model__in=target_models[office_key])
        imported_total = imported_queryset.count()
        imported_with_platform_id = imported_queryset.exclude(platform_id__isnull=True).exclude(platform_id="").count()
        audit[office_key] = {
            "profile_rows": profile_rows,
            "live_total": sum(row["total"] for row in profile_rows),
            "live_with_platform_id": len(all_profile_ids),
            "live_missing_platform_id": sum(row["missing_platform_id"] for row in profile_rows),
            "live_duplicate_platform_id": sum(1 for count in Counter(all_profile_ids).values() if count > 1),
            "imported_total": imported_total,
            "imported_with_platform_id": imported_with_platform_id,
            "imported_missing_platform_id": _missing_platform_id_queryset(imported_queryset).count(),
            "imported_duplicate_platform_id": _duplicate_platform_id_count(imported_queryset),
            "future_dated_rows": _future_import_periods(imported_queryset),
        }
    return audit
