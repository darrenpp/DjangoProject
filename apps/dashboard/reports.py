from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, Q
from django.utils import timezone
from docx import Document as WordDocument
from docx.enum.section import WD_ORIENTATION
from docx.shared import Inches, Pt
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
try:
    from openpyxl.drawing.image import Image as OpenPyxlImage
except ImportError:  # pragma: no cover - optional image support depends on Pillow.
    OpenPyxlImage = None
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table as ExcelTable, TableStyleInfo
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.dashboard.medical_report_coverage import (
    build_medical_source_coverage, coverage_table_rows, HEADERS as MEDICAL_COVERAGE_HEADERS,
)
from apps.dashboard.nursing_report_coverage import (build_nursing_source_coverage, nursing_table_rows, HEADERS as NURSING_COVERAGE_HEADERS)
from apps.common.models import DuplicateReviewQueue
from apps.dashboard.models import Receipt
from apps.workforce.models import (
    Application,
    CommunityHealthWorker,
    DataImportBatch,
    HealthStudent,
    ImportedWorkbookSheet,
    MedicalDoctor,
    MissingDataReview,
    Midwife,
    NurseAide,
    NursingProfessional,
    PracticingLicenseRecord,
)


NURSING_TARGETS = ["nursingprofessional", "midwife", "nurseaide", "healthstudent"]
MEDICAL_TARGETS = ["medicaldoctor", "communityhealthworker", "other"]
NURSING_FORMS = ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "NC1", "NC2", "NC3", "NC4", "NC5", "NC6", "NC7", "NC8", "NC9", "NC10", "NC11"]
MEDICAL_FORMS = ["MD1", "MD2", "HEO1", "CHW1", "MBSP", "MBRN", "MBAC", "MBPF", "MBTC"]
PNG_REPORT_PROVINCES = [
    "National Capital District",
    "Central Province",
    "Gulf Province",
    "Milne Bay Province",
    "Northern (Oro) Province",
    "Western Province",
    "Enga Province",
    "Hela Province",
    "Jiwaka Province",
    "Simbu Province",
    "Eastern Highlands Province",
    "Southern Highlands Province",
    "Western Highlands Province",
    "Morobe Province",
    "Madang Province",
    "East Sepik Province",
    "Sandaun Province",
    "Manus Province",
    "New Ireland Province",
    "East New Britain Province",
    "West New Britain Province",
    "Autonomous Region of Bougainville",
]
PHA_REVIEW_LABEL = "Province not captured / review"
PROVINCE_ALIAS_GROUPS = [
    (("NCD", "NATIONAL CAPITAL DISTRICT", "BOROKO NCD", "BOROKO, NCD", "NATIONAL CAPITAL PROVINCE"), "National Capital District"),
    (("MP", "MOROBE", "LAE MOROBE", "LAE, MOROBE"), "Morobe Province"),
    (("MBP", "MILNE BAY"), "Milne Bay Province"),
    (("EHP", "EASTERN HIGHLANDS", "GOROKA", "EASTERN HIGHLAND"), "Eastern Highlands Province"),
    (("WHP", "WESTERN HIGHLANDS", "MT HAGEN", "MOUNT HAGEN"), "Western Highlands Province"),
    (("SHP", "SOUTHERN HIGHLANDS", "SOURTHERN HIGHLANDS", "MENDI", "SOUTHERN H P", "SOUTHERN H/P", "SOUTHERN HP"), "Southern Highlands Province"),
    (("AROB", "BOUGAINVILLE"), "Autonomous Region of Bougainville"),
    (("ENBP", "EAST NEW BRITAIN", "KOKOPO", "RABAUL"), "East New Britain Province"),
    (("WNBP", "WEST NEW BRITAIN", "KIMBE"), "West New Britain Province"),
    (("ESP", "EAST SEPIK", "WEWAK"), "East Sepik Province"),
    (("WSP", "WEST SEPIK", "SANDAUN", "SAUNDAUN", "VANIMO"), "Sandaun Province"),
    (("NIP", "NEW IRELAND", "KAVIENG"), "New Ireland Province"),
    (("EP", "ENGA", "WABAG"), "Enga Province"),
    (("WP", "WESTERN PROVINCE", "WESTERN PROV", "WESTERN"), "Western Province"),
    (("OP", "ORO", "NORTHERN", "POPONDETTA"), "Northern (Oro) Province"),
    (("SIMBU", "CHIMBU", "KUNDIAWA"), "Simbu Province"),
    (("MADANG",), "Madang Province"),
    (("CENTRAL",), "Central Province"),
    (("GULF",), "Gulf Province"),
    (("HELA", "TARI"), "Hela Province"),
    (("JIWAKA",), "Jiwaka Province"),
    (("MANUS",), "Manus Province"),
]
MEDICAL_TARGET_LABELS = {
    "medicaldoctor": "Medical Practitioner",
    "communityhealthworker": "Community Health Worker",
    "other": "Allied Health / Other",
}
NURSING_TARGET_LABELS = {
    "nursingprofessional": "Registered Nurse",
    "midwife": "Midwife",
    "nurseaide": "Nurse Aide",
    "healthstudent": "Graduand / Student",
}
AGE_BAND_ORDER = [
    "Under 25",
    "25-34",
    "35-44",
    "45-54",
    "55-64",
    "65+",
    "Age not captured",
]
GOV_NAVY = "12324A"
GOV_GREEN = "0F766E"
GOV_GOLD = "B0892F"
GOV_LIGHT = "F4F7F6"
GOV_BORDER = "C7D2D0"
PDF_AVAILABLE_WIDTH = landscape(letter)[0] - 48
FINANCIAL_MIN_VALID_DATE = date(2000, 1, 1)


def _ndoh_logo_path():
    logo = settings.BASE_DIR / "static" / "img" / "NDOH_LOGO.png"
    return logo if logo.exists() else None


def _month_key(record):
    source_date = record.issued_date or record.payment_date
    if not source_date:
        source_date = timezone.localtime(record.created_at).date() if timezone.is_aware(record.created_at) else record.created_at.date()
    return source_date.strftime("%Y-%m")


def _office_config(office):
    if office == "medical":
        return {
            "label": "Medical Board",
            "targets": MEDICAL_TARGETS,
            "forms": MEDICAL_FORMS,
            "batch_kinds": ["medical_board_workbook"],
        }
    return {
        "label": "Nursing Council",
        "targets": NURSING_TARGETS,
        "forms": NURSING_FORMS,
        "batch_kinds": ["ndata_workbook", "nursing_full_registration_2026"],
    }


def _normalize_office_selection(office=None):
    if office is None:
        return ["nursing", "medical"]
    if isinstance(office, (list, tuple, set)):
        offices = [item for item in office if item in {"nursing", "medical"}]
    else:
        offices = [office] if office in {"nursing", "medical"} else []
    return offices or ["nursing", "medical"]


def _count_by(rows, key_name, default="Not captured", limit=15):
    counts = defaultdict(int)
    for row in rows:
        label = getattr(row, key_name, "") or default
        counts[label] += 1
    return sorted(counts.items(), key=lambda item: item[1], reverse=True)[:limit]


def _normalize_report_province_label(value):
    text = " ".join(str(value or "").replace("\n", " ").replace(".", " ").split())
    upper = text.upper()
    if not text:
        return ""
    for tokens, label in PROVINCE_ALIAS_GROUPS:
        if any(token == upper or token in upper for token in tokens):
            return label
    if upper in {province.upper() for province in PNG_REPORT_PROVINCES}:
        return next(province for province in PNG_REPORT_PROVINCES if province.upper() == upper)
    if upper.endswith(" PROVINCE"):
        return text.title()
    return f"{text.title()} Province" if len(text) > 2 and "PROVINCE" not in upper else text.title()


def _record_report_province(record):
    for value in (
        getattr(record, "province", ""),
        getattr(record, "workplace_address", ""),
        getattr(record, "institution_name", ""),
    ):
        label = _normalize_report_province_label(value)
        if label in PNG_REPORT_PROVINCES:
            return label
    return PHA_REVIEW_LABEL


def _pha_label_for_province(province):
    return f"{province} PHA" if province in PNG_REPORT_PROVINCES else PHA_REVIEW_LABEL


def _record_type_label(record_type):
    labels = dict(PracticingLicenseRecord.RECORD_TYPE_CHOICES)
    return labels.get(record_type, str(record_type or "Not captured").replace("_", " ").title())


def _medical_cadre_label(record):
    category = " ".join(str(getattr(record, "category", "") or "").split())
    if category:
        return category
    return MEDICAL_TARGET_LABELS.get(getattr(record, "target_model", ""), "Allied Health / Other")


def _record_activity_date(record):
    value = getattr(record, "issued_date", None) or getattr(record, "payment_date", None)
    if value:
        return value
    created_at = getattr(record, "created_at", None)
    if not created_at:
        return None
    if timezone.is_aware(created_at):
        created_at = timezone.localtime(created_at)
    return created_at.date()


def _record_person_key(record):
    for value in (
        getattr(record, "registration_no", ""),
        getattr(record, "practitioner_number", ""),
    ):
        text = " ".join(str(value or "").split()).upper()
        if text:
            return text
    fallback = "|".join(
        part
        for part in [
            " ".join(str(getattr(record, "full_name", "") or "").split()).upper(),
            str(getattr(record, "date_of_birth", "") or ""),
        ]
        if part
    )
    return fallback


def _percent_label(part, total):
    if not total:
        return "0.0%"
    return f"{(part / total) * 100:.1f}%"


def _counter_top_label(counter, default="No data"):
    if not counter:
        return default
    label, count = max(counter.items(), key=lambda item: (item[1], item[0]))
    return f"{label} ({_format_count(count)})"


def _medical_pha_chart_label(label):
    return (
        str(label or "")
        .replace("Autonomous Region of Bougainville PHA", "Bougainville")
        .replace("National Capital District PHA", "NCD")
        .replace(" Province PHA", "")
        .replace(" PHA", "")
        .replace(" Province", "")
    )


def _scoped_cadre_label(record, office_key):
    category = " ".join(str(getattr(record, "category", "") or "").split())
    if category:
        return category
    if office_key == "medical":
        return MEDICAL_TARGET_LABELS.get(getattr(record, "target_model", ""), "Allied Health / Other")
    return NURSING_TARGET_LABELS.get(getattr(record, "target_model", ""), "Nursing Cadre Not Captured")


def _age_band_label(record, today=None):
    birth_date = getattr(record, "date_of_birth", None)
    if not birth_date:
        return "Age not captured"
    today = today or timezone.localdate()
    age = today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))
    if age < 25:
        return "Under 25"
    if age < 35:
        return "25-34"
    if age < 45:
        return "35-44"
    if age < 55:
        return "45-54"
    if age < 65:
        return "55-64"
    return "65+"


def _clean_breakdown_label(value, default):
    label = " ".join(str(value or "").replace("\n", " ").split())
    return label or default


def _record_worker_key(record):
    key = _record_person_key(record)
    if key:
        return key
    return "ROW:{source}:{row}:{kind}:{record_id}".format(
        source=getattr(record, "source_sheet_name", "") or "unknown",
        row=getattr(record, "source_row", "") or "unknown",
        kind=getattr(record, "record_type", "") or "unknown",
        record_id=getattr(record, "id", "") or "unsaved",
    )


def _licence_status_label(record):
    record_type = getattr(record, "record_type", "") or ""
    source_year = getattr(record, "record_year", None)
    activity_date = _record_activity_date(record)
    if not source_year and activity_date:
        source_year = activity_date.year
    current_year = timezone.localdate().year

    if record_type == "practicing_license":
        if source_year and source_year >= current_year:
            return "Current-year practising licence"
        if source_year:
            return "Previous-year practising licence"
        return "Practising licence - year not captured"
    if record_type == "full_approved":
        return "Full licence approved"
    if record_type == "full":
        return "Full licence applicant"
    if record_type == "provisional":
        return "Provisional registration"
    if record_type == "temporary":
        return "Temporary certificate"
    if record_type == "payment":
        return "Payment evidence only"
    if record_type == "workforce_listing":
        return "Workforce listing"
    if record_type == "summary":
        return "Summary row"
    return _record_type_label(record_type)


def _competency_status_label(record):
    record_type = getattr(record, "record_type", "") or ""
    if record_type == "full_approved":
        return "Competency met / full licence approved"
    if record_type == "full":
        return "Competency under full-licence review"
    if record_type == "practicing_license":
        return "Practice competency maintained"
    if record_type == "provisional":
        return "Provisional competency pathway"
    if record_type == "temporary":
        return "Temporary practice competency"
    if record_type == "payment":
        return "Payment row - competency not assessed"
    if record_type == "workforce_listing":
        return "Workforce listing - competency not assessed"
    if record_type == "summary":
        return "Summary row - competency not assessed"
    return "Competency status not captured"


def _top_counter_row(counter, default="Not captured"):
    if not counter:
        return default
    label, count = max(counter.items(), key=lambda item: (item[1], item[0]))
    return f"{label} ({_format_count(count)})"


def _sorted_counter_rows(counter, *, limit=None):
    rows = [
        {"label": label, "count": count}
        for label, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]
    return rows[:limit] if limit else rows


def _build_scoped_pha_statistics(records, office_key):
    office_label = _office_config(office_key)["label"]
    grouped = defaultdict(lambda: {
        "province": "",
        "pha": "",
        "total_records": 0,
        "unique_people": set(),
        "target_records": defaultdict(int),
        "workplaces": set(),
        "institutions": set(),
        "record_types": defaultdict(int),
        "cadres": defaultdict(int),
        "age_bands": defaultdict(int),
        "licence_statuses": defaultdict(int),
        "competency_statuses": defaultdict(int),
        "missing_identity_count": 0,
        "latest_activity": None,
    })
    total_unique_people = set()
    record_type_totals = defaultdict(int)
    cadre_totals = defaultdict(int)
    age_totals = defaultdict(int)
    licence_status_totals = defaultdict(int)
    competency_status_totals = defaultdict(int)
    facility_groups = defaultdict(lambda: {
        "pha": "",
        "facility": "",
        "worker_keys": set(),
        "total_records": 0,
        "cadres": defaultdict(int),
        "licence_statuses": defaultdict(int),
    })
    institution_groups = defaultdict(lambda: {
        "pha": "",
        "institution": "",
        "worker_keys": set(),
        "total_records": 0,
        "cadres": defaultdict(int),
    })
    missing_province_count = 0
    missing_workplace_count = 0
    missing_institution_count = 0
    missing_age_count = 0
    latest_activity = None

    for record in records:
        province = _record_report_province(record)
        pha = _pha_label_for_province(province)
        group = grouped[pha]
        group["province"] = province
        group["pha"] = pha
        group["total_records"] += 1
        if province == PHA_REVIEW_LABEL:
            missing_province_count += 1

        person_key = _record_person_key(record)
        if person_key:
            group["unique_people"].add(person_key)
            total_unique_people.add(person_key)
        else:
            group["missing_identity_count"] += 1

        target_model = getattr(record, "target_model", "")
        group["target_records"][target_model] += 1

        record_type = getattr(record, "record_type", "") or "Not captured"
        record_type_totals[record_type] += 1
        group["record_types"][record_type] += 1

        cadre = _scoped_cadre_label(record, office_key)
        cadre_totals[cadre] += 1
        group["cadres"][cadre] += 1

        age_band = _age_band_label(record)
        age_totals[age_band] += 1
        group["age_bands"][age_band] += 1
        if age_band == "Age not captured":
            missing_age_count += 1

        licence_status = _licence_status_label(record)
        licence_status_totals[licence_status] += 1
        group["licence_statuses"][licence_status] += 1

        competency_status = _competency_status_label(record)
        competency_status_totals[competency_status] += 1
        group["competency_statuses"][competency_status] += 1

        worker_key = _record_worker_key(record)
        workplace = _clean_breakdown_label(getattr(record, "workplace_address", ""), "")
        if workplace:
            group["workplaces"].add(workplace)
            facility = facility_groups[(pha, workplace)]
            facility["pha"] = pha
            facility["facility"] = workplace
            facility["worker_keys"].add(worker_key)
            facility["total_records"] += 1
            facility["cadres"][cadre] += 1
            facility["licence_statuses"][licence_status] += 1
        else:
            missing_workplace_count += 1
        institution = _clean_breakdown_label(getattr(record, "institution_name", ""), "")
        if institution:
            group["institutions"].add(institution)
            institution_item = institution_groups[(pha, institution)]
            institution_item["pha"] = pha
            institution_item["institution"] = institution
            institution_item["worker_keys"].add(worker_key)
            institution_item["total_records"] += 1
            institution_item["cadres"][cadre] += 1
        else:
            missing_institution_count += 1

        activity_date = _record_activity_date(record)
        if activity_date:
            if latest_activity is None or activity_date > latest_activity:
                latest_activity = activity_date
            if group["latest_activity"] is None or activity_date > group["latest_activity"]:
                group["latest_activity"] = activity_date

    rows = []
    for item in grouped.values():
        record_types = dict(item["record_types"])
        cadres = dict(item["cadres"])
        target_records = dict(item["target_records"])
        dominant_record_type = _counter_top_label(
            {_record_type_label(key): value for key, value in record_types.items()},
            default="No activity",
        )
        dominant_cadre = _counter_top_label(cadres, default="No cadre captured")
        rows.append({
            "province": item["province"],
            "pha": item["pha"],
            "chart_label": _medical_pha_chart_label(item["pha"]),
            "total_records": item["total_records"],
            "unique_people_count": len(item["unique_people"]),
            "doctor_records": target_records.get("medicaldoctor", 0),
            "chw_records": target_records.get("communityhealthworker", 0),
            "other_records": sum(
                count for key, count in target_records.items()
                if key not in {"medicaldoctor", "communityhealthworker"}
            ),
            "nurse_records": target_records.get("nursingprofessional", 0),
            "midwife_records": target_records.get("midwife", 0),
            "nurse_aide_records": target_records.get("nurseaide", 0),
            "graduand_records": target_records.get("healthstudent", 0),
            "practicing_license_count": record_types.get("practicing_license", 0),
            "provisional_temporary_count": record_types.get("provisional", 0) + record_types.get("temporary", 0),
            "full_pathway_count": record_types.get("full", 0) + record_types.get("full_approved", 0),
            "payment_count": record_types.get("payment", 0),
            "workforce_listing_count": record_types.get("workforce_listing", 0),
            "workplace_count": len(item["workplaces"]),
            "institution_count": len(item["institutions"]),
            "missing_identity_count": item["missing_identity_count"],
            "latest_activity": item["latest_activity"].strftime("%Y-%m-%d") if item["latest_activity"] else "",
            "dominant_record_type": dominant_record_type,
            "dominant_cadre": dominant_cadre,
        })
    rows = sorted(rows, key=lambda row: (-row["total_records"], row["pha"]))

    total_records = sum(row["total_records"] for row in rows)
    captured_records = total_records - missing_province_count
    known_rows = [row for row in rows if row["pha"] != PHA_REVIEW_LABEL]
    top_row = known_rows[0] if known_rows else None
    top_activity = _counter_top_label(
        {_record_type_label(key): value for key, value in record_type_totals.items()},
        default="No activity",
    )
    top_cadre = _counter_top_label(cadre_totals, default="No cadre captured")
    top_age_band = _top_counter_row(age_totals, default="No ages captured")
    top_licence_status = _top_counter_row(licence_status_totals, default="No licence status captured")
    top_competency_status = _top_counter_row(competency_status_totals, default="No competency status captured")
    total_workplaces = sum(row["workplace_count"] for row in rows)
    total_institutions = sum(row["institution_count"] for row in rows)
    latest_activity_label = latest_activity.strftime("%Y-%m-%d") if latest_activity else "Not captured"
    top_pha_value = (
        f"{top_row['pha']} - {_format_count(top_row['total_records'])} records ({_percent_label(top_row['total_records'], total_records)})"
        if top_row
        else "No recognised PHA/province captured"
    )
    facility_rows = [
        {
            "pha": item["pha"],
            "facility": item["facility"],
            "worker_count": len(item["worker_keys"]),
            "total_records": item["total_records"],
            "dominant_cadre": _counter_top_label(item["cadres"], default="No cadre captured"),
            "dominant_licence_status": _counter_top_label(item["licence_statuses"], default="No licence status captured"),
        }
        for item in facility_groups.values()
    ]
    facility_rows = sorted(facility_rows, key=lambda row: (-row["worker_count"], -row["total_records"], row["facility"]))[:20]
    institution_rows = [
        {
            "pha": item["pha"],
            "institution": item["institution"],
            "worker_count": len(item["worker_keys"]),
            "total_records": item["total_records"],
            "dominant_cadre": _counter_top_label(item["cadres"], default="No cadre captured"),
        }
        for item in institution_groups.values()
    ]
    institution_rows = sorted(institution_rows, key=lambda row: (-row["worker_count"], -row["total_records"], row["institution"]))[:20]
    top_facility = (
        f"{facility_rows[0]['facility']} ({facility_rows[0]['pha']}) - {_format_count(facility_rows[0]['worker_count'])} workers"
        if facility_rows
        else "No facility/organisation references captured"
    )
    top_institution = (
        f"{institution_rows[0]['institution']} - {_format_count(institution_rows[0]['worker_count'])} people"
        if institution_rows
        else "No training institute references captured"
    )

    summary_rows = [
        [f"Collected {office_label} activity rows", _format_count(total_records), f"Imported/collected {office_label} activity records included in the PHA analysis."],
        ["Unique people represented", _format_count(len(total_unique_people)), "Distinct people based on registration number, practitioner number, or name/date of birth fallback."],
        ["PHA/province groups represented", _format_count(len(known_rows)), "Number of recognised PNG PHA/province groups with captured activity."],
        ["Records with captured PHA/province", f"{_format_count(captured_records)} ({_percent_label(captured_records, total_records)})", "Shows how much of the collected activity can be assigned to a PHA."],
        ["Largest PHA concentration", top_pha_value, "Largest share of collected activity by PHA."],
        ["Dominant activity type", top_activity, f"Most common {office_label} activity type in the collected PHA data."],
        ["Dominant cadre/category", top_cadre, "Most common cadre/category in the collected PHA data."],
        ["Dominant age distribution", top_age_band, "Largest age band among rows where age can be calculated from date of birth."],
        ["Dominant competency status", top_competency_status, "Competency status inferred from the collected record lifecycle stage."],
        ["Dominant licence status", top_licence_status, "Licence status inferred from practising licence, provisional, full, temporary, workforce, and payment rows."],
        ["Largest facility/organisation worker group", top_facility, "Largest captured facility or organisation by distinct worker keys in this scope."],
        ["Largest training institute group", top_institution, "Largest captured training institution reference by distinct worker keys in this scope."],
        ["Workplace references captured", _format_count(total_workplaces), "Distinct workplace/facility text references found across PHA groups."],
        ["Institution references captured", _format_count(total_institutions), "Distinct institution or training references found across PHA groups."],
        ["Records needing PHA review", f"{_format_count(missing_province_count)} ({_percent_label(missing_province_count, total_records)})", "Rows that could not be confidently assigned to a recognised PHA/province."],
        ["Records missing workplace/facility", f"{_format_count(missing_workplace_count)} ({_percent_label(missing_workplace_count, total_records)})", "Rows where the collected workplace/facility text is blank."],
        ["Records missing training institute", f"{_format_count(missing_institution_count)} ({_percent_label(missing_institution_count, total_records)})", "Rows where the collected institution or training institute text is blank."],
        ["Records missing age/date of birth", f"{_format_count(missing_age_count)} ({_percent_label(missing_age_count, total_records)})", "Rows where no age can be calculated because date of birth is blank."],
        ["Latest collected activity date", latest_activity_label, "Most recent issued, payment, or created date represented in this PHA analysis."],
    ]

    analysis_rows = [
        [
            "Geographic concentration",
            top_pha_value,
            f"Use this to brief which PHA currently carries the largest recorded {office_label} workload.",
        ],
        [
            "PHA coverage",
            f"{_percent_label(captured_records, total_records)} of collected rows have a recognised PHA/province.",
            "Clean rows in the review group before using the report for final PHA-level workforce allocation.",
        ],
        [
            "Activity mix",
            top_activity,
            "Compare practising, provisional, full-licence, workforce, and payment rows before treating totals as current staff numbers.",
        ],
        [
            "Cadre mix",
            top_cadre,
            "Use this to identify which professional category is driving the scoped PHA activity.",
        ],
        [
            "Age distribution",
            top_age_band,
            "Use this to assess workforce age shape and flag missing date-of-birth rows before final reporting.",
        ],
        [
            "Facility evidence",
            top_facility,
            "Use the facility/organisation breakdown to estimate captured workers attached to each facility within the authorised scope.",
        ],
        [
            "Training institute pipeline",
            top_institution,
            "Use the institution breakdown to see which schools or institutes the collected workforce records finished from.",
        ],
        [
            "Competency status",
            top_competency_status,
            "Use this as an import-lifecycle signal; verify official competency decisions before licensing action.",
        ],
        [
            "Licence status",
            top_licence_status,
            "Use this to distinguish current practising licence rows from provisional, full, temporary, payment, and workforce-listing rows.",
        ],
    ]

    return {
        "summary_rows": summary_rows,
        "analysis_rows": analysis_rows,
        "rows": rows,
        "chart_rows": [row for row in rows if row["pha"] != PHA_REVIEW_LABEL][:10] or rows[:10],
        "record_type_chart_rows": [
            {"label": _record_type_label(key), "count": value}
            for key, value in sorted(record_type_totals.items(), key=lambda item: (-item[1], _record_type_label(item[0])))
        ],
        "cadre_chart_rows": [
            {"label": label, "count": value}
            for label, value in sorted(cadre_totals.items(), key=lambda item: (-item[1], item[0]))[:8]
        ],
        "age_chart_rows": [
            {"label": label, "count": age_totals.get(label, 0)}
            for label in AGE_BAND_ORDER
            if age_totals.get(label, 0)
        ],
        "facility_rows": facility_rows,
        "institution_rows": institution_rows,
        "licence_status_rows": _sorted_counter_rows(licence_status_totals),
        "competency_status_rows": _sorted_counter_rows(competency_status_totals),
    }


def _build_medical_pha_statistics(records):
    return _build_scoped_pha_statistics(records, "medical")


def _build_nursing_pha_statistics(records):
    return _build_scoped_pha_statistics(records, "nursing")


def _registry_models_for_office(office_key):
    if office_key == "medical":
        return [
            ("Medical Doctors", MedicalDoctor),
            ("Community Health Workers", CommunityHealthWorker),
        ]
    return [
        ("Registered Nurses", NursingProfessional),
        ("Midwives", Midwife),
        ("Nurse Aides", NurseAide),
        ("Graduands", HealthStudent),
    ]


def _format_timestamp(value):
    if not value:
        return ""
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime("%Y-%m-%d %H:%M")


def _build_guide_rows():
    return [
        [
            "Read this workbook in order",
            "Start with Executive Summary, then How To Read, then the office Overview sheet, and only after that move into Monthly, Yearly, Mix, and Admin tabs.",
            "This order helps leadership understand the source, the meaning, and the corrected totals before looking at detailed tables.",
        ],
        [
            "Current Registry Totals",
            "These are current live person counts from the main registry tables such as Midwife, NursingProfessional, MedicalDoctor, and CHW.",
            "Use this section when management asks how many people are currently in the live registry.",
        ],
        [
            "Imported Record Rows",
            "These are row-level operational records from PracticingLicenseRecord, including full-licence applicants, approved full licences, practising licence, provisional, temporary, workforce listing, and payment rows.",
            "This is not the same as current people because one person may contribute more than one imported row over time.",
        ],
        [
            "Monthly Analytics",
            "Each month is grouped from issued_date, payment_date, or created_at when no issue/payment date exists.",
            "Use this to explain the monthly trend of records processed or imported.",
        ],
        [
            "Unique People",
            "This is a distinct count using registration number, practitioner number, or full name within each month.",
            "This helps separate people counts from raw transaction row counts.",
        ],
        [
            "Applications By Status",
            "These counts come from the Application table and are filtered by office-specific form codes.",
            "Use this to explain how many submissions are pending, approved, or rejected.",
        ],
        [
            "Recent Import Batches",
            "These identify the last source file, source kind, completion date, and row volumes loaded into the system.",
            "Use this when management asks where the data came from and how recent it is.",
        ],
        [
            "Live Update vs Source Date",
            "A live registry count can be updated after import because staff may clean or edit records in the main tables.",
            "Explain the source month separately from the latest live update timestamp so management sees both dates clearly.",
        ],
        [
            "Example: Midwives",
            "The dashboard figure 2015 comes from Midwife.objects.count() in the live registry, not from a single April worksheet total.",
            "Use the office overview sheet to show the source file, latest import date, and the live table calculation behind the total.",
        ],
        [
            "Corrected Historical Totals",
            "If older exports were generated before duplicate cleansing or before office scoping was corrected, those totals may appear higher than the current report.",
            "Treat the current report as the corrected version and use the cleansing notes to explain why older totals changed.",
        ],
        [
            "Current Registry People vs Imported Record Rows",
            "Current Registry People are live people records. Imported Record Rows are historical activity rows such as renewals, provisional entries, workforce listings, and other imported transactions.",
            "Do not add these two together. They answer different questions.",
        ],
        [
            "Application Status Totals",
            "Approved, Pending, and Rejected come from the live Application table, filtered only to the selected office scope.",
            "Use these to explain the current workflow backlog and approval status, not historical import volume.",
        ],
    ]


def _build_workbook_navigation_rows():
    return [
        ["1", "Executive Summary", "High-level headline figures for the selected office.", "Use this page first for briefing notes and management summaries."],
        ["2", "How To Read", "Definitions and interpretation guidance for each type of statistic.", "Use this when explaining the figures to management or the Minister."],
        ["3", "Overview", "Live registry counts, corrected imported totals, source file details, and cleansing notes.", "Use this sheet to explain where the numbers came from and why they are valid."],
        ["4", "Monthly", "Detailed month-by-month history of imported activity rows.", "Use this to explain monthly trends and movement."],
        ["5", "Yearly", "Year-by-year imported activity totals.", "Use this for longer historical trend reporting."],
        ["6", "Mix", "Record-type and category mix tables/charts.", "Use this to explain what type of activity makes up the total."],
        ["7", "Admin", "Applications by status and recent import batch details.", "Use this to explain workflow status and the latest source loads."],
    ]


def _source_sheet_summary(rows, limit=4):
    if not rows:
        return "No workbook sheet details captured"
    return ", ".join(
        f"{row['sheet_name'].strip()} ({row['imported_rows']} rows)"
        for row in rows[:limit]
    )


def _build_comparison_rows(data):
    latest_batch = data.get("latest_batch_row") or {}
    latest_source_file = latest_batch.get("source_file_name") or "Not captured"
    latest_completed = latest_batch.get("completed_at") or "Not captured"
    recent_sheets = _source_sheet_summary(data.get("source_sheet_rows", []))
    difference = data["total_records"] - data["current_registry_total"]
    return [
        [
            "Current Registry People",
            data["current_registry_total"],
            "Current live person records stored in the main registry tables for this office.",
        ],
        [
            "Imported Record Rows",
            data["total_records"],
            "Operational/import rows from PracticingLicenseRecord. One person can contribute more than one row over time.",
        ],
        [
            "Difference Between Rows and People",
            difference,
            "This difference is expected because renewals, payments, workforce entries, and historical records increase row counts.",
        ],
        [
            "Latest Completed Import",
            latest_completed,
            f"Most recent completed source load for this office from {latest_source_file}.",
        ],
        [
            "Recent Source Sheets",
            recent_sheets,
            "Recent workbook tabs that fed the latest completed import batch.",
        ],
    ]


def _build_registry_explanation_rows(data):
    latest_batch = data.get("latest_batch_row") or {}
    latest_source_file = latest_batch.get("source_file_name") or "Not captured"
    latest_completed = latest_batch.get("completed_at") or "Not captured"
    recent_sheets = _source_sheet_summary(data.get("source_sheet_rows", []))
    rows = []
    for row in data["current_registry_rows"]:
        rows.append([
            row["label"],
            row["current_count"],
            row["active_count"],
            row["source_model"],
            f"{row['source_model']}.objects.count()",
            row["latest_updated"],
            latest_completed,
            latest_source_file,
            recent_sheets,
        ])
    return rows


def _build_management_answer_rows(data):
    latest_batch = data.get("latest_batch_row") or {}
    recent_sheets = _source_sheet_summary(data.get("source_sheet_rows", []))
    rows = [
        [
            "Where did this office's report data come from?",
            "From the live registry tables, the imported workbook batches, the application table, and the practising licence record table.",
            f"Latest completed source file: {latest_batch.get('source_file_name') or 'Not captured'} on {latest_batch.get('completed_at') or 'Not captured'}.",
        ],
        [
            "What is the most recent source period shown here?",
            recent_sheets,
            "Look for the latest month-named workbook tab in the recent source sheets list.",
        ],
    ]
    for row in data["current_registry_rows"]:
        rows.append([
            f"How was the current {row['label']} total calculated?",
            f"{row['current_count']} current records in the live registry.",
            f"Counted directly from the {row['source_model']} table. Latest live update recorded at {row['latest_updated'] or 'Not captured'}.",
        ])
    return rows


def _latest_duplicate_cleanup_summary():
    reports_dir = Path(__file__).resolve().parents[2] / "docs" / "reports"
    if not reports_dir.exists():
        return None
    candidates = sorted(reports_dir.glob("duplicate_cleanup_report_*.json"), reverse=True)
    for path in candidates:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
    return None


def _record_type_count_map(data):
    return {row["record_type"]: row["count"] for row in data.get("record_type_rows", [])}


def _application_status_count_map(data):
    return {row["status"]: row["count"] for row in data.get("application_rows", [])}


def _build_cleansing_rows(data, cleanup_summary=None):
    rows = [
        [
            "Current Nursing Council analytics scope",
            "Only Nursing Council target models are counted here: registered nurses, midwives, nurse aides, and graduands.",
            "This excludes Medical Board and CHW records from the Nursing Council monthly analytics totals.",
        ],
    ]
    if cleanup_summary:
        rows.extend([
            [
                "Exact duplicate groups identified in imported history",
                cleanup_summary.get("exact_duplicate_group_count", ""),
                "These were exact repeated imported rows found in the spreadsheet history table before cleanup.",
            ],
            [
                "Exact duplicate imported rows deleted",
                cleanup_summary.get("exact_duplicate_rows_deleted", ""),
                "Only imported historical duplicates were removed. No live practitioner registry rows were deleted.",
            ],
            [
                "Imported history rows remaining after cleanup",
                cleanup_summary.get("practicing_license_record_total", ""),
                "This is the current size of the imported historical backend after duplicate cleansing.",
            ],
            [
                "Pending duplicate review queue after cleanup",
                cleanup_summary.get("pending_review_queue_after", ""),
                "These are remaining suspicious groups for registrar/admin review rather than automatic deletion.",
            ],
        ])
    rows.append(
        [
            "Why some older reports may look higher",
            "Older generated reports may have been created before duplicate cleansing or before the Nursing Council scope was tightened.",
            "Use the current corrected record activity totals below when preparing management or ministerial submissions.",
        ]
    )
    return rows


def _build_nursing_correction_rows(data):
    record_counts = _record_type_count_map(data)
    application_counts = _application_status_count_map(data)
    return [
        [
            "Approved Nursing Council applications",
            application_counts.get("approved", 0),
            "Counted from the live Application table using Nursing Council form codes only.",
        ],
        [
            "Pending Nursing Council applications",
            application_counts.get("pending", 0),
            "Counted from the live Application table using Nursing Council form codes only.",
        ],
        [
            "Rejected Nursing Council applications",
            application_counts.get("rejected", 0),
            "Counted from the live Application table using Nursing Council form codes only.",
        ],
        [
            "Full registration activity rows",
            record_counts.get("full", 0),
            "Counted from PracticingLicenseRecord for Nursing Council target models after duplicate cleansing.",
        ],
        [
            "Practising licence activity rows",
            record_counts.get("practicing_license", 0),
            "Counted from PracticingLicenseRecord for Nursing Council target models after duplicate cleansing.",
        ],
        [
            "Provisional activity rows",
            record_counts.get("provisional", 0),
            "Counted from PracticingLicenseRecord for Nursing Council target models after duplicate cleansing.",
        ],
        [
            "Temporary activity rows",
            record_counts.get("temporary", 0),
            "Counted from PracticingLicenseRecord for Nursing Council target models after duplicate cleansing.",
        ],
        [
            "Workforce listing activity rows",
            record_counts.get("workforce_listing", 0),
            "Counted from PracticingLicenseRecord for Nursing Council target models after duplicate cleansing.",
        ],
        [
            "Current corrected Nursing Council imported activity total",
            data.get("total_records", 0),
            "This is the corrected current Nursing Council analytics total used for monthly reporting.",
        ],
    ]


def _report_activity_queryset(office_key):
    records = PracticingLicenseRecord.objects.filter(target_model__in=_office_config(office_key)["targets"])
    if office_key == "nursing":
        records = records.exclude(batch__source_kind__startswith="medical")
    else:
        records = records.exclude(batch__source_kind__startswith="nursing")
    return records


def build_monthly_analytics_payload(office=None):
    office_keys = _normalize_office_selection(office)
    offices = {}
    for office_key in office_keys:
        config = _office_config(office_key)
        records = list(
            _report_activity_queryset(office_key)
            .order_by("record_year", "issued_date", "created_at")
        )
        monthly = defaultdict(lambda: {
            "month": "",
            "full": 0,
            "practicing_license": 0,
            "provisional": 0,
            "temporary": 0,
            "workforce_listing": 0,
            "payment": 0,
            "total_records": 0,
            "unique_people": set(),
        })
        yearly = defaultdict(lambda: {
            "year": "",
            "full": 0,
            "practicing_license": 0,
            "provisional": 0,
            "temporary": 0,
            "workforce_listing": 0,
            "payment": 0,
            "total_records": 0,
        })

        for record in records:
            month = _month_key(record)
            year = record.record_year or int(month[:4])
            person_key = record.registration_no or record.practitioner_number or record.full_name
            monthly[month]["month"] = month
            monthly[month][record.record_type] = monthly[month].get(record.record_type, 0) + 1
            monthly[month]["total_records"] += 1
            if person_key:
                monthly[month]["unique_people"].add(person_key)
            yearly[year]["year"] = year
            yearly[year][record.record_type] = yearly[year].get(record.record_type, 0) + 1
            yearly[year]["total_records"] += 1

        monthly_rows = []
        for row in sorted(monthly.values(), key=lambda item: item["month"]):
            row = dict(row)
            row["unique_people"] = len(row["unique_people"])
            monthly_rows.append(row)

        yearly_rows = [dict(row) for row in sorted(yearly.values(), key=lambda item: item["year"])]
        record_type_rows = list(
            _report_activity_queryset(office_key)
            .values("record_type")
            .annotate(count=Count("id"))
            .order_by("record_type")
        )
        application_rows = list(
            Application.objects.filter(form_code__in=config["forms"])
            .values("status")
            .annotate(count=Count("id"))
            .order_by("status")
        )
        batch_queryset = DataImportBatch.objects.filter(source_kind__in=config["batch_kinds"])
        batch_rows = list(
            batch_queryset
            .values("id", "source_file_name", "source_kind", "status", "processed_rows", "total_rows", "completed_at")
            .order_by("-started_at")[:10]
        )
        latest_batch = batch_queryset.filter(status="completed").order_by("-completed_at", "-started_at").first()
        source_sheet_rows = []
        if latest_batch:
            source_sheet_rows = list(
                ImportedWorkbookSheet.objects.filter(batch=latest_batch)
                .values("sheet_name", "sheet_type", "status", "imported_rows", "skipped_rows")
                .order_by("id")[:20]
            )

        current_registry_rows = []
        current_registry_total = 0
        for label, model in _registry_models_for_office(office_key):
            current_count = model.objects.count()
            active_count = model.objects.filter(is_active=True).count()
            latest_updated = model.objects.order_by("-updated_at").values_list("updated_at", flat=True).first()
            current_registry_total += current_count
            current_registry_rows.append({
                "label": label,
                "current_count": current_count,
                "active_count": active_count,
                "latest_updated": _format_timestamp(latest_updated),
                "source_model": model.__name__,
            })

        office_payload = {
            "label": config["label"],
            "total_records": len(records),
            "current_registry_total": current_registry_total,
            "current_registry_rows": current_registry_rows,
            "monthly_rows": monthly_rows,
            "yearly_rows": yearly_rows,
            "record_type_rows": record_type_rows,
            "category_rows": _count_by(records, "category"),
            "province_rows": _count_by(records, "province"),
            "application_rows": application_rows,
            "batch_rows": batch_rows,
            "latest_batch_row": {
                "id": latest_batch.id,
                "source_file_name": latest_batch.source_file_name,
                "source_kind": latest_batch.source_kind,
                "status": latest_batch.status,
                "processed_rows": latest_batch.processed_rows,
                "total_rows": latest_batch.total_rows,
                "completed_at": _format_timestamp(latest_batch.completed_at),
                "started_at": _format_timestamp(latest_batch.started_at),
                "summary": latest_batch.summary,
            } if latest_batch else None,
            "source_sheet_rows": source_sheet_rows,
        }
        if office_key == "medical":
            office_payload["pha_statistics"] = _build_medical_pha_statistics(records)
            office_payload["medical_source_coverage"] = build_medical_source_coverage()
        if office_key == "nursing":
            office_payload["pha_statistics"] = _build_nursing_pha_statistics(records)
            office_payload["nursing_source_coverage"] = build_nursing_source_coverage()
        offices[office_key] = office_payload

    offices["combined"] = {"generated_on": date.today().strftime("%d %b %Y")}
    if len(office_keys) > 1:
        offices["combined"].update({
            "duplicate_reviews": DuplicateReviewQueue.objects.count(),
            "open_missing_reviews": MissingDataReview.objects.exclude(status="resolved").count(),
        })
    return offices


def _append_table(ws, title, headers, rows, *, freeze=True, auto_filter=True, spacer_rows=1):
    ws.append([title])
    title_row = ws.max_row
    ws.merge_cells(start_row=title_row, start_column=1, end_row=title_row, end_column=max(1, len(headers)))
    ws.cell(title_row, 1).font = Font(bold=True, size=14, color=GOV_NAVY)
    ws.cell(title_row, 1).fill = PatternFill("solid", fgColor=GOV_LIGHT)
    ws.cell(title_row, 1).alignment = Alignment(vertical="center")
    ws.row_dimensions[title_row].height = 24
    ws.append(headers)
    header_row = ws.max_row
    thin_border = Border(
        left=Side(style="thin", color=GOV_BORDER),
        right=Side(style="thin", color=GOV_BORDER),
        top=Side(style="thin", color=GOV_BORDER),
        bottom=Side(style="thin", color=GOV_BORDER),
    )
    for cell in ws[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=GOV_GREEN)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = thin_border
            if isinstance(cell.value, Decimal):
                cell.number_format = '#,##0.00'
            elif isinstance(cell.value, int):
                cell.number_format = '#,##0'
            text_length = len(str(cell.value or ""))
            if text_length > 100:
                ws.row_dimensions[cell.row].height = max(ws.row_dimensions[cell.row].height or 15, 48)
            elif text_length > 55:
                ws.row_dimensions[cell.row].height = max(ws.row_dimensions[cell.row].height or 15, 32)
    for column_cells in ws.columns:
        max_length = max(len(str(cell.value or "")) for cell in column_cells)
        ws.column_dimensions[get_column_letter(column_cells[0].column)].width = min(max(max_length + 2, 12), 36)
    if freeze and not ws.freeze_panes:
        ws.freeze_panes = ws.cell(header_row + 1, 1).coordinate
    if auto_filter:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{ws.max_row}"
    end_row = ws.max_row
    for _ in range(spacer_rows):
        ws.append([])
    return header_row, end_row


def _style_sheet(ws, tab_color=GOV_GREEN):
    ws.sheet_properties.tabColor = tab_color
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25
    ws.page_margins.top = 0.45
    ws.page_margins.bottom = 0.45
    ws.oddHeader.center.text = "&BNational Department of Health - Workforce Registry&B"
    ws.oddFooter.center.text = "Confidential Registry Analytics | Page &P of &N"


def _add_workbook_banner(ws, subtitle):
    ws.insert_rows(1, 4)
    logo_path = _ndoh_logo_path()
    if logo_path and OpenPyxlImage:
        try:
            logo = OpenPyxlImage(str(logo_path))
            logo.width = 52
            logo.height = 52
            ws.add_image(logo, "A1")
        except Exception:
            pass
    ws.merge_cells("A1:I1")
    ws["A1"] = "NATIONAL DEPARTMENT OF HEALTH"
    ws["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    ws["A1"].fill = PatternFill("solid", fgColor=GOV_NAVY)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.merge_cells("A2:I2")
    ws["A2"] = "Workforce Online Registration System"
    ws["A2"].font = Font(bold=True, size=12, color=GOV_NAVY)
    ws["A2"].alignment = Alignment(horizontal="center")
    ws.merge_cells("A3:I3")
    ws["A3"] = subtitle
    ws["A3"].font = Font(italic=True, size=10, color=GOV_GOLD)
    ws["A3"].alignment = Alignment(horizontal="center")


def _add_line_chart(ws, title, min_row, max_row, data_cols, anchor):
    if max_row <= min_row:
        return
    chart = LineChart()
    chart.title = title
    chart.y_axis.title = "Count"
    chart.x_axis.title = "Month"
    for col in data_cols:
        data = Reference(ws, min_col=col, min_row=min_row, max_row=max_row)
        chart.add_data(data, titles_from_data=True)
    categories = Reference(ws, min_col=1, min_row=min_row + 1, max_row=max_row)
    chart.set_categories(categories)
    chart.height = 8
    chart.width = 18
    ws.add_chart(chart, anchor)


def _add_bar_chart(ws, title, min_row, max_row, data_col, anchor):
    if max_row <= min_row:
        return
    chart = BarChart()
    chart.title = title
    chart.y_axis.title = "Count"
    data = Reference(ws, min_col=data_col, min_row=min_row, max_row=max_row)
    cats = Reference(ws, min_col=1, min_row=min_row + 1, max_row=max_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.height = 8
    chart.width = 14
    ws.add_chart(chart, anchor)


def _add_pie_chart(ws, title, min_row, max_row, data_col, anchor):
    if max_row <= min_row:
        return
    chart = PieChart()
    chart.title = title
    data = Reference(ws, min_col=data_col, min_row=min_row, max_row=max_row)
    labels = Reference(ws, min_col=1, min_row=min_row + 1, max_row=max_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(labels)
    chart.height = 8
    chart.width = 12
    ws.add_chart(chart, anchor)


def _clean_report_text(value, default="Not captured"):
    text = str(value or "").strip()
    return text if text else default


def _title_report_label(value, default="Not captured"):
    text = _clean_report_text(value, default="")
    if not text:
        return default
    return text.replace("_", " ").title()


def _excel_datetime(value):
    if not value:
        return None
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.replace(tzinfo=None)


def _counter_rows(counter, *, limit=None):
    items = sorted(counter.items(), key=lambda item: (-item[1], str(item[0])))
    if limit:
        items = items[:limit]
    return [[label, count] for label, count in items]


def _nurse_full_name(nurse):
    return " ".join(
        part
        for part in [
            _clean_report_text(getattr(nurse, "first_name", ""), ""),
            _clean_report_text(getattr(nurse, "middle_name", ""), ""),
            _clean_report_text(getattr(nurse, "last_name", ""), ""),
        ]
        if part
    )


def _nurse_license_status(nurse, today):
    expiry = getattr(nurse, "license_expiry_date", None)
    if not expiry:
        return "No expiry captured"
    if expiry < today:
        return "Expired"
    if expiry <= today + timedelta(days=90):
        return "Expires within 90 days"
    return "Current"


def _append_large_excel_table(ws, title, headers, rows, table_name):
    ws.append([title])
    title_row = ws.max_row
    ws.merge_cells(start_row=title_row, start_column=1, end_row=title_row, end_column=len(headers))
    ws.cell(title_row, 1).font = Font(bold=True, size=14, color=GOV_NAVY)
    ws.cell(title_row, 1).fill = PatternFill("solid", fgColor=GOV_LIGHT)
    ws.cell(title_row, 1).alignment = Alignment(vertical="center")
    ws.append(headers)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=GOV_GREEN)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in rows:
        ws.append(row)
    ws.freeze_panes = ws.cell(header_row + 1, 1).coordinate
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{max(header_row, ws.max_row)}"
    if ws.max_row > header_row:
        table = ExcelTable(
            displayName=table_name,
            ref=f"A{header_row}:{get_column_letter(len(headers))}{ws.max_row}",
        )
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(table)
    widths = {
        1: 26,
        2: 16,
        3: 18,
        4: 14,
        5: 16,
        6: 16,
        7: 18,
        8: 18,
        9: 20,
        10: 16,
        11: 18,
        12: 18,
        13: 16,
        14: 18,
        15: 24,
        16: 24,
    }
    for column, width in widths.items():
        ws.column_dimensions[get_column_letter(column)].width = width
    return header_row, ws.max_row


def build_registered_nurses_excel(generated_by=None):
    today = timezone.localdate()
    generated_at = timezone.localtime(timezone.now())
    generated_by_label = getattr(generated_by, "get_username", lambda: "")() or "System"
    nurse_queryset = (
        NursingProfessional.objects
        .select_related("cadre")
        .order_by("last_name", "first_name", "registration_no")
    )

    data_rows = []
    province_counts = defaultdict(int)
    applicant_type_counts = defaultdict(int)
    gender_counts = defaultdict(int)
    cadre_counts = defaultdict(int)
    licence_status_counts = defaultdict(int)
    status_counts = defaultdict(int)
    quality_counts = defaultdict(int)
    latest_update = None

    for nurse in nurse_queryset.iterator(chunk_size=1000):
        full_name = _nurse_full_name(nurse) or "Name not captured"
        registration_no = _clean_report_text(getattr(nurse, "registration_no", ""), "")
        registration_number = _clean_report_text(getattr(nurse, "registration_number", ""), "")
        gender = _title_report_label(getattr(nurse, "gender", ""))
        applicant_type = _title_report_label(getattr(nurse, "applicant_type", ""))
        province = _clean_report_text(getattr(nurse, "province", ""))
        if province == "Not captured":
            quality_counts["Missing province"] += 1
        cadre = _clean_report_text(getattr(getattr(nurse, "cadre", None), "name", ""))
        qualification = _clean_report_text(getattr(nurse, "qualification_level", ""))
        email = _clean_report_text(getattr(nurse, "email", ""), "")
        phone = _clean_report_text(getattr(nurse, "primary_phone", ""), "")
        licence_status = _nurse_license_status(nurse, today)
        registry_status = "Active" if getattr(nurse, "is_active", False) else "Inactive"
        issued_date = getattr(nurse, "date_issued", None)
        expiry_date = getattr(nurse, "license_expiry_date", None)
        updated_at = getattr(nurse, "updated_at", None)
        if updated_at and (latest_update is None or updated_at > latest_update):
            latest_update = updated_at

        if not registration_no and not registration_number:
            quality_counts["Missing registration identifier"] += 1
        if not email:
            quality_counts["Missing email"] += 1
        if not phone:
            quality_counts["Missing phone"] += 1
        if not expiry_date:
            quality_counts["Missing licence expiry"] += 1
        if licence_status == "Expired":
            quality_counts["Expired licence"] += 1

        province_counts[province] += 1
        applicant_type_counts[applicant_type] += 1
        gender_counts[gender] += 1
        cadre_counts[cadre] += 1
        licence_status_counts[licence_status] += 1
        status_counts[registry_status] += 1

        data_rows.append([
            full_name,
            registration_no,
            registration_number,
            gender,
            applicant_type,
            province,
            cadre,
            qualification,
            registry_status,
            licence_status,
            issued_date,
            expiry_date,
            email,
            phone,
            _excel_datetime(getattr(nurse, "created_at", None)),
            _excel_datetime(updated_at),
        ])

    total_records = len(data_rows)
    active_count = status_counts.get("Active", 0)
    inactive_count = status_counts.get("Inactive", 0)
    duplicate_content_type = ContentType.objects.get_for_model(NursingProfessional)
    pending_duplicate_reviews = DuplicateReviewQueue.objects.filter(
        content_type=duplicate_content_type,
        status="pending",
    ).count()
    open_missing_reviews = MissingDataReview.objects.filter(
        content_type=duplicate_content_type,
    ).exclude(status="resolved").count()

    wb = Workbook()
    wb.properties.title = "Nursing Council Registered Nurses Analytics Report"
    wb.properties.subject = "Registered nurses export with analytics, guide, charts, and data tables"
    wb.properties.creator = "NDOH Workforce Online Registration System"

    guide = wb.active
    guide.title = "Read Me First"
    _style_sheet(guide, GOV_GREEN)
    _add_workbook_banner(guide, "How To Read The Registered Nurses Analytics Workbook")
    _append_table(
        guide,
        "Workbook Navigation",
        ["Sheet", "What It Contains", "How To Use It"],
        [
            ["Executive Summary", "Key totals, data-quality warnings, and source notes.", "Start here for registrar and management briefing."],
            ["Charts", "Visual summaries by province, licence status, applicant type, gender, and data completeness.", "Use for quick explanation in meetings."],
            ["Registered Nurses", "The full exported NursingProfessional register rows.", "Filter, sort, and review individual records in Excel."],
            ["Data Quality", "Missing identifiers, contact gaps, expired licences, and remaining review queues.", "Use before sharing or making official decisions."],
            ["Source Notes", "Definitions, limitations, and audit explanation.", "Use this wording when explaining the workbook to non-technical users."],
        ],
        freeze=False,
        auto_filter=False,
    )
    _append_table(
        guide,
        "Reading Guidance",
        ["Question", "Answer"],
        [
            ["Is this a raw CSV export?", "No. This is an Excel analytics workbook with formatted tables, filters, charts, and explanation notes."],
            ["What does the total count mean?", "It is a live NursingProfessional table count at the time of export, not a historical imported-row count."],
            ["Can these figures be used as final official workforce figures?", "Use them with the data-quality notes. Remaining missing-data and duplicate-review queues should be closed before final publication."],
            ["Why are some fields marked Not captured?", "Those fields are blank in the current database record and require follow-up or cleansing."],
        ],
        freeze=False,
        auto_filter=False,
    )

    summary = wb.create_sheet("Executive Summary")
    _style_sheet(summary, GOV_NAVY)
    _add_workbook_banner(summary, "Registered Nurses Export - Executive Summary")
    latest_update_label = ""
    if latest_update:
        latest_update_label = timezone.localtime(latest_update).strftime("%Y-%m-%d %H:%M")
    _append_table(
        summary,
        "Report Control",
        ["Control", "Value", "Explanation"],
        [
            ["Generated at", generated_at.strftime("%Y-%m-%d %H:%M %Z"), "Timestamp from the backend server."],
            ["Generated by", generated_by_label, "Authenticated user who requested the export."],
            ["Office scope", "Nursing Council", "This report is limited to Nursing Council registered nurse records."],
            ["Source table", "apps.workforce.NursingProfessional", "Live registry table used for the exported rows."],
            ["Latest record update", latest_update_label or "Not available", "Latest updated_at value found in the exported rows."],
            ["Count type", "Live people records", "This is not a source spreadsheet row count."],
        ],
        freeze=False,
        auto_filter=False,
    )
    _append_table(
        summary,
        "Key Metrics",
        ["Metric", "Value", "How To Explain It"],
        [
            ["Total registered nurse rows", total_records, "All NursingProfessional records included in this export."],
            ["Active records", active_count, "Records currently marked active in the registry."],
            ["Inactive records", inactive_count, "Records currently marked inactive in the registry."],
            ["Current licences", licence_status_counts.get("Current", 0), "Records with a captured expiry date more than 90 days ahead."],
            ["Expiring within 90 days", licence_status_counts.get("Expires within 90 days", 0), "Records needing renewal follow-up soon."],
            ["Expired licences", licence_status_counts.get("Expired", 0), "Records with captured expiry dates before the export date."],
            ["No expiry captured", licence_status_counts.get("No expiry captured", 0), "Records missing licence-expiry evidence."],
            ["Pending duplicate reviews", pending_duplicate_reviews, "Open duplicate-review queue items tied to nurse records."],
            ["Open missing-data reviews", open_missing_reviews, "Missing-data review items tied to nurse records."],
        ],
        freeze=False,
        auto_filter=False,
    )

    charts = wb.create_sheet("Charts")
    _style_sheet(charts, GOV_GREEN)
    _add_workbook_banner(charts, "Registered Nurses Charts")
    province_header, province_end = _append_table(
        charts,
        "Top Provinces",
        ["Province", "Nurse Records"],
        _counter_rows(province_counts, limit=15),
        freeze=False,
        auto_filter=False,
    )
    applicant_header, applicant_end = _append_table(
        charts,
        "Applicant Type",
        ["Applicant Type", "Nurse Records"],
        _counter_rows(applicant_type_counts),
        freeze=False,
        auto_filter=False,
    )
    gender_header, gender_end = _append_table(
        charts,
        "Gender",
        ["Gender", "Nurse Records"],
        _counter_rows(gender_counts),
        freeze=False,
        auto_filter=False,
    )
    licence_header, licence_end = _append_table(
        charts,
        "Licence Status",
        ["Licence Status", "Nurse Records"],
        _counter_rows(licence_status_counts),
        freeze=False,
        auto_filter=False,
    )
    _add_bar_chart(charts, "Top Provinces by Nurse Records", province_header, province_end, 2, "E6")
    _add_pie_chart(charts, "Licence Status Mix", licence_header, licence_end, 2, "E23")
    _add_pie_chart(charts, "Applicant Type Mix", applicant_header, applicant_end, 2, "N6")
    _add_bar_chart(charts, "Gender Distribution", gender_header, gender_end, 2, "N23")

    data = wb.create_sheet("Registered Nurses")
    _style_sheet(data, GOV_GREEN)
    data_headers = [
        "Full Name",
        "Registration No.",
        "Registration Number",
        "Gender",
        "Applicant Type",
        "Province",
        "Cadre",
        "Qualification Level",
        "Registry Status",
        "Licence Status",
        "Date Issued",
        "Licence Expiry Date",
        "Email",
        "Primary Phone",
        "Created At",
        "Updated At",
    ]
    _append_large_excel_table(
        data,
        "Registered Nurses - Full Export",
        data_headers,
        data_rows,
        "RegisteredNursesTable",
    )

    quality = wb.create_sheet("Data Quality")
    _style_sheet(quality, GOV_GOLD)
    _add_workbook_banner(quality, "Registered Nurses Data Quality Guide")
    completeness_rows = [
        ["Registration identifier", total_records - quality_counts.get("Missing registration identifier", 0), quality_counts.get("Missing registration identifier", 0), "Registration No. or Registration Number"],
        ["Email", total_records - quality_counts.get("Missing email", 0), quality_counts.get("Missing email", 0), "Email field"],
        ["Phone", total_records - quality_counts.get("Missing phone", 0), quality_counts.get("Missing phone", 0), "Primary phone field"],
        ["Province", total_records - quality_counts.get("Missing province", 0), quality_counts.get("Missing province", 0), "Province field"],
        ["Licence expiry", total_records - quality_counts.get("Missing licence expiry", 0), quality_counts.get("Missing licence expiry", 0), "Licence expiry date field"],
    ]
    completeness_rows = [
        row + [round((row[1] / total_records) * 100, 1) if total_records else 0]
        for row in completeness_rows
    ]
    completeness_header, completeness_end = _append_table(
        quality,
        "Data Completeness",
        ["Field", "Captured", "Missing", "Source Field", "Coverage %"],
        completeness_rows,
        freeze=False,
        auto_filter=False,
    )
    _append_table(
        quality,
        "Quality Flags",
        ["Issue", "Records Affected", "Recommended Action"],
        [
            ["Missing registration identifier", quality_counts.get("Missing registration identifier", 0), "Review before using as a definitive professional identity list."],
            ["Missing email", quality_counts.get("Missing email", 0), "Collect contact details before electronic notices are issued."],
            ["Missing phone", quality_counts.get("Missing phone", 0), "Collect contact details before SMS or phone follow-up."],
            ["Missing province", quality_counts.get("Missing province", 0), "Cleanse location data for workforce planning by province."],
            ["Expired licence", quality_counts.get("Expired licence", 0), "Route for renewal or status review before publishing as current workforce."],
            ["Pending duplicate reviews", pending_duplicate_reviews, "Close duplicate review queue before final official reporting."],
            ["Open missing-data reviews", open_missing_reviews, "Close missing-data review queue before final official reporting."],
        ],
        freeze=False,
        auto_filter=False,
    )
    _add_bar_chart(quality, "Captured Fields by Data Element", completeness_header, completeness_end, 2, "G6")

    notes = wb.create_sheet("Source Notes")
    _style_sheet(notes, GOV_NAVY)
    _add_workbook_banner(notes, "Registered Nurses Source Notes")
    _append_table(
        notes,
        "Definitions And Limitations",
        ["Topic", "Explanation"],
        [
            ["Live people records", "The exported rows come from the NursingProfessional model and represent current database records."],
            ["Imported rows", "This workbook does not count source workbook rows as people. Historical imported-row reporting remains in monthly analytics exports."],
            ["Duplicate reviews", "Pending duplicate review counts show records that may need manual verification before final publication."],
            ["Missing fields", "Blank fields are reported as Not captured or counted in the Data Quality sheet."],
            ["Confidentiality", "The workbook is for authorised Nursing Council staff. Do not publish contact details to the public register."],
        ],
        freeze=False,
        auto_filter=False,
    )

    for worksheet in wb.worksheets:
        _style_sheet(
            worksheet,
            worksheet.sheet_properties.tabColor.rgb
            if worksheet.sheet_properties.tabColor and worksheet.sheet_properties.tabColor.type == "rgb"
            else GOV_GREEN,
        )
    wb.active = 0
    output = BytesIO()
    _append_nursing_source_excel(wb, {"nursing": {"nursing_source_coverage": build_nursing_source_coverage()}})
    wb.save(output)
    return output.getvalue()


def build_monthly_analytics_excel(office=None):
    office_keys = _normalize_office_selection(office)
    payload = build_monthly_analytics_payload(office_keys)
    cleanup_summary = _latest_duplicate_cleanup_summary()
    selected_labels = [payload[key]["label"] for key in office_keys]
    summary_subject = " and ".join(selected_labels)
    wb = Workbook()
    wb.properties.title = "NDOH Workforce Monthly Analytics Report"
    wb.properties.subject = f"{summary_subject} analytics"
    wb.properties.creator = "NDOH Workforce Online Registration System"
    guide = wb.active
    guide.title = "Read Me First"
    _style_sheet(guide, GOV_GOLD)
    _add_workbook_banner(guide, f"How To Read The Monthly Analytics Report for {summary_subject}")
    _append_table(
        guide,
        "Workbook Navigation",
        ["Step", "Sheet", "What It Contains", "How To Use It"],
        _build_workbook_navigation_rows(),
        freeze=False,
        auto_filter=False,
    )
    _append_table(
        guide,
        "How To Read The Monthly Analytics Workbook",
        ["Section", "What It Means", "How To Explain It"],
        _build_guide_rows(),
        freeze=False,
        auto_filter=True,
    )
    guide.freeze_panes = "A2"

    summary = wb.create_sheet("Executive Summary")
    summary.sheet_properties.tabColor = GOV_NAVY
    _add_workbook_banner(summary, f"Monthly Analytics Report for {summary_subject}")
    summary_rows = [
        ["Report Owner", "National Department of Health"],
        ["System", "Workforce Online Registration System"],
        ["Generated On", payload["combined"]["generated_on"]],
    ]
    for office_key in office_keys:
        summary_rows.append([f"{payload[office_key]['label']} Current Registry People", payload[office_key]["current_registry_total"]])
        summary_rows.append([f"{payload[office_key]['label']} Imported Record Rows", payload[office_key]["total_records"]])
        if payload[office_key]["latest_batch_row"]:
            summary_rows.append([f"{payload[office_key]['label']} Latest Source File", payload[office_key]["latest_batch_row"]["source_file_name"]])
            summary_rows.append([f"{payload[office_key]['label']} Latest Completed Import", payload[office_key]["latest_batch_row"]["completed_at"]])
            summary_rows.append([f"{payload[office_key]['label']} Recent Source Sheets", _source_sheet_summary(payload[office_key]["source_sheet_rows"])])
    if len(office_keys) > 1:
        summary_rows.extend([
            ["Duplicate Reviews", payload["combined"]["duplicate_reviews"]],
            ["Open Missing Data Reviews", payload["combined"]["open_missing_reviews"]],
        ])
    _append_table(summary, "NDOH Workforce Monthly Analytics Report", ["Metric", "Value"], summary_rows)

    for office_key in office_keys:
        data = payload[office_key]
        overview_ws = wb.create_sheet(f"{data['label']} Overview"[:31])
        _style_sheet(overview_ws, GOV_NAVY if office_key == "medical" else GOV_GREEN)
        _append_table(
            overview_ws,
            f"{data['label']} Current Registry Totals",
            ["Category", "Current Registry Count", "Active Count", "Latest Record Update", "Source Table"],
            [
                [row["label"], row["current_count"], row["active_count"], row["latest_updated"], row["source_model"]]
                for row in data["current_registry_rows"]
            ],
            freeze=False,
            auto_filter=False,
        )
        _append_table(
            overview_ws,
            f"{data['label']} Comparison Between Live Registry and Imported Rows",
            ["Measure", "Value", "Meaning"],
            _build_comparison_rows(data),
            freeze=False,
            auto_filter=False,
        )
        _append_table(
            overview_ws,
            f"{data['label']} How Current Totals Were Calculated",
            [
                "Category",
                "Current Count",
                "Active Count",
                "Source Table",
                "Calculation Used",
                "Latest Live Update",
                "Latest Source Import",
                "Source File",
                "Recent Source Sheets",
            ],
            _build_registry_explanation_rows(data),
            freeze=False,
            auto_filter=False,
        )
        if data["latest_batch_row"]:
            _append_table(
                overview_ws,
                f"{data['label']} Latest Data Source",
                ["Metric", "Value"],
                [
                    ["Latest Batch ID", data["latest_batch_row"]["id"]],
                    ["Source File", data["latest_batch_row"]["source_file_name"]],
                    ["Source Kind", data["latest_batch_row"]["source_kind"]],
                    ["Batch Status", data["latest_batch_row"]["status"]],
                    ["Processed Rows", data["latest_batch_row"]["processed_rows"]],
                    ["Total Rows", data["latest_batch_row"]["total_rows"]],
                    ["Completed At", data["latest_batch_row"]["completed_at"]],
                    ["Started At", data["latest_batch_row"]["started_at"]],
                ],
                freeze=False,
                auto_filter=False,
            )
            _append_table(
                overview_ws,
                f"{data['label']} Latest Source Sheets",
                ["Sheet Name", "Sheet Type", "Status", "Imported Rows", "Skipped Rows"],
                [
                    [
                        row["sheet_name"],
                        row["sheet_type"],
                        row["status"],
                        row["imported_rows"],
                        row["skipped_rows"],
                    ]
                    for row in data["source_sheet_rows"]
                ],
                freeze=False,
                auto_filter=False,
            )
        _append_table(
            overview_ws,
            f"{data['label']} Management Questions and Answers",
            ["Question", "Answer", "Evidence / Where To Check"],
            _build_management_answer_rows(data),
            freeze=False,
            auto_filter=False,
        )
        if office_key == "nursing":
            _append_table(
                overview_ws,
                "Nursing Council Data Cleansing and Corrections",
                ["Measure", "Current Value", "Explanation"],
                _build_cleansing_rows(data, cleanup_summary),
                freeze=False,
                auto_filter=False,
            )
            _append_table(
                overview_ws,
                "Nursing Council Corrected Current Statistics",
                ["Measure", "Current Total", "How It Was Calculated"],
                _build_nursing_correction_rows(data),
                freeze=False,
                auto_filter=False,
            )
        overview_ws.freeze_panes = "A2"
        overview_ws.auto_filter.ref = None
        overview_ws.sheet_view.topLeftCell = "A1"
        overview_ws.column_dimensions["A"].width = 34
        overview_ws.column_dimensions["B"].width = 22
        overview_ws.column_dimensions["C"].width = 42
        overview_ws.column_dimensions["D"].width = 22
        overview_ws.column_dimensions["E"].width = 24
        overview_ws.column_dimensions["F"].width = 20
        overview_ws.column_dimensions["G"].width = 20
        overview_ws.column_dimensions["H"].width = 28
        overview_ws.column_dimensions["I"].width = 34

        ws = wb.create_sheet(f"{data['label']} Monthly"[:31])
        _style_sheet(ws, GOV_GREEN if office_key == "nursing" else GOV_NAVY)
        monthly_rows = [
            [
                row["month"],
                row["full"],
                row["practicing_license"],
                row["provisional"],
                row["temporary"],
                row["workforce_listing"],
                row["payment"],
                row["unique_people"],
                row["total_records"],
            ]
            for row in data["monthly_rows"]
        ]
        start, end = _append_table(
            ws,
            f"{data['label']} Monthly Analytics",
            ["Month", "Full Registration", "Practising Licence", "Provisional", "Temporary", "Workforce Listing", "Payment", "Unique People", "Total Records"],
            monthly_rows,
        )
        _add_line_chart(ws, f"{data['label']} Monthly Trend", start, end, [2, 3, 8], "K3")

        yearly_ws = wb.create_sheet(f"{data['label']} Yearly"[:31])
        _style_sheet(yearly_ws, GOV_GOLD if office_key == "nursing" else GOV_NAVY)
        yearly_rows = [
            [row["year"], row["full"], row["practicing_license"], row["provisional"], row["temporary"], row["workforce_listing"], row["payment"], row["total_records"]]
            for row in data["yearly_rows"]
        ]
        y_start, y_end = _append_table(
            yearly_ws,
            f"{data['label']} Yearly Analytics",
            ["Year", "Full Registration", "Practising Licence", "Provisional", "Temporary", "Workforce Listing", "Payment", "Total Records"],
            yearly_rows,
        )
        _add_bar_chart(yearly_ws, f"{data['label']} Total Records by Year", y_start, y_end, 8, "J3")

        mix_ws = wb.create_sheet(f"{data['label']} Mix"[:31])
        _style_sheet(mix_ws, GOV_GREEN if office_key == "nursing" else GOV_GOLD)
        r_start, r_end = _append_table(
            mix_ws,
            f"{data['label']} Record Type Mix",
            ["Record Type", "Count"],
            [[row["record_type"], row["count"]] for row in data["record_type_rows"]],
        )
        _add_pie_chart(mix_ws, f"{data['label']} Record Types", r_start, r_end, 2, "D3")
        c_start, c_end = _append_table(
            mix_ws,
            f"{data['label']} Top Categories",
            ["Category", "Count"],
            data["category_rows"],
        )
        _add_bar_chart(mix_ws, f"{data['label']} Categories", c_start, c_end, 2, "D20")

        app_ws = wb.create_sheet(f"{data['label']} Admin"[:31])
        _style_sheet(app_ws, GOV_NAVY)
        _append_table(
            app_ws,
            f"{data['label']} Applications by Status",
            ["Status", "Count"],
            [[row["status"], row["count"]] for row in data["application_rows"]],
        )
        _append_table(
            app_ws,
            f"{data['label']} Recent Import Batches",
            ["Batch ID", "File", "Kind", "Status", "Processed Rows", "Total Rows", "Completed At"],
            [
                [
                    row["id"],
                    row["source_file_name"],
                    row["source_kind"],
                    row["status"],
                    row["processed_rows"],
                    row["total_rows"],
                    timezone.localtime(row["completed_at"]).strftime("%Y-%m-%d %H:%M") if row["completed_at"] else "",
                ]
                for row in data["batch_rows"]
            ],
        )

    for worksheet in wb.worksheets:
        _style_sheet(worksheet, worksheet.sheet_properties.tabColor.rgb if worksheet.sheet_properties.tabColor and worksheet.sheet_properties.tabColor.type == "rgb" else GOV_GREEN)
    wb.active = 0

    output = BytesIO()
    _append_medical_source_excel(wb, payload)
    wb.save(output)
    return output.getvalue()


def _pdf_widths(available_width, proportions):
    total = sum(proportions) or 1
    return [available_width * proportion / total for proportion in proportions]


def _pdf_table(headers, rows, available_width, col_widths=None, font_size=7):
    styles = getSampleStyleSheet()
    header_style = ParagraphStyle("Header", parent=styles["Normal"], fontSize=font_size, leading=font_size + 1, fontName="Helvetica-Bold", textColor=colors.white, alignment=1)
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=font_size, leading=font_size + 1, splitLongWords=True)
    data = [[Paragraph(str(header), header_style) for header in headers]]
    for row in rows:
        data.append([Paragraph(str("" if value is None else value), cell_style) for value in row])
    widths = col_widths or [available_width / len(headers)] * len(headers)
    table = Table(data, repeatRows=1, colWidths=widths)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{GOV_GREEN}")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor(f"#{GOV_BORDER}")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(f"#{GOV_LIGHT}")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _pdf_key_value_table(rows, available_width):
    return _pdf_table(["Metric", "Value"], rows, available_width, col_widths=_pdf_widths(available_width, [1.2, 2.8]))


def _pdf_chart_placeholder(message, available_width):
    return _pdf_table(
        ["Graph"],
        [[message]],
        available_width,
        col_widths=[available_width],
        font_size=8,
    )


def _pdf_bar_chart(title, rows, label_key, value_key, available_width, height=180):
    chart_rows = [row for row in rows if int(row.get(value_key, 0) or 0) > 0]
    if not chart_rows:
        return _pdf_chart_placeholder(f"{title}: no graphable data captured.", available_width)

    labels = [str(row.get(label_key, "") or "Not captured")[:22] for row in chart_rows]
    values = [int(row.get(value_key, 0) or 0) for row in chart_rows]
    width = min(float(available_width), 720.0)
    drawing = Drawing(width, height)
    drawing.add(String(8, height - 16, title, fontName="Helvetica-Bold", fontSize=10, fillColor=colors.HexColor(f"#{GOV_NAVY}")))

    chart = VerticalBarChart()
    chart.x = 42
    chart.y = 42
    chart.width = max(240, width - 74)
    chart.height = height - 76
    chart.data = [values]
    chart.categoryAxis.categoryNames = labels
    chart.categoryAxis.labels.fontName = "Helvetica"
    chart.categoryAxis.labels.fontSize = 6.5
    chart.categoryAxis.labels.angle = 30
    chart.categoryAxis.labels.dy = -6
    chart.valueAxis.labels.fontSize = 7
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = max(values) * 1.2 if max(values) else 1
    chart.valueAxis.valueStep = max(1, int(max(values) / 4) or 1)
    chart.bars[0].fillColor = colors.HexColor(f"#{GOV_GREEN}")
    chart.bars[0].strokeColor = colors.HexColor(f"#{GOV_NAVY}")
    drawing.add(chart)
    return drawing


def _pdf_pie_chart(title, rows, label_key, value_key, available_width, height=170):
    chart_rows = [row for row in rows if int(row.get(value_key, 0) or 0) > 0][:8]
    if not chart_rows:
        return _pdf_chart_placeholder(f"{title}: no graphable data captured.", available_width)

    labels = [str(row.get(label_key, "") or "Not captured") for row in chart_rows]
    values = [int(row.get(value_key, 0) or 0) for row in chart_rows]
    width = min(float(available_width), 540.0)
    drawing = Drawing(width, height)
    drawing.add(String(8, height - 16, title, fontName="Helvetica-Bold", fontSize=10, fillColor=colors.HexColor(f"#{GOV_NAVY}")))

    pie = Pie()
    pie.x = 22
    pie.y = 26
    pie.width = 108
    pie.height = 108
    pie.data = values
    pie.labels = [""] * len(values)
    pie.sideLabels = False
    palette = [
        colors.HexColor(f"#{GOV_GREEN}"),
        colors.HexColor(f"#{GOV_NAVY}"),
        colors.HexColor(f"#{GOV_GOLD}"),
        colors.HexColor("#4B5563"),
        colors.HexColor("#2563EB"),
        colors.HexColor("#059669"),
        colors.HexColor("#B45309"),
        colors.HexColor("#7C3AED"),
    ]
    for index, color in enumerate(palette[:len(values)]):
        pie.slices[index].fillColor = color
    drawing.add(pie)

    total = sum(values) or 1
    legend_x = 156
    legend_y = height - 42
    max_label_chars = max(12, int((width - legend_x - 78) / 4.2))
    for index, (label, value) in enumerate(zip(labels, values)):
        y = legend_y - (index * 15)
        if y < 12:
            break
        color = palette[index % len(palette)]
        display_label = label if len(label) <= max_label_chars else f"{label[:max_label_chars - 1]}..."
        percent = (value / total) * 100
        drawing.add(Rect(legend_x, y - 3, 8, 8, fillColor=color, strokeColor=color))
        drawing.add(String(
            legend_x + 12,
            y,
            f"{display_label}: {_format_count(value)} ({percent:.1f}%)",
            fontName="Helvetica",
            fontSize=7,
            fillColor=colors.HexColor(f"#{GOV_NAVY}"),
        ))
    return drawing


def _format_count(value):
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return value


def _field_is_blank_query(field_name):
    return Q(**{f"{field_name}__isnull": True}) | Q(**{field_name: ""})


def _platform_identifier_status(total, present, missing):
    if total == 0:
        return "No records"
    if missing == 0 and present == total:
        return "Complete"
    return "Needs backfill"


def _build_platform_identifier_rows(office_key, data):
    rows = []
    for label, model in _registry_models_for_office(office_key):
        queryset = model.objects.all()
        total = queryset.count()
        present = queryset.exclude(_field_is_blank_query("platform_id")).values("platform_id").distinct().count()
        missing = total - present
        legacy_both_blank = queryset.filter(
            _field_is_blank_query("registration_no"),
            _field_is_blank_query("registration_number"),
        ).count()
        rows.append([
            label,
            _format_count(total),
            _format_count(present),
            _format_count(missing),
            _format_count(legacy_both_blank),
            _platform_identifier_status(total, present, missing),
        ])

    imported_queryset = _report_activity_queryset(office_key)
    imported_total = imported_queryset.count()
    imported_present = imported_queryset.exclude(_field_is_blank_query("platform_id")).values("platform_id").distinct().count()
    imported_missing = imported_total - imported_present
    imported_legacy_both_blank = imported_queryset.filter(
        registration_no="",
        practitioner_number="",
    ).count()
    rows.append([
        f"{data['label']} imported activity rows",
        _format_count(imported_total),
        _format_count(imported_present),
        _format_count(imported_missing),
        _format_count(imported_legacy_both_blank),
        _platform_identifier_status(imported_total, imported_present, imported_missing),
    ])
    return rows


def _is_future_month(month):
    try:
        month_date = datetime.strptime(str(month), "%Y-%m").date().replace(day=1)
    except (TypeError, ValueError):
        return False
    return month_date > date.today().replace(day=1)


def _valid_month_rows(data, limit=12):
    rows = [row for row in data.get("monthly_rows", []) if not _is_future_month(row.get("month"))]
    return rows[-limit:]


def _future_month_rows(data):
    return [row for row in data.get("monthly_rows", []) if _is_future_month(row.get("month"))]


def _activity_group_count(row, *keys):
    return sum(int(row.get(key, 0) or 0) for key in keys)


def _monthly_activity_rows(rows):
    return [
        [
            row["month"],
            _format_count(row["total_records"]),
            _format_count(row["unique_people"]),
            _format_count(_activity_group_count(row, "full", "full_approved")),
            _format_count(row.get("practicing_license", 0)),
            _format_count(_activity_group_count(row, "provisional", "temporary")),
            _format_count(row.get("workforce_listing", 0)),
            _format_count(row.get("payment", 0)),
        ]
        for row in rows
    ]


def _dominant_monthly_activity(row):
    labels = [
        ("Full/approved", _activity_group_count(row, "full", "full_approved")),
        ("Practising", row.get("practicing_license", 0)),
        ("Provisional/temporary", _activity_group_count(row, "provisional", "temporary")),
        ("Workforce", row.get("workforce_listing", 0)),
        ("Payments", row.get("payment", 0)),
    ]
    label, count = max(labels, key=lambda item: int(item[1] or 0))
    return f"{label} ({_format_count(count)})"


def _future_date_exception_rows(data):
    rows = _future_month_rows(data)
    if not rows:
        return [["None", "0", "No future-dated monthly activity is present in this office scope."]]
    return [
        [
            row["month"],
            _format_count(row["total_records"]),
            f"Review source issued/payment dates. Main activity: {_dominant_monthly_activity(row)}.",
        ]
        for row in rows
    ]


def _build_pdf_summary_rows(data):
    active_people = sum(row["active_count"] for row in data["current_registry_rows"])
    valid_recent_rows = _valid_month_rows(data)
    recent_total = sum(row["total_records"] for row in valid_recent_rows)
    future_total = sum(row["total_records"] for row in _future_month_rows(data))
    application_total = sum(row["count"] for row in data.get("application_rows", []))
    latest_batch = data.get("latest_batch_row") or {}
    latest_source = latest_batch.get("source_file_name") or "No completed import captured"
    latest_completed = latest_batch.get("completed_at") or "Not captured"
    return [
        ["Current live people", _format_count(data["current_registry_total"]), "Use this as the current person count in the live registry."],
        ["Active live people", _format_count(active_people), "Records currently marked active in the live registry."],
        ["Imported activity rows", _format_count(data["total_records"]), "Historical/imported activity rows. These are not the same as people."],
        ["Recent valid-month activity", _format_count(recent_total), "Rows in the most recent 12 non-future monthly buckets."],
        ["Applications in workflow", _format_count(application_total), "Current application records for this office scope."],
        ["Future-dated rows flagged", _format_count(future_total), "Rows with issued/payment months after the report month; review before briefing as current activity."],
        ["Latest source", latest_source, f"Latest completed import: {latest_completed}."],
    ]


def _build_pdf_interpretation_rows(data):
    return [
        [
            "People count",
            "Use Current Live People when management asks how many practitioner records are in the system now.",
        ],
        [
            "Activity count",
            "Use Imported Activity Rows when explaining historical workload, renewals, payments, workforce listings, or imported transactions.",
        ],
        [
            "Unique platform ID",
            "This is the platform-generated record ID. It is separate from registration numbers and practitioner numbers.",
        ],
        [
            "Legacy identifiers",
            "Registration and practitioner numbers remain source/legal identifiers. They may be blank or manually assigned in legacy data.",
        ],
        [
            "Date quality",
            "Future months are shown separately as data-quality exceptions so they are not mistaken for normal current-month activity.",
        ],
    ]


def _draw_government_pdf_frame(canvas, doc):
    canvas.saveState()
    width, height = landscape(letter)
    canvas.setFillColor(colors.HexColor(f"#{GOV_NAVY}"))
    canvas.rect(0, height - 34, width, 34, stroke=0, fill=1)
    canvas.setFillColor(colors.HexColor(f"#{GOV_GOLD}"))
    canvas.rect(0, height - 38, width, 4, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 9)
    logo_path = _ndoh_logo_path()
    text_x = 24
    if logo_path:
        try:
            canvas.drawImage(str(logo_path), 24, height - 31, width=24, height=24, preserveAspectRatio=True, mask="auto")
            text_x = 56
        except Exception:
            text_x = 24
    canvas.drawString(text_x, height - 21, "National Department of Health | Workforce Online Registration System")
    canvas.setFillColor(colors.HexColor(f"#{GOV_NAVY}"))
    canvas.setFont("Helvetica", 7)
    canvas.drawString(24, 14, "Confidential registry analytics - generated for official NDOH reporting use")
    canvas.drawRightString(width - 24, 14, f"Page {doc.page}")
    canvas.restoreState()


def _monthly_pdf_report_heading(office_keys, summary_subject):
    if office_keys == ["medical"]:
        return (
            "Medical Board PHA Statistics Report",
            "This version focuses on Provincial Health Authority (PHA) distribution, collected Medical Board activity, workforce categories, facility/institution evidence, graphs, and analytical findings.",
        )
    if office_keys == ["nursing"]:
        return (
            "Nursing Council PHA Statistics Report",
            "This version focuses on Nursing Council PHA distribution, age distribution, facility and organisation workers, training institutes, competency status, licence status, graphs, and analytical findings.",
        )
    return (
        f"{summary_subject} Workforce Monthly Analytics Report",
        "This version separates current live people, historical/imported activity rows, workflow workload, platform-generated unique IDs, and data-quality exceptions.",
    )


def _pha_pdf_detail_rows(office_key, pha_statistics):
    if office_key == "medical":
        rows = [
            [
                row["pha"],
                _format_count(row["total_records"]),
                _format_count(row["unique_people_count"]),
                _format_count(row["doctor_records"]),
                _format_count(row["chw_records"]),
                _format_count(row["other_records"]),
                _format_count(row["practicing_license_count"]),
                _format_count(row["provisional_temporary_count"]),
                _format_count(row["full_pathway_count"]),
                _format_count(row["payment_count"]),
                _format_count(row["workplace_count"]),
                _format_count(row["institution_count"]),
                row["dominant_cadre"],
                row["latest_activity"] or "Not captured",
            ]
            for row in pha_statistics.get("rows", [])
        ]
        return (
            [
                "PHA",
                "Rows",
                "People",
                "Doctors",
                "CHWs",
                "Other",
                "Practising",
                "Prov/Temp",
                "Full",
                "Payments",
                "Workplaces",
                "Institutions",
                "Top Cadre",
                "Latest",
            ],
            rows or [["No PHA rows captured", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "No data", "Not captured"]],
            [1.7, 0.55, 0.55, 0.55, 0.55, 0.55, 0.65, 0.65, 0.55, 0.55, 0.7, 0.75, 1.2, 0.75],
        )

    rows = [
        [
            row["pha"],
            _format_count(row["total_records"]),
            _format_count(row["unique_people_count"]),
            _format_count(row["nurse_records"]),
            _format_count(row["midwife_records"]),
            _format_count(row["nurse_aide_records"]),
            _format_count(row["graduand_records"]),
            _format_count(row["practicing_license_count"]),
            _format_count(row["provisional_temporary_count"]),
            _format_count(row["full_pathway_count"]),
            _format_count(row["payment_count"]),
            _format_count(row["workplace_count"]),
            _format_count(row["institution_count"]),
            row["dominant_cadre"],
            row["latest_activity"] or "Not captured",
        ]
        for row in pha_statistics.get("rows", [])
    ]
    return (
        [
            "PHA",
            "Rows",
            "People",
            "Nurses",
            "Midwives",
            "Nurse Aides",
            "Graduands",
            "ATP",
            "Prov/Temp",
            "Full",
            "Payments",
            "Facilities",
            "Institutes",
            "Top Cadre",
            "Latest",
        ],
        rows or [["No PHA rows captured", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "No data", "Not captured"]],
        [1.6, 0.48, 0.54, 0.52, 0.56, 0.62, 0.62, 0.48, 0.62, 0.48, 0.54, 0.62, 0.62, 1.0, 0.7],
    )


def _pha_pdf_counter_rows(rows, empty_label):
    return [
        [row["label"], _format_count(row["count"])]
        for row in rows
    ] or [[empty_label, "0"]]


def _pha_pdf_facility_rows(pha_statistics):
    return [
        [
            row["facility"],
            row["pha"],
            _format_count(row["worker_count"]),
            _format_count(row["total_records"]),
            row["dominant_cadre"],
            row["dominant_licence_status"],
        ]
        for row in pha_statistics.get("facility_rows", [])[:12]
    ] or [["No facility or organisation captured", "No PHA", "0", "0", "No cadre", "No licence status"]]


def _pha_pdf_institution_rows(pha_statistics):
    return [
        [
            row["institution"],
            row["pha"],
            _format_count(row["worker_count"]),
            _format_count(row["total_records"]),
            row["dominant_cadre"],
        ]
        for row in pha_statistics.get("institution_rows", [])[:12]
    ] or [["No training institute captured", "No PHA", "0", "0", "No cadre"]]


def _append_pha_statistics_pdf_sections(story, doc, office_key, data, section_style):
    pha_statistics = data.get("pha_statistics") or _build_scoped_pha_statistics([], office_key)
    detail_headers, detail_rows, detail_widths = _pha_pdf_detail_rows(office_key, pha_statistics)
    office_label = data["label"]
    activity_mix_title = (
        "Medical Board Activity Mix"
        if office_key == "medical"
        else "Nursing Council Licence Activity Mix"
    )
    story.extend([
        Paragraph("PHA Statistics Overview", section_style),
        _pdf_table(
            ["Metric", "Value", "Analysis"],
            pha_statistics.get("summary_rows", []),
            doc.width,
            col_widths=_pdf_widths(doc.width, [1.6, 1.4, 3.1]),
            font_size=8,
        ),
        Spacer(1, 6),
        Paragraph("PHA Graphs", section_style),
        _pdf_bar_chart(
            f"Collected {office_label} Records by PHA",
            pha_statistics.get("chart_rows", []),
            "chart_label",
            "total_records",
            doc.width,
        ),
        Spacer(1, 8),
        _pdf_pie_chart(
            activity_mix_title,
            pha_statistics.get("record_type_chart_rows", []),
            "label",
            "count",
            doc.width * 0.62,
        ),
        Spacer(1, 6),
        _pdf_bar_chart(
            "Age Distribution",
            pha_statistics.get("age_chart_rows", []),
            "label",
            "count",
            doc.width * 0.72,
            height=160,
        ),
        Spacer(1, 6),
        Paragraph("PHA Detailed Breakdown", section_style),
        _pdf_table(
            detail_headers,
            detail_rows,
            doc.width,
            col_widths=_pdf_widths(doc.width, detail_widths),
            font_size=6.3 if office_key == "nursing" else 6.5,
        ),
        Spacer(1, 6),
        Paragraph("Facility / Organisation Worker Breakdown", section_style),
        _pdf_table(
            ["Facility / Organisation", "PHA", "Workers", "Rows", "Top Cadre", "Licence Status"],
            _pha_pdf_facility_rows(pha_statistics),
            doc.width,
            col_widths=_pdf_widths(doc.width, [2.2, 1.4, 0.55, 0.55, 1.3, 1.4]),
            font_size=7,
        ),
        Spacer(1, 6),
        Paragraph("Training Institute Breakdown", section_style),
        _pdf_table(
            ["Institute / School", "PHA", "People", "Rows", "Top Cadre"],
            _pha_pdf_institution_rows(pha_statistics),
            doc.width,
            col_widths=_pdf_widths(doc.width, [2.4, 1.5, 0.55, 0.55, 1.3]),
            font_size=7,
        ),
        Spacer(1, 6),
        Paragraph("Competency and Licence Status", section_style),
        _pdf_table(
            ["Competency Status", "Rows"],
            _pha_pdf_counter_rows(pha_statistics.get("competency_status_rows", []), "No competency status captured"),
            doc.width * 0.52,
            col_widths=_pdf_widths(doc.width * 0.52, [1.9, 0.5]),
            font_size=7,
        ),
        Spacer(1, 6),
        _pdf_pie_chart(
            "Licence Status",
            pha_statistics.get("licence_status_rows", []),
            "label",
            "count",
            doc.width * 0.62,
            height=160,
        ),
        Spacer(1, 6),
        Paragraph("PHA Analytical Findings", section_style),
        _pdf_table(
            ["Finding", "Analysis", "Recommended Use"],
            pha_statistics.get("analysis_rows", []),
            doc.width,
            col_widths=_pdf_widths(doc.width, [1.2, 2.0, 2.3]),
            font_size=8,
        ),
        Spacer(1, 6),
    ])


def _append_nursing_source_pdf(story, doc, data, section_style):
    coverage = data.get("nursing_source_coverage")
    if coverage is None:
        return
    story.extend([
        Paragraph("Nursing Council Source Coverage and Review Status", section_style),
        Paragraph(coverage["note"], getSampleStyleSheet()["Normal"]), Spacer(1, 8),
        _pdf_table(NURSING_COVERAGE_HEADERS, nursing_table_rows(coverage), doc.width),
        Spacer(1, 8),
        _pdf_bar_chart("Nursing source rows awaiting review (not active practitioners)", coverage["rows"],
                       "category", "under_review", doc.width, height=210),
        _pdf_table(["Recent midwifery cohort institution", "Source entries"], coverage["institutions"], doc.width),
        Spacer(1, 8),
        _pdf_table(["Nursing source workbook", "Source rows", "Completed import"],
                   [[r["batch__source_file_name"], r["rows"], _format_timestamp(r["batch__completed_at"])]
                    for r in coverage["sources"]], doc.width),
    ])


def _append_nursing_source_excel(wb, payload):
    if "nursing" not in payload:
        return
    coverage = payload["nursing"]["nursing_source_coverage"]
    ws = wb.create_sheet("Nursing Source Coverage")
    _style_sheet(ws, GOV_GREEN)
    _append_table(ws, "Nursing Council Source Coverage", NURSING_COVERAGE_HEADERS,
                  nursing_table_rows(coverage), auto_filter=False)
    ws.append(["Interpretation", coverage["note"]])
    _append_table(ws, "Recent midwifery cohorts", ["Institution", "Source entries"], coverage["institutions"], freeze=False, auto_filter=False)
    _append_table(ws, "Nursing Source Workbooks", ["Workbook", "Source rows", "Completed import"],
                  [[r["batch__source_file_name"], r["rows"], _format_timestamp(r["batch__completed_at"])]
                   for r in coverage["sources"]], freeze=False, auto_filter=False)
    _add_bar_chart(ws, "Nursing source rows (not active practitioners)", 2, len(coverage["rows"]) + 2, 2, "H2")


def _append_medical_source_pdf(story, doc, data, section_style):
    _append_nursing_source_pdf(story, doc, data, section_style)
    coverage = data.get("medical_source_coverage")
    if coverage is None:
        return
    story.extend([
        Paragraph("All Supplied Medical Board Cadres - Source Coverage", section_style),
        Paragraph(coverage["note"], getSampleStyleSheet()["Normal"]),
        Spacer(1, 8),
        _pdf_table(MEDICAL_COVERAGE_HEADERS, coverage_table_rows(coverage), doc.width,
                   col_widths=_pdf_widths(doc.width, [2.8, .65, .7, .65, .65, .65, .8])),
        Paragraph("* PHA unassigned excludes duplicate and rejected rows. Registry and platform ID audit tables below cover their named datasets only; they do not represent all supplied source cadres.", getSampleStyleSheet()["Normal"]),
        Spacer(1, 8),
        _pdf_bar_chart("Source rows awaiting review - ten largest categories (all categories in table)",
                       sorted(coverage["rows"], key=lambda r: r["under_review"], reverse=True)[:10],
                       "category", "under_review", doc.width, height=230),
        Spacer(1, 8),
        _pdf_table(["Source workbook", "Source rows", "Completed import"],
                   [[r["batch__source_file_name"], r["rows"], _format_timestamp(r["batch__completed_at"])]
                    for r in coverage["sources"]], doc.width,
                   col_widths=_pdf_widths(doc.width, [4, .7, 1.3])),
    ])


def _append_medical_source_excel(wb, payload):
    _append_nursing_source_excel(wb, payload)
    if "medical" not in payload:
        return
    coverage = payload["medical"]["medical_source_coverage"]
    ws = wb.create_sheet("Medical Source Cadres")
    _style_sheet(ws, GOV_NAVY)
    _append_table(ws, "All Supplied Medical Board Cadres - Source Coverage", MEDICAL_COVERAGE_HEADERS,
                  coverage_table_rows(coverage), auto_filter=False)
    ws.append(["Interpretation", coverage["note"]])
    ws.append(["PHA unassigned", "Excludes duplicate and rejected rows; no verified PHA field on review rows."])
    _append_table(ws, "Source Workbooks", ["Workbook", "Source rows", "Completed import"],
                  [[r["batch__source_file_name"], r["rows"], _format_timestamp(r["batch__completed_at"])]
                   for r in coverage["sources"]], freeze=False, auto_filter=False)
    if coverage["rows"]:
        _add_bar_chart(ws, "Source rows by cadre (not registered people)", 2, len(coverage["rows"]) + 2, 2, "J2")


def build_monthly_analytics_pdf(office=None):
    office_keys = _normalize_office_selection(office)
    payload = build_monthly_analytics_payload(office_keys)
    cleanup_summary = _latest_duplicate_cleanup_summary()
    selected_labels = [payload[key]["label"] for key in office_keys]
    summary_subject = " and ".join(selected_labels)
    report_heading, report_intro = _monthly_pdf_report_heading(office_keys, summary_subject)
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(letter), leftMargin=24, rightMargin=24, topMargin=52, bottomMargin=28)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReportTitle", parent=styles["Heading1"], fontSize=16, leading=19, textColor=colors.HexColor(f"#{GOV_NAVY}"), alignment=1, spaceAfter=4)
    subtitle_style = ParagraphStyle("ReportSubtitle", parent=styles["Normal"], fontSize=9, leading=11, textColor=colors.HexColor(f"#{GOV_GOLD}"), alignment=1, spaceAfter=8)
    section_style = ParagraphStyle("SectionTitle", parent=styles["Heading2"], fontSize=11, leading=13, textColor=colors.HexColor(f"#{GOV_GREEN}"), spaceBefore=8)
    normal = ParagraphStyle("ReportNormal", parent=styles["Normal"], fontSize=8.5, leading=11)
    story = [
        Paragraph("National Department of Health", title_style),
        Paragraph(report_heading, subtitle_style),
        Paragraph(
            f"Generated on {payload['combined']['generated_on']}. {report_intro}",
            normal,
        ),
        Spacer(1, 8),
    ]

    if len(office_keys) > 1:
        story.extend([
            Paragraph("All-Office Oversight", section_style),
            _pdf_table(
                ["Measure", "Count", "Meaning"],
                [
                    ["Duplicate review queue", _format_count(payload["combined"]["duplicate_reviews"]), "Potential duplicate groups awaiting staff review."],
                    ["Open missing-data reviews", _format_count(payload["combined"]["open_missing_reviews"]), "Records with unresolved data-completeness issues."],
                ],
                doc.width,
                col_widths=_pdf_widths(doc.width, [1.4, 0.7, 3.2]),
                font_size=8,
            ),
            Spacer(1, 6),
        ])

    for office_key in office_keys:
        data = payload[office_key]
        _append_medical_source_pdf(story, doc, data, section_style)
        latest_batch = data.get("latest_batch_row") or {}
        valid_months = _valid_month_rows(data)
        story.extend([
            Spacer(1, 10),
            Paragraph(f"{data['label']} Management Summary", section_style),
            _pdf_table(
                ["Item", "Value", "Why It Matters"],
                _build_pdf_summary_rows(data),
                doc.width,
                col_widths=_pdf_widths(doc.width, [1.4, 1.2, 3.2]),
                font_size=8,
            ),
            Spacer(1, 6),
            Paragraph("How To Read This Report", section_style),
            _pdf_table(
                ["Term", "Plain Meaning"],
                _build_pdf_interpretation_rows(data),
                doc.width,
                col_widths=_pdf_widths(doc.width, [1.1, 3.6]),
                font_size=8,
            ),
            Spacer(1, 6),
            Paragraph("Unique Platform ID Audit", section_style),
            _pdf_table(
                [
                    "Record Set",
                    "Rows",
                    "Unique Platform IDs",
                    "Missing Platform ID",
                    "Legacy IDs Both Blank",
                    "Status",
                ],
                _build_platform_identifier_rows(office_key, data),
                doc.width,
                col_widths=_pdf_widths(doc.width, [2.0, 0.7, 0.9, 0.9, 0.9, 0.8]),
            ),
            Spacer(1, 6),
            Paragraph("Current Registry Counts", section_style),
            _pdf_table(
                ["Register", "Current People", "Active", "Latest Live Update", "Source Table"],
                [
                    [
                        row["label"],
                        _format_count(row["current_count"]),
                        _format_count(row["active_count"]),
                        row["latest_updated"] or "Not captured",
                        row["source_model"],
                    ]
                    for row in data["current_registry_rows"]
                ],
                doc.width,
                col_widths=_pdf_widths(doc.width, [1.8, 0.9, 0.7, 1.3, 1.1]),
                font_size=8,
            ),
            Spacer(1, 6),
            Paragraph("Live People Compared With Imported Activity Rows", section_style),
            _pdf_table(
                ["Measure", "Value", "Meaning"],
                [[row[0], _format_count(row[1]) if isinstance(row[1], int) else row[1], row[2]] for row in _build_comparison_rows(data)],
                doc.width,
                col_widths=_pdf_widths(doc.width, [1.4, 0.9, 3.0]),
                font_size=8,
            ),
            Spacer(1, 6),
            Paragraph("Future-Dated Monthly Rows To Review", section_style),
            _pdf_table(
                ["Month", "Rows", "Recommended Action"],
                _future_date_exception_rows(data),
                doc.width,
                col_widths=_pdf_widths(doc.width, [0.7, 0.6, 3.7]),
                font_size=8,
            ),
            Spacer(1, 6),
        ])

        if office_key in {"medical", "nursing"}:
            _append_pha_statistics_pdf_sections(story, doc, office_key, data, section_style)
        if office_key == "nursing":
            story.extend([
                Paragraph("Nursing Council Corrections and Data Cleansing Notes", section_style),
                _pdf_table(
                    ["Measure", "Current Value", "Explanation"],
                    _build_cleansing_rows(data, cleanup_summary),
                    doc.width,
                    col_widths=_pdf_widths(doc.width, [1.5, 1.0, 3.2]),
                    font_size=8,
                ),
                Spacer(1, 6),
                _pdf_table(
                    ["Measure", "Current Total", "How It Was Calculated"],
                    [[row[0], _format_count(row[1]) if isinstance(row[1], int) else row[1], row[2]] for row in _build_nursing_correction_rows(data)],
                    doc.width,
                    col_widths=_pdf_widths(doc.width, [1.6, 0.8, 3.1]),
                    font_size=8,
                ),
                Spacer(1, 6),
            ])
        if latest_batch:
            story.extend([
                Paragraph("Latest Source Load", section_style),
                _pdf_key_value_table(
                    [
                        ["Latest Batch ID", latest_batch["id"]],
                        ["Source File", latest_batch["source_file_name"]],
                        ["Source Kind", latest_batch["source_kind"]],
                        ["Completed At", latest_batch["completed_at"]],
                        ["Processed Rows", _format_count(latest_batch["processed_rows"])],
                        ["Total Rows", _format_count(latest_batch["total_rows"])],
                    ],
                    doc.width * 0.7,
                ),
                Spacer(1, 6),
            ])
            if data["source_sheet_rows"]:
                story.extend([
                    Paragraph("Latest Source Sheets", section_style),
                    _pdf_table(
                        ["Sheet Name", "Sheet Type", "Status", "Imported Rows", "Skipped Rows"],
                        [
                            [
                                row["sheet_name"],
                                row["sheet_type"],
                                row["status"],
                                _format_count(row["imported_rows"]),
                                _format_count(row["skipped_rows"]),
                            ]
                            for row in data["source_sheet_rows"][:12]
                        ],
                        doc.width,
                        col_widths=_pdf_widths(doc.width, [1.6, 1.5, 0.8, 0.8, 0.8]),
                    ),
                    Spacer(1, 6),
                ])
        story.extend([
            Paragraph("Management Questions", section_style),
            _pdf_table(
                ["Question", "Answer", "Evidence / Where To Check"],
                _build_management_answer_rows(data),
                doc.width,
                col_widths=_pdf_widths(doc.width, [1.4, 2.0, 2.0]),
                font_size=8,
            ),
            Spacer(1, 6),
            Paragraph("Recent Valid Monthly Activity", section_style),
            _pdf_table(
                ["Month", "Total Rows", "Unique People", "Full/Approved", "Practising", "Prov/Temp", "Workforce", "Payments"],
                _monthly_activity_rows(valid_months) or [["No valid monthly rows", "0", "0", "0", "0", "0", "0", "0"]],
                doc.width,
                col_widths=_pdf_widths(doc.width, [0.75, 0.75, 0.8, 0.9, 0.8, 0.8, 0.8, 0.7]),
            ),
            Spacer(1, 6),
            Paragraph("Record Type Mix", section_style),
            _pdf_table(
                ["Record Type", "Count"],
                [[row["record_type"], _format_count(row["count"])] for row in data["record_type_rows"]],
                doc.width * 0.45,
                col_widths=_pdf_widths(doc.width * 0.45, [1.6, 0.8]),
                font_size=8,
            ),
        ])
    doc.build(story, onFirstPage=_draw_government_pdf_frame, onLaterPages=_draw_government_pdf_frame)
    return output.getvalue()


def build_yearly_analytics_excel(office=None):
    office_keys = _normalize_office_selection(office)
    payload = build_monthly_analytics_payload(office_keys)
    selected_labels = [payload[key]["label"] for key in office_keys]
    summary_subject = " and ".join(selected_labels)
    wb = Workbook()
    wb.properties.title = "NDOH Workforce Yearly Analytics Report"
    wb.properties.subject = f"{summary_subject} yearly analytics"
    wb.properties.creator = "NDOH Workforce Online Registration System"

    summary = wb.active
    summary.title = "Executive Summary"
    summary.sheet_properties.tabColor = GOV_NAVY
    _add_workbook_banner(summary, f"Yearly Analytics Report for {summary_subject}")
    summary_rows = [
        ["Report Owner", "National Department of Health"],
        ["System", "Workforce Online Registration System"],
        ["Generated On", payload["combined"]["generated_on"]],
    ]
    for office_key in office_keys:
        office_data = payload[office_key]
        summary_rows.extend([
            [f"{office_data['label']} Current Registry People", office_data["current_registry_total"]],
            [f"{office_data['label']} Imported Record Rows", office_data["total_records"]],
        ])
        if office_data["latest_batch_row"]:
            summary_rows.append([f"{office_data['label']} Latest Source File", office_data["latest_batch_row"]["source_file_name"]])
            summary_rows.append([f"{office_data['label']} Latest Completed Import", office_data["latest_batch_row"]["completed_at"]])
    _append_table(summary, "NDOH Workforce Yearly Analytics Report", ["Metric", "Value"], summary_rows)

    guide = wb.create_sheet("How To Use")
    _style_sheet(guide, GOV_GOLD)
    _append_table(
        guide,
        "How To Read The Yearly Analytics Workbook",
        ["Section", "What It Means", "How To Use It"],
        [
            ["Current Registry Totals", "Live people counts held in the main registry tables.", "Use this when management asks how many practitioners are currently in the system."],
            ["Yearly Analytics", "Historical record counts grouped by record year and record type.", "Use this to explain activity patterns across years rather than by month."],
            ["Application Status", "Current application totals by status for the selected office scope.", "Use this to explain the live review workload."],
            ["Source Batches", "Latest and recent import batches used to refresh registry statistics.", "Use this when leadership asks where the latest figures came from."],
        ],
    )

    for office_key in office_keys:
        data = payload[office_key]
        overview_ws = wb.create_sheet(f"{data['label']} Overview"[:31])
        _style_sheet(overview_ws, GOV_GREEN if office_key == "nursing" else GOV_NAVY)
        _append_table(
            overview_ws,
            f"{data['label']} Current Registry Totals",
            ["Category", "Current Registry Count", "Active Count", "Latest Record Update", "Source Table"],
            [
                [row["label"], row["current_count"], row["active_count"], row["latest_updated"], row["source_model"]]
                for row in data["current_registry_rows"]
            ],
        )
        if data["latest_batch_row"]:
            _append_table(
                overview_ws,
                f"{data['label']} Latest Data Source",
                ["Metric", "Value"],
                [
                    ["Latest Batch ID", data["latest_batch_row"]["id"]],
                    ["Source File", data["latest_batch_row"]["source_file_name"]],
                    ["Source Kind", data["latest_batch_row"]["source_kind"]],
                    ["Batch Status", data["latest_batch_row"]["status"]],
                    ["Processed Rows", data["latest_batch_row"]["processed_rows"]],
                    ["Total Rows", data["latest_batch_row"]["total_rows"]],
                    ["Completed At", data["latest_batch_row"]["completed_at"]],
                ],
            )

        yearly_ws = wb.create_sheet(f"{data['label']} Yearly"[:31])
        _style_sheet(yearly_ws, GOV_GOLD if office_key == "nursing" else GOV_NAVY)
        yearly_rows = [
            [row["year"], row["full"], row["practicing_license"], row["provisional"], row["temporary"], row["workforce_listing"], row["payment"], row["total_records"]]
            for row in data["yearly_rows"]
        ]
        start, end = _append_table(
            yearly_ws,
            f"{data['label']} Yearly Analytics",
            ["Year", "Full Registration", "Practising Licence", "Provisional", "Temporary", "Workforce Listing", "Payment", "Total Records"],
            yearly_rows,
        )
        _add_bar_chart(yearly_ws, f"{data['label']} Total Records by Year", start, end, 8, "J3")

        admin_ws = wb.create_sheet(f"{data['label']} Admin"[:31])
        _style_sheet(admin_ws, GOV_NAVY)
        _append_table(
            admin_ws,
            f"{data['label']} Applications by Status",
            ["Status", "Count"],
            [[row["status"], row["count"]] for row in data["application_rows"]],
        )
        _append_table(
            admin_ws,
            f"{data['label']} Record Type Mix",
            ["Record Type", "Count"],
            [[row["record_type"], row["count"]] for row in data["record_type_rows"]],
        )
        _append_table(
            admin_ws,
            f"{data['label']} Recent Import Batches",
            ["Batch ID", "File", "Kind", "Status", "Processed Rows", "Total Rows", "Completed At"],
            [
                [
                    row["id"],
                    row["source_file_name"],
                    row["source_kind"],
                    row["status"],
                    row["processed_rows"],
                    row["total_rows"],
                    timezone.localtime(row["completed_at"]).strftime("%Y-%m-%d %H:%M") if row["completed_at"] else "",
                ]
                for row in data["batch_rows"]
            ],
        )

    output = BytesIO()
    _append_medical_source_excel(wb, payload)
    wb.save(output)
    return output.getvalue()


def build_yearly_analytics_pdf(office=None):
    office_keys = _normalize_office_selection(office)
    payload = build_monthly_analytics_payload(office_keys)
    selected_labels = [payload[key]["label"] for key in office_keys]
    summary_subject = " and ".join(selected_labels)
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(letter), leftMargin=24, rightMargin=24, topMargin=52, bottomMargin=28)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReportTitle", parent=styles["Heading1"], fontSize=16, leading=19, textColor=colors.HexColor(f"#{GOV_NAVY}"), alignment=1, spaceAfter=4)
    subtitle_style = ParagraphStyle("ReportSubtitle", parent=styles["Normal"], fontSize=9, leading=11, textColor=colors.HexColor(f"#{GOV_GOLD}"), alignment=1, spaceAfter=8)
    section_style = ParagraphStyle("SectionTitle", parent=styles["Heading2"], fontSize=11, leading=13, textColor=colors.HexColor(f"#{GOV_GREEN}"), spaceBefore=8)
    normal = ParagraphStyle("ReportNormal", parent=styles["Normal"], fontSize=8, leading=10)

    story = [
        Paragraph("National Department of Health", title_style),
        Paragraph(f"{summary_subject} Workforce Yearly Analytics Report", subtitle_style),
        Paragraph(f"Generated on {payload['combined']['generated_on']}. This report focuses on live registry totals, yearly historical activity, applications, and source import status.", normal),
        Spacer(1, 8),
    ]
    summary_rows = []
    for key in office_keys:
        summary_rows.extend([
            [f"{payload[key]['label']} Current Registry People", payload[key]["current_registry_total"]],
            [f"{payload[key]['label']} Imported Record Rows", payload[key]["total_records"]],
        ])
        if payload[key]["latest_batch_row"]:
            summary_rows.append([f"{payload[key]['label']} Latest Source File", payload[key]["latest_batch_row"]["source_file_name"]])
            summary_rows.append([f"{payload[key]['label']} Latest Completed Import", payload[key]["latest_batch_row"]["completed_at"]])
    story.append(_pdf_table(["Metric", "Value"], summary_rows, doc.width))

    for office_key in office_keys:
        data = payload[office_key]
        _append_medical_source_pdf(story, doc, data, section_style)
        story.extend([
            Spacer(1, 10),
            Paragraph(data["label"], section_style),
            _pdf_table(
                ["Category", "Current Registry Count", "Active Count", "Latest Record Update", "Source Table"],
                [
                    [row["label"], row["current_count"], row["active_count"], row["latest_updated"], row["source_model"]]
                    for row in data["current_registry_rows"]
                ],
                doc.width,
            ),
            Spacer(1, 6),
        ])
        if data["latest_batch_row"]:
            story.extend([
                _pdf_key_value_table(
                    [
                        ["Latest Batch ID", data["latest_batch_row"]["id"]],
                        ["Source File", data["latest_batch_row"]["source_file_name"]],
                        ["Source Kind", data["latest_batch_row"]["source_kind"]],
                        ["Completed At", data["latest_batch_row"]["completed_at"]],
                        ["Processed Rows", data["latest_batch_row"]["processed_rows"]],
                        ["Total Rows", data["latest_batch_row"]["total_rows"]],
                    ],
                    doc.width * 0.58,
                ),
                Spacer(1, 6),
            ])

        story.extend([
            _pdf_table(
                ["Year", "Full", "Practising", "Provisional", "Temporary", "Workforce", "Payments", "Total"],
                [
                    [
                        row["year"],
                        row["full"],
                        row["practicing_license"],
                        row["provisional"],
                        row["temporary"],
                        row["workforce_listing"],
                        row["payment"],
                        row["total_records"],
                    ]
                    for row in data["yearly_rows"]
                ],
                doc.width,
            ),
            Spacer(1, 6),
            _pdf_table(
                ["Application Status", "Count"],
                [[row["status"], row["count"]] for row in data["application_rows"]],
                doc.width * 0.45,
            ),
        ])

    doc.build(story, onFirstPage=_draw_government_pdf_frame, onLaterPages=_draw_government_pdf_frame)
    return output.getvalue()


FINANCIAL_CATEGORY_LABELS = {
    "renewal": "Renewals / Practising Licences",
    "full_registration": "Full Registration",
    "new_application": "New Applications / Provisional",
    "temporary": "Temporary / Special Cases",
    "other": "Other Receipts",
}
FINANCIAL_CATEGORY_ORDER = [
    "renewal",
    "full_registration",
    "new_application",
    "temporary",
    "other",
]
FINANCIAL_FORM_CATEGORY_MAP = {
    "nursing": {
        "renewal": {"NC3"},
        "full_registration": {"NC2", "NC5", "NC6", "NC7", "NC10", "NC11"},
        "new_application": {"G1", "G2", "G3", "G4", "G5", "G6", "G7", "NC1", "NC4"},
        "temporary": {"NC8", "NC9"},
    },
    "medical": {
        "renewal": {"MD2", "MBRN"},
        "full_registration": {"MD1", "HEO1", "CHW1"},
        "new_application": {"MBSP", "MBAC", "MBPF", "MBTC"},
        "temporary": set(),
    },
}


def _financial_office_scope(office):
    config = _office_config(office)
    return {
        "label": config["label"],
        "batch_kinds": config["batch_kinds"],
        "forms": config["forms"],
    }


def _financial_decimal(value):
    return Decimal(str(value or 0))


def _financial_month_key(dt_value):
    return dt_value.strftime("%Y-%m")


def _financial_year_key(dt_value):
    return dt_value.year


def _coerce_financial_date(value):
    if not value:
        return None
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _financial_date_reason(value, today):
    if not value:
        return ""
    if value > today:
        return f"future date after current system date {today.isoformat()}"
    if value < FINANCIAL_MIN_VALID_DATE:
        return f"date before valid registry reporting range {FINANCIAL_MIN_VALID_DATE.isoformat()}"
    return ""


def _resolve_financial_reporting_date(source_date, fallback_date, today, issues, issue_context):
    raw_date = _coerce_financial_date(source_date)
    fallback = _coerce_financial_date(fallback_date) or today
    if fallback > today or fallback < FINANCIAL_MIN_VALID_DATE:
        fallback = today

    reason = _financial_date_reason(raw_date, today)
    if raw_date and not reason:
        return {
            "period_date": raw_date,
            "display_date": raw_date.isoformat(),
            "date_note": "",
            "date_flagged": False,
            "source_date": raw_date,
        }

    if raw_date and reason:
        issue = {
            "source": issue_context.get("source", ""),
            "source_date": raw_date.isoformat(),
            "reporting_date": fallback.isoformat(),
            "reason": reason,
            "reference": issue_context.get("reference") or "-",
            "amount": issue_context.get("amount") or Decimal("0"),
            "detail": issue_context.get("detail") or "",
            "record_id": issue_context.get("record_id") or "",
        }
        issues.append(issue)
        return {
            "period_date": fallback,
            "display_date": fallback.isoformat(),
            "date_note": f"Flagged source date {raw_date.isoformat()}: {reason}. Grouped under {fallback.isoformat()}.",
            "date_flagged": True,
            "source_date": raw_date,
        }

    return {
        "period_date": fallback,
        "display_date": fallback.isoformat(),
        "date_note": "No receipt/payment date supplied. Grouped under transaction/import date.",
        "date_flagged": False,
        "source_date": None,
    }


def _manual_receipt_office(receipt):
    if receipt.application_id and receipt.application:
        return "medical" if receipt.application.form_code in MEDICAL_FORMS else "nursing"
    if receipt.user_id and receipt.user:
        if receipt.user.role in {"doctor", "chw"}:
            return "medical"
        if receipt.user.role in {"nurse", "nurse_aide", "graduand"}:
            return "nursing"
        if receipt.user.role == "registrar":
            department = (receipt.user.department or "").lower()
            return "medical" if "medical" in department else "nursing"
    return None


def _is_imported_receipt(receipt):
    payment_method = (receipt.payment_method or "").lower()
    description = (receipt.description or "").lower()
    return "imported" in payment_method or description.startswith("imported payment row")


def _manual_receipt_category(receipt, office):
    form_code = ""
    if receipt.application_id and receipt.application:
        form_code = (receipt.application.form_code or "").upper()
    if form_code:
        for category, form_codes in FINANCIAL_FORM_CATEGORY_MAP[office].items():
            if form_code in form_codes:
                return category
    description = (receipt.description or "").lower()
    if "renew" in description or "practising" in description or "practicing" in description:
        return "renewal"
    if "full" in description:
        return "full_registration"
    if "provisional" in description or "application" in description:
        return "new_application"
    if "temporary" in description:
        return "temporary"
    return "other"


def _imported_receipt_category(record):
    if record.record_type in {"payment", "practicing_license"}:
        return "renewal"
    if record.record_type in {"full", "full_approved"}:
        return "full_registration"
    if record.record_type == "provisional":
        return "new_application"
    if record.record_type == "temporary":
        return "temporary"
    return "other"


def _financial_init_period_row(period_label):
    row = {
        "period": period_label,
        "manual_amount": Decimal("0"),
        "imported_amount": Decimal("0"),
        "total_amount": Decimal("0"),
        "manual_count": 0,
        "imported_count": 0,
    }
    for key in FINANCIAL_CATEGORY_ORDER:
        row[f"{key}_amount"] = Decimal("0")
    return row


def _financial_add_period_entry(bucket, amount, category, source):
    amount = _financial_decimal(amount)
    bucket[f"{source}_amount"] += amount
    bucket["total_amount"] += amount
    bucket[f"{source}_count"] += 1
    bucket[f"{category}_amount"] += amount


def _financial_forecast_rows(monthly_rows, periods=6):
    actual_rows = [row for row in monthly_rows if row["total_amount"] > 0]
    recent_rows = actual_rows[-6:] if len(actual_rows) >= 6 else actual_rows
    if recent_rows:
        average = sum((row["total_amount"] for row in recent_rows), Decimal("0")) / Decimal(len(recent_rows))
    else:
        average = Decimal("0")

    forecast_rows = []
    if actual_rows:
        last_period = actual_rows[-1]["period"] + "-01"
        current = date.fromisoformat(last_period)
    else:
        today = date.today()
        current = date(today.year, today.month, 1)

    for _ in range(periods):
        next_month = current.month + 1
        next_year = current.year
        if next_month > 12:
            next_month = 1
            next_year += 1
        current = date(next_year, next_month, 1)
        forecast_rows.append({
            "period": current.strftime("%Y-%m"),
            "forecast_amount": average.quantize(Decimal("0.01")),
            "low_amount": (average * Decimal("0.85")).quantize(Decimal("0.01")),
            "high_amount": (average * Decimal("1.15")).quantize(Decimal("0.01")),
        })
    return forecast_rows


def _financial_summary_rows(office_data):
    return [
        ["Portal / Manual Receipts Amount", office_data["manual_completed_total"]],
        ["Imported Spreadsheet Receipt Amount", office_data["imported_total"]],
        ["Combined Financial Total", office_data["combined_total"]],
        ["Current Month Completed Manual Receipts", office_data["manual_current_month_total"]],
        ["Current Year Completed Manual Receipts", office_data["manual_current_year_total"]],
        ["Current Month Combined Receipts", office_data["combined_current_month_total"]],
        ["Current Year Combined Receipts", office_data["combined_current_year_total"]],
        ["Completed Manual Receipts Count", office_data["manual_completed_count"]],
        ["Imported Spreadsheet Rows Processed", office_data["imported_count"]],
        ["Pending Manual Receipts", office_data["manual_pending_count"]],
        ["Flagged Date Issues", office_data["date_quality_issue_count"]],
    ]


def build_financial_forecast_payload(office=None, generated_by=None):
    office_keys = _normalize_office_selection(office)
    payload = {
        "generated_on": timezone.localtime().strftime("%d %b %Y %H:%M"),
        "generated_by": generated_by or "System generated",
        "office_keys": office_keys,
        "offices": {},
    }

    all_receipts = list(Receipt.objects.select_related("user", "application").order_by("-receipt_date", "-transaction_date"))

    for office_key in office_keys:
        config = _financial_office_scope(office_key)
        monthly = defaultdict(lambda: _financial_init_period_row(""))
        yearly = defaultdict(lambda: _financial_init_period_row(""))
        category_totals = {key: Decimal("0") for key in FINANCIAL_CATEGORY_ORDER}
        recent_transactions = []

        manual_completed_total = Decimal("0")
        manual_pending_count = 0
        manual_completed_count = 0
        manual_current_month_total = Decimal("0")
        manual_current_year_total = Decimal("0")
        combined_current_month_total = Decimal("0")
        combined_current_year_total = Decimal("0")
        today = timezone.localdate()
        date_quality_issues = []

        scoped_receipts = []
        for receipt in all_receipts:
            if _manual_receipt_office(receipt) != office_key:
                continue
            if _is_imported_receipt(receipt):
                continue
            scoped_receipts.append(receipt)

        for receipt in scoped_receipts:
            if receipt.status != "completed":
                if receipt.status == "pending":
                    manual_pending_count += 1
                continue
            amount = _financial_decimal(receipt.amount)
            date_info = _resolve_financial_reporting_date(
                receipt.receipt_date,
                receipt.transaction_date,
                today,
                date_quality_issues,
                {
                    "source": "Portal Receipt",
                    "reference": receipt.official_receipt_no or receipt.receipt_number,
                    "amount": amount,
                    "detail": receipt.description or "Manual receipt",
                    "record_id": receipt.pk,
                },
            )
            period_date = date_info["period_date"]
            category = _manual_receipt_category(receipt, office_key)

            month_key = _financial_month_key(period_date)
            year_key = _financial_year_key(period_date)
            monthly_row = monthly[month_key]
            monthly_row["period"] = month_key
            yearly_row = yearly[year_key]
            yearly_row["period"] = year_key
            _financial_add_period_entry(monthly_row, amount, category, "manual")
            _financial_add_period_entry(yearly_row, amount, category, "manual")
            category_totals[category] += amount
            manual_completed_total += amount
            manual_completed_count += 1
            if period_date.year == today.year and period_date.month == today.month:
                manual_current_month_total += amount
                combined_current_month_total += amount
            if period_date.year == today.year:
                manual_current_year_total += amount
                combined_current_year_total += amount
            recent_transactions.append({
                "source": "Portal Receipt",
                "date": date_info["display_date"],
                "date_sort": period_date.isoformat(),
                "date_note": date_info["date_note"],
                "date_flagged": date_info["date_flagged"],
                "category": FINANCIAL_CATEGORY_LABELS[category],
                "reference": receipt.official_receipt_no or receipt.receipt_number,
                "amount": amount,
                "status": receipt.status.title(),
                "detail": receipt.description or (receipt.application.form_code if receipt.application_id and receipt.application else "Manual receipt"),
            })

        imported_records = list(
            PracticingLicenseRecord.objects.filter(
                batch__source_kind__in=config["batch_kinds"],
                amount__isnull=False,
            )
            .exclude(amount=0)
            .select_related("batch")
            .order_by("-payment_date", "-issued_date", "-created_at")
        )

        imported_total = Decimal("0")
        for record in imported_records:
            amount = _financial_decimal(record.amount)
            created = timezone.localtime(record.created_at) if timezone.is_aware(record.created_at) else record.created_at
            date_info = _resolve_financial_reporting_date(
                record.payment_date or record.issued_date,
                created,
                today,
                date_quality_issues,
                {
                    "source": "Spreadsheet Import",
                    "reference": record.reference_number or "-",
                    "amount": amount,
                    "detail": f"{record.source_sheet_name} row {record.source_row}",
                    "record_id": record.pk,
                },
            )
            period_date = date_info["period_date"]
            category = _imported_receipt_category(record)
            month_key = _financial_month_key(period_date)
            year_key = _financial_year_key(period_date)
            monthly_row = monthly[month_key]
            monthly_row["period"] = month_key
            yearly_row = yearly[year_key]
            yearly_row["period"] = year_key
            _financial_add_period_entry(monthly_row, amount, category, "imported")
            _financial_add_period_entry(yearly_row, amount, category, "imported")
            category_totals[category] += amount
            imported_total += amount
            if period_date.year == today.year and period_date.month == today.month:
                combined_current_month_total += amount
            if period_date.year == today.year:
                combined_current_year_total += amount
            recent_transactions.append({
                "source": "Spreadsheet Import",
                "date": date_info["display_date"],
                "date_sort": period_date.isoformat(),
                "date_note": date_info["date_note"],
                "date_flagged": date_info["date_flagged"],
                "category": FINANCIAL_CATEGORY_LABELS[category],
                "reference": record.reference_number or "-",
                "amount": amount,
                "status": record.get_record_type_display(),
                "detail": record.source_sheet_name,
            })

        monthly_rows = [dict(row) for _, row in sorted(monthly.items(), key=lambda item: item[0])]
        yearly_rows = [dict(row) for _, row in sorted(yearly.items(), key=lambda item: item[0])]
        forecast_rows = _financial_forecast_rows(monthly_rows)

        latest_completed_batches = list(
            DataImportBatch.objects.filter(source_kind__in=config["batch_kinds"], status="completed")
            .order_by("-completed_at", "-started_at")[:5]
        )

        office_data = {
            "label": config["label"],
            "manual_completed_total": manual_completed_total.quantize(Decimal("0.01")),
            "manual_completed_count": manual_completed_count,
            "manual_pending_count": manual_pending_count,
            "imported_total": imported_total.quantize(Decimal("0.01")),
            "imported_count": len(imported_records),
            "combined_total": (manual_completed_total + imported_total).quantize(Decimal("0.01")),
            "manual_current_month_total": manual_current_month_total.quantize(Decimal("0.01")),
            "manual_current_year_total": manual_current_year_total.quantize(Decimal("0.01")),
            "combined_current_month_total": combined_current_month_total.quantize(Decimal("0.01")),
            "combined_current_year_total": combined_current_year_total.quantize(Decimal("0.01")),
            "monthly_rows": monthly_rows,
            "yearly_rows": yearly_rows,
            "forecast_rows": forecast_rows,
            "date_quality_issues": sorted(date_quality_issues, key=lambda row: row["source_date"], reverse=True)[:50],
            "date_quality_issue_count": len(date_quality_issues),
            "category_rows": [
                {
                    "label": FINANCIAL_CATEGORY_LABELS[key],
                    "amount": category_totals[key].quantize(Decimal("0.01")),
                }
                for key in FINANCIAL_CATEGORY_ORDER
            ],
            "recent_transactions": sorted(recent_transactions, key=lambda row: row["date_sort"], reverse=True)[:20],
            "latest_batches": latest_completed_batches,
            "guide_rows": [
                "Portal / Manual Receipts come from the live Receipt table and represent recorded office or online receipts.",
                "Spreadsheet Receipt Amount is the PGK value imported from workbook payment rows. Spreadsheet Rows Processed is the count of imported receipt/payment rows.",
                "Combined totals join both streams for financial tracking, while keeping the two sources visible separately.",
                "Forecast values are based on the average of the latest six valid months with actual receipt amounts. Future source dates are excluded from driving the forecast and shown as date-quality issues.",
            ],
        }
        payload["offices"][office_key] = office_data

    if len(office_keys) > 1:
        payload["combined"] = {
            "manual_completed_total": sum((payload["offices"][key]["manual_completed_total"] for key in office_keys), Decimal("0.00")),
            "imported_total": sum((payload["offices"][key]["imported_total"] for key in office_keys), Decimal("0.00")),
            "combined_total": sum((payload["offices"][key]["combined_total"] for key in office_keys), Decimal("0.00")),
            "manual_pending_count": sum((payload["offices"][key]["manual_pending_count"] for key in office_keys), 0),
        }
    return payload


def build_financial_forecast_excel(office=None, generated_by=None):
    payload = build_financial_forecast_payload(office, generated_by=generated_by)
    wb = Workbook()
    wb.properties.title = "NDOH Financial Forecast Report"
    wb.properties.subject = "Regulatory bodies financial forecast"
    wb.properties.creator = "NDOH Workforce Online Registration System"

    summary = wb.active
    summary.title = "Executive Summary"
    summary.sheet_properties.tabColor = GOV_NAVY
    _add_workbook_banner(summary, "Financial Forecast and Receipt Tracking Report")
    summary_rows = [
        ["Generated On", payload["generated_on"]],
        ["Generated By", payload["generated_by"]],
    ]
    for office_key in payload["office_keys"]:
        office_data = payload["offices"][office_key]
        summary_rows.extend([
            [f"{office_data['label']} Manual Receipts Amount", office_data["manual_completed_total"]],
            [f"{office_data['label']} Imported Spreadsheet Receipt Amount", office_data["imported_total"]],
            [f"{office_data['label']} Imported Spreadsheet Rows Processed", office_data["imported_count"]],
            [f"{office_data['label']} Combined Total", office_data["combined_total"]],
            [f"{office_data['label']} Pending Manual Receipts", office_data["manual_pending_count"]],
            [f"{office_data['label']} Flagged Date Issues", office_data["date_quality_issue_count"]],
        ])
    if payload.get("combined"):
        summary_rows.extend([
            ["Combined Manual Receipts", payload["combined"]["manual_completed_total"]],
            ["Combined Imported Receipts", payload["combined"]["imported_total"]],
            ["Combined Financial Total", payload["combined"]["combined_total"]],
        ])
    _append_table(summary, "Financial Executive Summary", ["Metric", "Value"], summary_rows)

    for office_key in payload["office_keys"]:
        office_data = payload["offices"][office_key]
        overview = wb.create_sheet(f"{office_data['label']} Overview"[:31])
        _style_sheet(overview, GOV_GREEN if office_key == "nursing" else GOV_NAVY)
        _append_table(overview, f"{office_data['label']} Financial Summary", ["Metric", "Value"], _financial_summary_rows(office_data))
        _append_table(
            overview,
            f"{office_data['label']} Receipt Categories",
            ["Category", "Amount (PGK)"],
            [[row["label"], row["amount"]] for row in office_data["category_rows"]],
        )
        _append_table(
            overview,
            f"{office_data['label']} How To Read This Report",
            ["Guideline"],
            [[row] for row in office_data["guide_rows"]],
        )

        monthly_ws = wb.create_sheet(f"{office_data['label']} Monthly"[:31])
        _style_sheet(monthly_ws, GOV_GOLD if office_key == "nursing" else GOV_GREEN)
        month_start, month_end = _append_table(
            monthly_ws,
            f"{office_data['label']} Monthly Financial Tracking",
            [
                "Month",
                "Manual Amount",
                "Imported Amount",
                "Combined Total",
                "Manual Count",
                "Imported Count",
                "Renewals",
                "Full Registration",
                "New Applications",
                "Temporary",
                "Other",
            ],
            [
                [
                    row["period"],
                    row["manual_amount"],
                    row["imported_amount"],
                    row["total_amount"],
                    row["manual_count"],
                    row["imported_count"],
                    row["renewal_amount"],
                    row["full_registration_amount"],
                    row["new_application_amount"],
                    row["temporary_amount"],
                    row["other_amount"],
                ]
                for row in office_data["monthly_rows"]
            ],
        )
        _add_line_chart(monthly_ws, f"{office_data['label']} Monthly Total", month_start, month_end, [4], "M3")
        forecast_start, forecast_end = _append_table(
            monthly_ws,
            f"{office_data['label']} Forecast",
            ["Forecast Month", "Projected Amount", "Lower Range", "Upper Range"],
            [
                [row["period"], row["forecast_amount"], row["low_amount"], row["high_amount"]]
                for row in office_data["forecast_rows"]
            ],
        )
        _add_bar_chart(monthly_ws, f"{office_data['label']} Forecast Outlook", forecast_start, forecast_end, 2, "M22")

        yearly_ws = wb.create_sheet(f"{office_data['label']} Yearly"[:31])
        _style_sheet(yearly_ws, GOV_NAVY)
        year_start, year_end = _append_table(
            yearly_ws,
            f"{office_data['label']} Yearly Financial Tracking",
            [
                "Year",
                "Manual Amount",
                "Imported Amount",
                "Combined Total",
                "Manual Count",
                "Imported Count",
                "Renewals",
                "Full Registration",
                "New Applications",
                "Temporary",
                "Other",
            ],
            [
                [
                    row["period"],
                    row["manual_amount"],
                    row["imported_amount"],
                    row["total_amount"],
                    row["manual_count"],
                    row["imported_count"],
                    row["renewal_amount"],
                    row["full_registration_amount"],
                    row["new_application_amount"],
                    row["temporary_amount"],
                    row["other_amount"],
                ]
                for row in office_data["yearly_rows"]
            ],
        )
        _add_bar_chart(yearly_ws, f"{office_data['label']} Yearly Total", year_start, year_end, 4, "M3")

        recent_ws = wb.create_sheet(f"{office_data['label']} Transactions"[:31])
        _style_sheet(recent_ws, GOV_GREEN)
        _append_table(
            recent_ws,
            f"{office_data['label']} Recent Receipt Transactions",
            ["Source", "Reporting Date", "Source Date Issue", "Category", "Reference", "Amount (PGK)", "Status", "Detail"],
            [
                [
                    row["source"],
                    row["date"],
                    row["date_note"],
                    row["category"],
                    row["reference"],
                    row["amount"],
                    row["status"],
                    row["detail"],
                ]
                for row in office_data["recent_transactions"]
            ],
        )
        if office_data["date_quality_issues"]:
            _append_table(
                recent_ws,
                f"{office_data['label']} Flagged Date Issues",
                ["Source", "Original Source Date", "Reporting Date Used", "Reason", "Reference", "Amount (PGK)", "Detail", "Record ID"],
                [
                    [
                        row["source"],
                        row["source_date"],
                        row["reporting_date"],
                        row["reason"],
                        row["reference"],
                        row["amount"],
                        row["detail"],
                        row["record_id"],
                    ]
                    for row in office_data["date_quality_issues"]
                ],
            )

    output = BytesIO()
    if "nursing" in payload["office_keys"]:
        _append_nursing_source_excel(wb, {"nursing": {"nursing_source_coverage": build_nursing_source_coverage()}})
    if "medical" in payload["office_keys"]:
        _append_medical_source_excel(wb, {"medical": {"medical_source_coverage": build_medical_source_coverage()}})
    wb.save(output)
    return output.getvalue()


def build_financial_forecast_pdf(office=None, generated_by=None):
    payload = build_financial_forecast_payload(office, generated_by=generated_by)
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(letter), leftMargin=24, rightMargin=24, topMargin=52, bottomMargin=28)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("FinanceTitle", parent=styles["Heading1"], fontSize=16, leading=19, textColor=colors.HexColor(f"#{GOV_NAVY}"), alignment=1, spaceAfter=4)
    subtitle_style = ParagraphStyle("FinanceSubtitle", parent=styles["Normal"], fontSize=9, leading=11, textColor=colors.HexColor(f"#{GOV_GOLD}"), alignment=1, spaceAfter=8)
    section_style = ParagraphStyle("FinanceSection", parent=styles["Heading2"], fontSize=11, leading=13, textColor=colors.HexColor(f"#{GOV_GREEN}"), spaceBefore=8)
    normal = ParagraphStyle("FinanceNormal", parent=styles["Normal"], fontSize=8, leading=10)

    story = [
        Paragraph("National Department of Health", title_style),
        Paragraph("Regulatory Bodies Financial Forecast and Receipt Tracking Report", subtitle_style),
        Paragraph(
            f"Generated on {payload['generated_on']} by {payload['generated_by']}. This report separates Nursing Council and Medical Board financial tracking using live receipts and spreadsheet-imported payment rows.",
            normal,
        ),
        Spacer(1, 8),
    ]

    summary_rows = []
    for office_key in payload["office_keys"]:
        office_data = payload["offices"][office_key]
        summary_rows.extend([
            [f"{office_data['label']} Manual Receipts", office_data["manual_completed_total"]],
            [f"{office_data['label']} Imported Spreadsheet Receipt Amount", office_data["imported_total"]],
            [f"{office_data['label']} Imported Spreadsheet Rows Processed", office_data["imported_count"]],
            [f"{office_data['label']} Combined Total", office_data["combined_total"]],
            [f"{office_data['label']} Pending Manual Receipts", office_data["manual_pending_count"]],
            [f"{office_data['label']} Flagged Date Issues", office_data["date_quality_issue_count"]],
        ])
    story.append(_pdf_table(["Metric", "Value"], summary_rows, doc.width))

    for office_key in payload["office_keys"]:
        office_data = payload["offices"][office_key]
        story.extend([
            Spacer(1, 10),
            Paragraph(office_data["label"], section_style),
            _pdf_table(["Metric", "Value"], _financial_summary_rows(office_data), doc.width * 0.52),
            Spacer(1, 6),
            _pdf_table(["Category", "Amount (PGK)"], [[row["label"], row["amount"]] for row in office_data["category_rows"]], doc.width * 0.52),
            Spacer(1, 6),
            _pdf_table(
                ["Month", "Manual", "Imported", "Combined", "Renewals", "Full Registration", "New Applications"],
                [
                    [
                        row["period"],
                        row["manual_amount"],
                        row["imported_amount"],
                        row["total_amount"],
                        row["renewal_amount"],
                        row["full_registration_amount"],
                        row["new_application_amount"],
                    ]
                    for row in office_data["monthly_rows"][-12:]
                ],
                doc.width,
            ),
            Spacer(1, 6),
            _pdf_table(
                ["Forecast Month", "Projected Amount", "Lower Range", "Upper Range"],
                [
                    [row["period"], row["forecast_amount"], row["low_amount"], row["high_amount"]]
                    for row in office_data["forecast_rows"]
                ],
                doc.width * 0.58,
            ),
            Spacer(1, 6),
            _pdf_table(
                ["Guideline"],
                [[row] for row in office_data["guide_rows"]],
                doc.width,
            ),
        ])
        if office_data["date_quality_issues"]:
            story.extend([
                Spacer(1, 6),
                Paragraph("Flagged source-date issues", section_style),
                _pdf_table(
                    ["Source", "Original Date", "Reporting Date", "Reason", "Reference", "Amount"],
                    [
                        [
                            row["source"],
                            row["source_date"],
                            row["reporting_date"],
                            row["reason"],
                            row["reference"],
                            row["amount"],
                        ]
                        for row in office_data["date_quality_issues"][:12]
                    ],
                    doc.width,
                ),
            ])

    if "nursing" in payload["office_keys"]:
        story.append(Paragraph("Nursing source review counts below are excluded from financial totals until payment evidence is reconciled.", normal))
        _append_nursing_source_pdf(story, doc, {"nursing_source_coverage": build_nursing_source_coverage()}, section_style)
    if "medical" in payload["office_keys"]:
        story.append(Paragraph("Cadre coverage appendix: source review counts below are excluded from financial totals until reconciled payment evidence is accepted.", normal))
        _append_medical_source_pdf(story, doc, {"medical_source_coverage": build_medical_source_coverage()}, section_style)
    doc.build(story, onFirstPage=_draw_government_pdf_frame, onLaterPages=_draw_government_pdf_frame)
    return output.getvalue()


def build_financial_forecast_docx(office=None, generated_by=None):
    payload = build_financial_forecast_payload(office, generated_by=generated_by)
    doc = WordDocument()
    section = doc.sections[0]
    section.orientation = WD_ORIENTATION.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.top_margin = Inches(0.5)
    section.bottom_margin = Inches(0.5)
    section.left_margin = Inches(0.45)
    section.right_margin = Inches(0.45)

    logo_path = _ndoh_logo_path()
    if logo_path:
        logo_paragraph = doc.add_paragraph()
        logo_paragraph.alignment = 1
        logo_run = logo_paragraph.add_run()
        try:
            logo_run.add_picture(str(logo_path), width=Inches(0.7))
        except Exception:
            pass

    heading = doc.add_paragraph()
    run = heading.add_run("NATIONAL DEPARTMENT OF HEALTH")
    run.bold = True
    run.font.size = Pt(16)
    heading.alignment = 1

    subheading = doc.add_paragraph()
    run = subheading.add_run("Regulatory Bodies Financial Forecast and Receipt Tracking Report")
    run.bold = True
    run.font.size = Pt(12)
    subheading.alignment = 1

    meta = doc.add_paragraph(f"Generated on {payload['generated_on']} by {payload['generated_by']}. This report separates Nursing Council and Medical Board receipt tracking using manual receipts and spreadsheet-imported payment records.")
    meta.alignment = 1

    doc.add_paragraph("")
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    hdr[0].text = "Metric"
    hdr[1].text = "Value"
    for office_key in payload["office_keys"]:
        office_data = payload["offices"][office_key]
        for label, value in _financial_summary_rows(office_data):
            row = table.add_row().cells
            row[0].text = f"{office_data['label']} - {label}"
            row[1].text = str(value)

    for office_key in payload["office_keys"]:
        office_data = payload["offices"][office_key]
        doc.add_page_break()
        title = doc.add_paragraph()
        title_run = title.add_run(office_data["label"])
        title_run.bold = True
        title_run.font.size = Pt(14)

        guide_heading = doc.add_paragraph()
        guide_heading.add_run("How to understand this financial report").bold = True
        for guide_row in office_data["guide_rows"]:
            doc.add_paragraph(guide_row, style="List Bullet")

        category_table = doc.add_table(rows=1, cols=2)
        category_table.style = "Table Grid"
        category_table.rows[0].cells[0].text = "Receipt Category"
        category_table.rows[0].cells[1].text = "Amount (PGK)"
        for row_data in office_data["category_rows"]:
            row = category_table.add_row().cells
            row[0].text = row_data["label"]
            row[1].text = str(row_data["amount"])

        doc.add_paragraph("")
        monthly_table = doc.add_table(rows=1, cols=7)
        monthly_table.style = "Table Grid"
        headers = ["Month", "Manual", "Imported", "Combined", "Renewals", "Full Registration", "New Applications"]
        for idx, header in enumerate(headers):
            monthly_table.rows[0].cells[idx].text = header
        for row_data in office_data["monthly_rows"][-12:]:
            row = monthly_table.add_row().cells
            row[0].text = str(row_data["period"])
            row[1].text = str(row_data["manual_amount"])
            row[2].text = str(row_data["imported_amount"])
            row[3].text = str(row_data["total_amount"])
            row[4].text = str(row_data["renewal_amount"])
            row[5].text = str(row_data["full_registration_amount"])
            row[6].text = str(row_data["new_application_amount"])

        doc.add_paragraph("")
        forecast_table = doc.add_table(rows=1, cols=4)
        forecast_table.style = "Table Grid"
        headers = ["Forecast Month", "Projected Amount", "Lower Range", "Upper Range"]
        for idx, header in enumerate(headers):
            forecast_table.rows[0].cells[idx].text = header
        for row_data in office_data["forecast_rows"]:
            row = forecast_table.add_row().cells
            row[0].text = row_data["period"]
            row[1].text = str(row_data["forecast_amount"])
            row[2].text = str(row_data["low_amount"])
            row[3].text = str(row_data["high_amount"])

        if office_data["date_quality_issues"]:
            doc.add_paragraph("")
            issue_heading = doc.add_paragraph()
            issue_heading.add_run("Flagged source-date issues").bold = True
            issue_table = doc.add_table(rows=1, cols=6)
            issue_table.style = "Table Grid"
            issue_headers = ["Source", "Original Date", "Reporting Date", "Reason", "Reference", "Amount"]
            for idx, header in enumerate(issue_headers):
                issue_table.rows[0].cells[idx].text = header
            for issue in office_data["date_quality_issues"][:20]:
                row = issue_table.add_row().cells
                row[0].text = str(issue["source"])
                row[1].text = str(issue["source_date"])
                row[2].text = str(issue["reporting_date"])
                row[3].text = str(issue["reason"])
                row[4].text = str(issue["reference"])
                row[5].text = str(issue["amount"])

    output = BytesIO()
    if "nursing" in payload["office_keys"]:
        from apps.dashboard.nursing_report_coverage import append_nursing_coverage_docx
        doc.add_paragraph("Nursing source review counts are excluded from financial totals until payment evidence is reconciled.")
        append_nursing_coverage_docx(doc)
    if "medical" in payload["office_keys"]:
        from apps.dashboard.medical_report_coverage import append_medical_coverage_docx
        doc.add_paragraph("Source review counts in this appendix are excluded from financial totals until payment evidence is reconciled.")
        append_medical_coverage_docx(doc)
    doc.save(output)
    return output.getvalue()
