"""Align the Nursing Council integrated Excel dashboard with current platform ATP data."""

from collections import Counter, defaultdict
from copy import copy
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import shutil
import sys

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "NDOH_regulatory_bodies.settings")

import django

django.setup()

from django.db.models import Max
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo

from apps.dashboard.registry_archive import active_import_record_queryset
from apps.workforce.models import PracticingLicenseRecord
from apps.workforce.services.data_quality import quality_approved_import_records
from apps.workforce.services.reference_normalization import (
    canonical_cadre_label,
    canonical_facility_label,
    canonical_institution_label,
)


WORKBOOK_PATH = (
    BASE_DIR / "reports" / "Nursing_Council_Data_Analytics_2026"
    / "PNG_Nursing_Council_Integrated_Dashboard_Model.xlsx"
)
BACKUP_PATH = WORKBOOK_PATH.with_name(
    f"{WORKBOOK_PATH.stem}_BACKUP_BEFORE_ATP_UPDATE{WORKBOOK_PATH.suffix}"
)
FACT_HEADERS = [
    "Record_ID", "Lifecycle_Stage", "Licence_Status", "Lifecycle_Order", "Cycle_Year",
    "Event_Date", "Full_Name", "Name_Key", "Person_Group_Key", "Identity_Confidence",
    "DOB", "Sex", "Age", "Cadre", "Cadre_Group", "Profession_Speciality_Raw",
    "Formal_Qualification", "Registration_No", "Practitioner_No", "Registration_Link_Key",
    "Institution", "Facility", "Province", "Organization_Type", "Nationality_Group",
    "Country", "Source_Workbook", "Source_Sheet", "Source_Row", "Include_In_Official_Totals",
    "Data_Quality_Flags", "Completeness_Score", "Record_Quality",
]
PLATFORM_HEADERS = [
    "Platform_Record_ID", "Record_Type", "Target_Model", "Record_Year", "Full_Name",
    "First_Name", "Last_Name", "Gender", "DOB", "Registration_No", "Practitioner_No",
    "Applicant_Type", "Qualification", "Cadre", "Institution", "Workplace", "Province",
    "Issued_Date", "Source_Workbook", "Source_Sheet", "Source_Row", "Batch_ID",
    "Quality_Status", "Platform_Link_Key",
]


def _clean(value):
    return " ".join(str(value or "").split())


def _key(value):
    return re.sub(r"[^A-Z0-9]", "", _clean(value).upper())


def _cadre(value, target_model):
    text = _clean(value).casefold()
    if target_model == "midwife" or "midwi" in text:
        return "Midwife"
    if target_model == "nurseaide" or "nurse aide" in text:
        return "Nurse Aide"
    if "acute" in text:
        return "Acute Care Nurse"
    if "paed" in text or "pediat" in text or "child health" in text:
        return "Paediatric Nurse"
    if "mental" in text:
        return "Mental Health Nurse"
    if "eye" in text:
        return "Eye Care Nurse"
    if "maternal" in text:
        return "Maternal & Child Health Nurse"
    if "enrolled" in text:
        return "Enrolled Nurse"
    if "nurs" in text:
        return "Registered Nurse"
    return "Unclassified / Other Cadre"


def _organization_type(value):
    text = _clean(value).casefold()
    if not text:
        return "Unknown / Not Stated"
    if "catholic" in text:
        return "Catholic Health Services"
    if "church" in text or "christian" in text or "lutheran" in text or "adventist" in text:
        return "Christian Health Services"
    if "private" in text or "pacific international" in text or "paradise" in text:
        return "Private Organization"
    if "provincial health authority" in text or " pha" in f" {text}":
        return "Provincial Health Authority (PHA)"
    return "Other / Unclassified Health Facility"


def _age(dob):
    if not dob:
        return None
    today = date.today()
    value = dob.date() if isinstance(dob, datetime) else dob
    result = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
    return result if 16 <= result <= 90 else None


def _platform_rows():
    current = active_import_record_queryset(
        PracticingLicenseRecord.objects.filter(
            record_type="practicing_license",
            record_year=2026,
            target_model__in=("nursingprofessional", "midwife", "nurseaide"),
        ),
        scope="nursing",
    )
    latest_batch = current.aggregate(value=Max("batch_id"))["value"]
    governed = quality_approved_import_records(current.filter(batch_id=latest_batch)).select_related("batch")
    return latest_batch, list(governed.order_by("full_name", "registration_no", "id"))


def _fact_row(record):
    full_name = _clean(record.full_name)
    registration_link = _key(record.registration_no) or _key(record.practitioner_number)
    person_key = full_name.upper() or registration_link
    cadre = _cadre(record.category or record.qualification_name, record.target_model)
    applicant_type = _clean(record.applicant_type).casefold()
    fields_present = sum(bool(value) for value in (
        full_name, record.registration_no, record.practitioner_number, record.category,
        record.workplace_address, record.province, record.date_of_birth,
    ))
    completeness = round(fields_present / 7 * 100, 1)
    quality = "High" if completeness >= 70 else "Medium"
    return [
        f"ATP-PLATFORM-{record.pk}", "Authority to Practice", "ATP / Renewal", 3, 2026,
        record.issued_date.isoformat() if record.issued_date else "",
        full_name, full_name.upper(), person_key, "High - governed identifier" if registration_link else "Low - name only",
        record.date_of_birth, _clean(record.gender), _age(record.date_of_birth), canonical_cadre_label(cadre),
        "Midwifery" if cadre == "Midwife" else "Nursing",
        _clean(record.category), _clean(record.qualification_name),
        _clean(record.registration_no), _clean(record.practitioner_number), registration_link,
        canonical_institution_label(record.institution_name, scope="nursing"),
        canonical_facility_label(record.workplace_address), _clean(record.province),
        _organization_type(record.workplace_address),
        "Overseas" if applicant_type == "overseas" else "National" if applicant_type == "national" else "Unknown",
        "" if applicant_type == "overseas" else "Papua New Guinea",
        record.batch.source_file_name, record.source_sheet_name, record.source_row,
        "Yes", "", completeness, quality,
    ]


def _platform_row(record, batch_id):
    cadre = _cadre(record.category or record.qualification_name, record.target_model)
    return [
        record.pk, record.get_record_type_display(), record.get_target_model_display(), record.record_year,
        _clean(record.full_name), _clean(record.first_name), _clean(record.last_name), _clean(record.gender),
        record.date_of_birth, _clean(record.registration_no), _clean(record.practitioner_number),
        _clean(record.applicant_type), _clean(record.qualification_name), canonical_cadre_label(cadre),
        canonical_institution_label(record.institution_name, scope="nursing"),
        canonical_facility_label(record.workplace_address), _clean(record.province),
        record.issued_date, record.batch.source_file_name, record.source_sheet_name, record.source_row,
        batch_id, "Quality approved", _key(record.registration_no) or _key(record.practitioner_number),
    ]


def _replace_sheet_rows(worksheet, headers, rows, table_name):
    if worksheet.max_row:
        worksheet.delete_rows(1, worksheet.max_row)
    worksheet.append(headers)
    for row in rows:
        worksheet.append(row)
    header_fill = PatternFill("solid", fgColor="075C45")
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = f"A1:{worksheet.cell(worksheet.max_row, worksheet.max_column).coordinate}"
    for table in list(worksheet.tables.values()):
        del worksheet.tables[table.name]
    table = Table(
        displayName=table_name,
        ref=f"A1:{worksheet.cell(worksheet.max_row, worksheet.max_column).coordinate}",
    )
    table.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium4", showFirstColumn=False, showLastColumn=False,
        showRowStripes=True, showColumnStripes=False,
    )
    worksheet.add_table(table)


def _fact_dicts(rows):
    return [dict(zip(FACT_HEADERS, row)) for row in rows]


def _canonicalize_fact_row(row):
    """Keep retained workbook history on the same label rules as new ATP rows."""
    values = list(row[:len(FACT_HEADERS)])
    values.extend([""] * (len(FACT_HEADERS) - len(values)))
    indexes = {header: index for index, header in enumerate(FACT_HEADERS)}
    values[indexes["Cadre"]] = canonical_cadre_label(values[indexes["Cadre"]])
    values[indexes["Institution"]] = canonical_institution_label(
        values[indexes["Institution"]],
        scope="nursing",
    )
    values[indexes["Facility"]] = canonical_facility_label(values[indexes["Facility"]])
    return values


def _update_year_stage(workbook, facts):
    counts = defaultdict(Counter)
    for row in facts:
        year = row["Cycle_Year"] if isinstance(row["Cycle_Year"], int) else "Unknown"
        counts[year][row["Lifecycle_Stage"]] += 1
    years = sorted((year for year in counts if isinstance(year, int))) + (
        ["Unknown"] if "Unknown" in counts else []
    )
    rows = [
        [
            year,
            counts[year]["Provisional Licence"],
            counts[year]["Full Licence"],
            counts[year]["Authority to Practice"],
            sum(counts[year].values()),
        ]
        for year in years
    ]
    _replace_sheet_rows(
        workbook["Year_Stage"],
        ["Year", "Provisional Licence", "Full Licence", "Authority to Practice", "Grand Total"],
        rows,
        "YearStage",
    )
    return counts


def _update_cadre_stage(workbook, facts):
    counts = defaultdict(Counter)
    groups = {}
    for row in facts:
        cadre = _clean(row["Cadre"]) or "Unclassified / Other Cadre"
        groups[cadre] = _clean(row["Cadre_Group"]) or "Unclassified"
        counts[cadre][row["Lifecycle_Stage"]] += 1
    rows = []
    for cadre in sorted(counts, key=lambda value: (-sum(counts[value].values()), value)):
        values = counts[cadre]
        rows.append([
            cadre, groups[cadre], values["Provisional Licence"], values["Full Licence"],
            values["Authority to Practice"], sum(values.values()),
        ])
    _replace_sheet_rows(
        workbook["Cadre_Stage"],
        ["Cadre", "Cadre_Group", "Provisional Licence", "Full Licence", "Authority to Practice", "Grand Total"],
        rows,
        "CadreStage",
    )
    return rows


def _update_dashboard_data(workbook, facts, year_counts, cadre_rows):
    sheet = workbook["Dashboard_Data"]
    stage_counts = Counter(row["Lifecycle_Stage"] for row in facts)
    for row_number, stage in ((3, "Provisional Licence"), (4, "Full Licence"), (5, "Authority to Practice")):
        sheet.cell(row_number, 2).value = stage_counts[stage]
    for row_number in range(10, 28):
        year = sheet.cell(row_number, 1).value
        sheet.cell(row_number, 2).value = year_counts[year]["Provisional Licence"]
        sheet.cell(row_number, 3).value = year_counts[year]["Full Licence"]
        sheet.cell(row_number, 4).value = year_counts[year]["Authority to Practice"]
    for offset, row in enumerate(cadre_rows[:10], start=32):
        for column, value in enumerate(row, start=1):
            sheet.cell(offset, column).value = value

    official_atp = [row for row in facts if row["Lifecycle_Stage"] == "Authority to Practice"]
    for start, key, label in (
        (46, "Organization_Type", None),
        (56, "Nationality_Group", None),
        (63, "Record_Quality", None),
    ):
        counter = Counter(_clean(row[key]) or "Unknown / Not Stated" for row in official_atp)
        limit = 6 if start == 46 else 3
        for index, (name, count) in enumerate(counter.most_common(limit), start=start):
            sheet.cell(index, 1).value = name
            sheet.cell(index, 2).value = count
    facility_counter = Counter(
        (_clean(row["Facility"]), _clean(row["Province"]), _clean(row["Organization_Type"]))
        for row in official_atp if _clean(row["Facility"])
    )
    for row_number, ((facility, province, org_type), count) in enumerate(
        facility_counter.most_common(20), start=70
    ):
        sheet.cell(row_number, 1).value = facility
        sheet.cell(row_number, 2).value = province
        sheet.cell(row_number, 3).value = org_type
        sheet.cell(row_number, 4).value = count


def _update_metadata(workbook, batch_id, records, old_atp_2026, new_atp_2026):
    sheet = workbook["ReadMe_Source_Audit"]
    start = sheet.max_row + 2
    metadata = [
        ("Platform Alignment Update", date.today().isoformat()),
        ("Platform ATP batch", batch_id),
        ("Governed ATP 2026 rows", len(records)),
        ("Previous workbook ATP 2026 rows", old_atp_2026),
        ("ATP 2026 net increase", new_atp_2026 - old_atp_2026),
        ("Platform source model", "workforce.PracticingLicenseRecord"),
        ("Quality rule", "High-risk import records excluded"),
        ("Identity key", "Normalized registration_no, then practitioner_number"),
        ("Update script", "scripts/update_integrated_dashboard_model.py"),
    ]
    for offset, (label, value) in enumerate(metadata, start=start):
        sheet.cell(offset, 1).value = label
        sheet.cell(offset, 2).value = value
    sheet.cell(start, 1).font = Font(bold=True, color="075C45")


def main():
    if not WORKBOOK_PATH.exists():
        raise FileNotFoundError(WORKBOOK_PATH)
    batch_id, records = _platform_rows()
    if not records:
        raise RuntimeError("No governed current ATP records were found.")
    if not BACKUP_PATH.exists():
        shutil.copy2(WORKBOOK_PATH, BACKUP_PATH)

    workbook = load_workbook(WORKBOOK_PATH, data_only=False)
    fact_sheet = workbook["Fact_Lifecycle"]
    source_rows = list(fact_sheet.iter_rows(min_row=2, values_only=True))
    retained_rows = [
        _canonicalize_fact_row(row)
        for row in source_rows
        if not (row[1] == "Authority to Practice" and row[4] == 2026)
    ]
    old_atp_2026 = len(source_rows) - len(retained_rows)
    current_fact_rows = [_fact_row(record) for record in records]
    all_rows = retained_rows + current_fact_rows
    _replace_sheet_rows(fact_sheet, FACT_HEADERS, all_rows, "FactLifecycle")

    platform_sheet = (
        workbook["Platform_ATP_Current"]
        if "Platform_ATP_Current" in workbook.sheetnames
        else workbook.create_sheet("Platform_ATP_Current", 5)
    )
    _replace_sheet_rows(
        platform_sheet,
        PLATFORM_HEADERS,
        [_platform_row(record, batch_id) for record in records],
        "PlatformATPCurrent",
    )

    facts = _fact_dicts(all_rows)
    year_counts = _update_year_stage(workbook, facts)
    cadre_rows = _update_cadre_stage(workbook, facts)
    _update_dashboard_data(workbook, facts, year_counts, cadre_rows)
    _update_metadata(workbook, batch_id, records, old_atp_2026, len(current_fact_rows))

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    workbook.save(WORKBOOK_PATH)

    verification = {
        "workbook": str(WORKBOOK_PATH),
        "backup": str(BACKUP_PATH),
        "platform_batch": batch_id,
        "previous_atp_2026": old_atp_2026,
        "updated_atp_2026": len(current_fact_rows),
        "net_increase": len(current_fact_rows) - old_atp_2026,
        "fact_rows": len(all_rows),
        "platform_atp_rows": len(records),
    }
    print(json.dumps(verification, indent=2))


if __name__ == "__main__":
    main()
