from collections import defaultdict

from django.core.cache import cache

from apps.workforce.models import Facility, PracticingLicenseRecord, TrainingInstitution
from apps.workforce.services.institution_classification import (
    classify_training_institution,
    normalize_institution_text,
)
from apps.workforce.services.reference_normalization import canonical_facility_label


# Recognition and campus identities come from the reviewed supplied list.
from apps.workforce.services.nursing_school_reference import NURSING_SCHOOLS, match_nursing_school, SOURCE_REFERENCE

PNG_NURSING_SCHOOL_RULES = tuple(
    {**school, "ownership": "needs_review", "aliases": (school["name"], *school["aliases"])}
    for school in NURSING_SCHOOLS if school["recognised"]
)
PENDING_NURSING_SCHOOL_RULES = tuple(
    {**school, "ownership": "non_government", "aliases": (school["name"], *school["aliases"])}
    for school in NURSING_SCHOOLS if not school["recognised"]
)

OVERSEAS_KEYWORDS = (
    "PHILIPP",
    "INDIA",
    "AUSTRALIA",
    "NEW ZEALAND",
    " NZ ",
    "USA",
    "AMERICA",
    "CANADA",
    "FIJI",
    "GERMAN",
    "SINGAPORE",
    "JAPAN",
    "CHINA",
    "MALAYSIA",
    "OVERSEAS",
    "ZIMBAB",
    "BRITISH",
)
CHW_KEYWORDS = (
    "CHW",
    "CHWTS",
    "CHWTC",
    "CHWTSP",
    "TRAINING SCHOOL",
    "TRAINING COLLEGE",
)
LOCAL_NURSING_HINTS = (
    "SCHOOL OF NURSING",
    "COLLEGE OF NURSING",
    " SON",
    " CON",
)
INSTITUTION_BREAKDOWN_CACHE_KEY = "dashboard_reference_breakdown_v4"


def _normalize_text(value):
    return normalize_institution_text(value)


def _clean_facility_name(value):
    text = canonical_facility_label(value)
    upper = text.upper()
    if not text:
        return "Facility not captured"
    aliases = [
        (("POM GENERAL", "PORT MORESBY GENERAL"), "Port Moresby General Hospital"),
        (("ANGAU",), "ANGAU Memorial Hospital"),
        (("MT HAGEN", "MOUNT HAGEN"), "Mt Hagen Provincial Hospital"),
        (("KUNDIAWA",), "Kundiawa General Hospital"),
        (("NONGA",), "Nonga General Hospital"),
        (("ENGA PROVINCIAL",), "Enga Provincial Health Authority"),
        (("GOROKA",), "Goroka Provincial Hospital"),
        (("MENDI",), "Mendi Provincial Hospital"),
        (("ALOTAU",), "Alotau Provincial Hospital"),
        (("KIMBE",), "Kimbe General Hospital"),
    ]
    for tokens, label in aliases:
        if any(token in upper for token in tokens):
            return label
    for marker in [",", " PO BOX", " P O BOX", " PMB", " PRIVATE MAIL BAG", " BOX "]:
        index = upper.find(marker)
        if index > 6:
            text = text[:index].strip()
            break
    return text[:120].title()


def _matches_any(text, options):
    padded = f" {text} "
    return any(option in text or option in padded for option in options)


def _match_png_nursing_school(normalized_name):
    school = match_nursing_school(normalized_name)
    return school if school and school["recognised"] else None


def build_reference_breakdown():
    cached = cache.get(INSTITUTION_BREAKDOWN_CACHE_KEY)
    if cached is not None:
        return cached

    institution_rows = list(TrainingInstitution.objects.values_list("name", "type"))
    raw_institution_total = len(institution_rows)

    school_matches = defaultdict(list)
    pending_matches = defaultdict(list)
    national_rows = []
    unmapped_local_rows = []
    overseas_rows = []
    chw_rows = []
    legacy_rows = []

    for name, institution_type in institution_rows:
        normalized_name = _normalize_text(name)
        normalized_type = _normalize_text(institution_type)
        if not normalized_name:
            continue
        if normalized_name.isdigit():
            legacy_rows.append(name)
            continue

        if classify_training_institution(name, institution_type) == "Overseas Institution":
            overseas_rows.append(name)
            continue

        if "CHW" in normalized_type or _matches_any(normalized_name, CHW_KEYWORDS):
            chw_rows.append(name)
            continue

        matched_school = _match_png_nursing_school(normalized_name)
        if matched_school:
            school_matches[matched_school["name"]].append(name)
            national_rows.append(name)
            continue

        pending_school = match_nursing_school(name)
        if pending_school and not pending_school["recognised"]:
            pending_matches[pending_school["name"]].append(name)
            national_rows.append(name)
            continue

        if "NATIONAL" in normalized_type or _matches_any(normalized_name, LOCAL_NURSING_HINTS):
            national_rows.append(name)
            unmapped_local_rows.append(name)
            continue

        legacy_rows.append(name)

    nursing_school_rows = []
    for rule in PNG_NURSING_SCHOOL_RULES:
        matched_rows = school_matches.get(rule["name"], [])
        nursing_school_rows.append(
            {
                "name": rule["name"],
                "ownership": rule["ownership"],
                "raw_reference_count": len(matched_rows),
                "examples": matched_rows[:5],
                "recognition_status": rule["status"],
                "higher_education_recognised": True,
            }
        )

    pending_school_rows = [
        {"name": rule["name"], "ownership": "non_government", "raw_reference_count": len(pending_matches[rule["name"]]),
         "examples": pending_matches[rule["name"]][:5], "recognition_status": rule["status"], "higher_education_recognised": False}
        for rule in PENDING_NURSING_SCHOOL_RULES
    ]

    grouped_facility_names = {
        _clean_facility_name(value)
        for value in PracticingLicenseRecord.objects.exclude(workplace_address__isnull=True)
        .exclude(workplace_address="")
        .order_by()
        .values_list("workplace_address", flat=True)
        .distinct()
        if value
    }
    grouped_facility_names.discard("Facility not captured")

    reference_breakdown = {
        "raw_institution_total": raw_institution_total,
        "png_nursing_school_count": len(PNG_NURSING_SCHOOL_RULES),
        "government_nursing_school_count": sum(1 for row in nursing_school_rows if row["ownership"] == "government"),
        "non_government_nursing_school_count": sum(1 for row in nursing_school_rows if row["ownership"] == "non_government"),
        "review_nursing_school_count": sum(1 for row in nursing_school_rows if row["ownership"] == "needs_review"),
        "mapped_nursing_reference_count": sum(len(rows) for rows in school_matches.values()) + sum(len(rows) for rows in pending_matches.values()),
        "national_institution_reference_count": len(national_rows),
        "chw_training_reference_count": len(chw_rows),
        "medical_board_chw_training_reference_count": len(chw_rows),
        "overseas_institution_reference_count": len(overseas_rows),
        "unmapped_local_nursing_reference_count": len(unmapped_local_rows),
        "legacy_institution_reference_count": len(legacy_rows),
        "nursing_school_rows": nursing_school_rows,
        "private_pending_school_rows": pending_school_rows,
        "private_pending_school_count": len(pending_school_rows),
        "nursing_school_source_reference": SOURCE_REFERENCE,
        "national_examples": national_rows[:12],
        "medical_board_chw_training_examples": chw_rows[:12],
        "unmapped_local_examples": unmapped_local_rows[:12],
        "overseas_examples": overseas_rows[:12],
        "legacy_examples": legacy_rows[:12],
        "facility_master_count": Facility.objects.count(),
        "facility_grouped_reference_count": len(grouped_facility_names),
        "facility_raw_reference_count": PracticingLicenseRecord.objects.exclude(workplace_address__isnull=True)
        .exclude(workplace_address="")
        .order_by()
        .values("workplace_address")
        .distinct()
        .count(),
    }
    cache.set(INSTITUTION_BREAKDOWN_CACHE_KEY, reference_breakdown, 300)
    return reference_breakdown
