"""Read-only cleansing and alignment preview for Medical Board HEO workbooks.

This is deliberately not an importer.  It classifies a workbook, applies a
reviewable HEO field map, and returns aggregate quality/alignment counts only.
Personal values are used transiently for validation and opaque duplicate keys;
they are never returned, stored, promoted, or used to modify a registry row.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import re

from openpyxl import load_workbook

from apps.workforce.services.import_intelligence import normalise_label, schema_fingerprint


PROFILE_VERSION = "1.0"
HEO_CATEGORY = "Health Extension Officer"
HEO_SCOPE = "medical"
HEO_TARGET = "alliedhealth"
HEO_FORM_CODE = "HEO1"
MAX_HEADER_SCAN_ROWS = 12

# The database target is the controlled imported-record staging table.  HEO
# has no live professional model yet, so this must not create a MedicalDoctor
# or other main-profile row automatically.
HEO_DESTINATION = {
    "model": "workforce.PracticingLicenseRecord",
    "target_model": "other",
    "category": HEO_CATEGORY,
    "form_code": HEO_FORM_CODE,
    "promotion": "registrar_review_required",
}

HEADER_ALIASES = {
    "source_number": {"no", "no_", "number", "source_no"},
    "full_name": {"name", "names", "full_name", "officer_name"},
    "next_due_date": {"next_due_date", "next_due", "renewal_due_date"},
    "qualification_name": {"qualification", "qualification_designation"},
    "provisional_registration_no": {
        "provisional", "provisional_no", "provisional_registration_no", "provisional_registration",
    },
    "full_registration_no": {
        "full", "full_registration", "full_registration_no", "full_rego", "full_reg",
    },
    "practitioner_number": {
        "practitioner_no", "practitioner_number", "practitioners_no", "practioners_no",
    },
}

FIELD_ALIGNMENT = [
    {"source_concept": "source_number", "database_field": "source_row", "storage": "PracticingLicenseRecord.source_row", "rule": "Retain the worksheet row number as the authoritative source location."},
    {"source_concept": "full_name", "database_field": "full_name", "storage": "PracticingLicenseRecord.full_name", "rule": "Store as imported evidence only; do not use name-only matching or promotion."},
    {"source_concept": "next_due_date", "database_field": "record_year", "storage": "PracticingLicenseRecord.record_year", "rule": "Extract a plausible source year; otherwise flag for review."},
    {"source_concept": "qualification_name", "database_field": "qualification_name", "storage": "PracticingLicenseRecord.qualification_name", "rule": "Retain as source qualification evidence."},
    {"source_concept": "practitioner_number", "database_field": "practitioner_number", "storage": "PracticingLicenseRecord.practitioner_number", "rule": "Primary alignment identifier when present; no automatic merge."},
    {"source_concept": "full_registration_no", "database_field": "registration_no", "storage": "PracticingLicenseRecord.registration_no", "rule": "Fallback alignment identifier only when practitioner number is unavailable."},
    {"source_concept": "provisional_registration_no", "database_field": "raw_payload.provisional_registration_no", "storage": "Imported source payload", "rule": "Keep as evidence and classify the record as provisional when no full registration exists."},
]

SUMMARY_MARKERS = {"names", "name", "total", "grand total", "subtotal", "listing starts here"}
PLACEHOLDERS = {"", "-", "--", "n/a", "na", "none", "null", "unknown", "tba", "tbd"}


class HEOPreviewError(ValueError):
    """Raised when a workbook cannot be safely treated as an HEO listing."""


def _text(value):
    return " ".join(str(value or "").strip().split())


def _normal(value):
    return _text(value).upper()


def _identifier(value):
    return re.sub(r"[^A-Z0-9]+", "", _normal(value))


def _year(value):
    years = [int(match.group(0)) for match in re.finditer(r"(?:19|20)\d{2}", _text(value))]
    return max(years) if years else None


def _header_map(values):
    mapped = {}
    for index, value in enumerate(values):
        label = normalise_label(value)
        for concept, aliases in HEADER_ALIASES.items():
            if label in aliases and concept not in mapped:
                mapped[concept] = index
                break
    return mapped


def _find_header(worksheet):
    best = (None, [], {})
    for row_number, row in enumerate(
        worksheet.iter_rows(min_row=1, max_row=min(worksheet.max_row or 0, MAX_HEADER_SCAN_ROWS), values_only=True),
        start=1,
    ):
        values = [_text(value) for value in row]
        mapped = _header_map(values)
        score = len(mapped)
        if score > len(best[2]):
            best = (row_number, values, mapped)
    row_number, values, mapped = best
    if "full_name" not in mapped or len(mapped) < 3:
        return None, [], {}
    return row_number, values, mapped


def _value(row, mapping, concept):
    index = mapping.get(concept)
    return _text(row[index] if index is not None and index < len(row) else "")


def _row_disposition(row, mapping):
    values = [_text(value) for value in row]
    if not any(values):
        return "blank", "blank_row"
    name = _value(row, mapping, "full_name")
    normalized_name = _normal(name).lower()
    if not name:
        return "quarantine", "missing_name"
    if normalized_name in SUMMARY_MARKERS or any(marker in normalized_name for marker in ("grand total", "subtotal")):
        return "quarantine", "summary_or_header_row"
    if normalized_name in PLACEHOLDERS or re.fullmatch(r"[\d\W_]+", name):
        return "quarantine", "invalid_name"
    return "candidate", ""


def _record_type(row, mapping):
    if _value(row, mapping, "full_registration_no"):
        return "full"
    if _value(row, mapping, "provisional_registration_no"):
        return "provisional"
    return "workforce_listing"


def _identity_key(row, mapping, *, sheet_name, row_number):
    # The digest is used only during this preview to count exact repeated
    # source identities.  The original values never enter a report or file.
    practitioner = _identifier(_value(row, mapping, "practitioner_number"))
    registration = (
        practitioner
        or _identifier(_value(row, mapping, "full_registration_no"))
        or _identifier(_value(row, mapping, "provisional_registration_no"))
    )
    # The controlled importer assigns a source-derived fallback when every
    # registration reference is missing. Preserve that behaviour here: two
    # people must not be deduplicated merely because their names are alike.
    if not registration:
        registration = f"SOURCE-{normalise_label(sheet_name)}-{row_number}"
    source = "|".join((
        _normal(_value(row, mapping, "full_name")),
        HEO_CATEGORY.upper(),
        registration,
        practitioner,
        str(_year(_value(row, mapping, "next_due_date")) or ""),
    ))
    return sha256(source.encode("utf-8")).hexdigest()


def _existing_heo_identifiers():
    """Return read-only existing HEO references, normalised in process only."""

    from apps.workforce.models import PracticingLicenseRecord

    queryset = PracticingLicenseRecord.objects.filter(
        target_model="other",
        category__icontains="health extension officer",
    ).only("registration_no", "practitioner_number")
    references = set()
    for item in queryset.iterator(chunk_size=1000):
        references.update(filter(None, (_identifier(item.registration_no), _identifier(item.practitioner_number))))
    return references


def _sheet_report(worksheet, *, compare_existing=False, approved_schema_fingerprints=frozenset()):
    header_row, headers, mapping = _find_header(worksheet)
    if not header_row:
        return {
            "sheet_name": worksheet.title,
            "status": "quarantined",
            "reason": "No safe HEO header row was found.",
            "source_schema": {"header_row": None, "header_count": 0, "schema_fingerprint": ""},
            "statistics": {},
        }

    existing_references = _existing_heo_identifiers() if compare_existing else set()
    dispositions = Counter()
    quality = Counter()
    record_types = Counter()
    field_coverage = Counter()
    identities = Counter()
    alignment = Counter()
    for row_number, row in enumerate(worksheet.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        disposition, reason = _row_disposition(row, mapping)
        dispositions[disposition] += 1
        if reason:
            quality[reason] += 1
        if disposition != "candidate":
            continue
        for concept in mapping:
            if _value(row, mapping, concept):
                field_coverage[concept] += 1
        record_types[_record_type(row, mapping)] += 1
        key = _identity_key(row, mapping, sheet_name=worksheet.title, row_number=row_number)
        if key:
            identities[key] += 1
        reference = _identifier(_value(row, mapping, "practitioner_number")) or _identifier(_value(row, mapping, "full_registration_no"))
        if not reference:
            alignment["missing_alignment_identifier"] += 1
        elif compare_existing and reference in existing_references:
            alignment["exact_existing_identifier"] += 1
        else:
            alignment["new_or_review_required"] += 1

    duplicate_rows = sum(count - 1 for count in identities.values() if count > 1)
    if duplicate_rows:
        quality["exact_duplicate_candidate"] += duplicate_rows
    schema_fingerprint_value = schema_fingerprint(headers, sheet_name=worksheet.title)
    return {
        "sheet_name": worksheet.title,
        "status": "review_required",
        "source_schema": {
            "header_row": header_row,
            "header_count": len(headers),
            "schema_fingerprint": schema_fingerprint_value,
            "recognised_headers": sorted(mapping),
        },
        "field_map": [
            {"source_header": headers[index], "source_concept": concept}
            for concept, index in sorted(mapping.items())
        ],
        "statistics": {
            "rows_examined": sum(dispositions.values()),
            "candidate_rows": dispositions["candidate"],
            "blank_rows": dispositions["blank"],
            "quarantined_rows": dispositions["quarantine"],
            "record_type_candidates": dict(sorted(record_types.items())),
            "field_nonempty_counts": dict(sorted(field_coverage.items())),
            "quality_flags": dict(sorted(quality.items())),
            "duplicate_candidate_rows": duplicate_rows,
            "existing_alignment": dict(sorted(alignment.items())),
        },
        "approved_structural_profile_used": schema_fingerprint_value in approved_schema_fingerprints,
        # Internal-only opaque keys allow the workbook-level report to count
        # repeated rows across sheets. They are removed before the result is
        # returned to a command, file, user, or future learning profile.
        "_identity_counts": identities,
    }


def analyse_heo_workbook(workbook_path, *, compare_existing=False, approved_schema_fingerprints=frozenset()):
    """Return a privacy-safe, non-persisting HEO cleansing/alignment report."""

    path = Path(workbook_path)
    if not path.is_file():
        raise HEOPreviewError(f"Workbook not found: {path}")
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except (OSError, ValueError) as exc:
        raise HEOPreviewError(f"Workbook could not be read safely: {exc}") from exc
    try:
        reports = [
            _sheet_report(
                sheet,
                compare_existing=compare_existing,
                approved_schema_fingerprints=approved_schema_fingerprints,
            )
            for sheet in workbook.worksheets
        ]
    finally:
        workbook.close()

    recognised = [report for report in reports if report["status"] == "review_required"]
    if not recognised:
        raise HEOPreviewError("No sheet contains the required HEO person-and-identifier header structure.")
    workbook_identities = Counter()
    for report in reports:
        workbook_identities.update(report.pop("_identity_counts", Counter()))
    total_candidates = sum(report.get("statistics", {}).get("candidate_rows", 0) for report in recognised)
    repeated_rows = sum(count - 1 for count in workbook_identities.values() if count > 1)
    proposed_profiles = [
        {
            "profile_version": PROFILE_VERSION,
            "approval_status": "proposed",
            "learning_scope": "structural_schema_only",
            "schema_fingerprint": report["source_schema"]["schema_fingerprint"],
            "office_scope": HEO_SCOPE,
            "record_classification": HEO_TARGET,
            "destination": HEO_DESTINATION,
            "field_concepts": report["field_map"],
            "stores_personal_values": False,
            "requires_authorised_review": True,
        }
        for report in recognised
    ]
    return {
        "preview_only": True,
        "database_writes": False,
        "automatic_promotion": False,
        "source_file_name": path.name,
        "classification": {
            "office_scope": "Medical Board",
            "scope_key": HEO_SCOPE,
            "record_classification": HEO_TARGET,
            "form_code": HEO_FORM_CODE,
            "confidence": 0.99,
            "evidence": "HEO workbook structure and recognised HEO headers.",
        },
        "destination": HEO_DESTINATION,
        "field_alignment": FIELD_ALIGNMENT,
        "sheet_reports": reports,
        "workbook_statistics": {
            "candidate_rows_before_deduplication": total_candidates,
            "exact_duplicate_candidate_rows": repeated_rows,
            "unique_candidate_rows_after_deduplication": total_candidates - repeated_rows,
            "deduplication_rule": "Exact normalised name plus available practitioner, full-registration and provisional-registration references; no name-only merge or promotion.",
        },
        "learning": {
            "learning_scope": "structural_schema_only",
            "stores_personal_values": False,
            "requires_authorised_review": True,
            "reusable_only_after_exact_schema_approval": True,
            "approved_profiles_used": sum(
                1 for report in recognised if report["approved_structural_profile_used"]
            ),
            "proposed_profiles": proposed_profiles,
        },
        "safety_notes": [
            "No source row, identity value, or database record was created or modified.",
            "HEO source rows are proposed for controlled import staging only; no live professional profile is created automatically.",
            "Statistics are aggregate preview counts and require authorised data-quality review before reporting.",
            "Learning is limited to approved structural mappings, never unsupervised personal data or automatic registry changes.",
        ],
    }
