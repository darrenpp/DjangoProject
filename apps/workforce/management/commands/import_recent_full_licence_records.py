from datetime import date
from pathlib import Path
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from apps.workforce.management.commands.import_nursing_license_workbook import (
    clean_identifier,
    normalize_name,
    normalize_registration_no,
    normalize_text,
    parse_date,
    split_name,
)
from apps.workforce.models import (
    DataImportBatch,
    ImportedWorkbookSheet,
    PracticingLicenseRecord,
)


def comparison_key(value):
    return re.sub(r"[^A-Z0-9]", "", normalize_text(value).upper())


class Command(BaseCommand):
    help = (
        "Import the most recent non-future full-licence cohort from a side-by-side "
        "Nursing Council provisional/full-licence workbook without duplicating existing records."
    )

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True)
        parser.add_argument(
            "--year",
            type=int,
            default=0,
            help="Issued year to import. Defaults to the latest non-future year in the full-licence section.",
        )
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        workbook_path = Path(options["file"]).resolve()
        if not workbook_path.exists():
            raise CommandError(f"Workbook not found: {workbook_path}")

        rows, source_sheet, rejected = self._read_full_licence_rows(workbook_path)
        eligible = [row for row in rows if row["issued_date"] and row["issued_date"] <= date.today()]
        if not eligible:
            raise CommandError("No non-future full-licence rows with valid issue dates were found.")

        selected_year = options["year"] or max(row["issued_date"].year for row in eligible)
        selected = [row for row in eligible if row["issued_date"].year == selected_year]
        if not selected:
            raise CommandError(f"No eligible full-licence records were found for {selected_year}.")

        unique_rows, duplicate_rows, conflicting_rows = self._deduplicate(selected)
        existing_keys = {
            comparison_key(value)
            for value in PracticingLicenseRecord.objects.exclude(registration_no="")
            .values_list("registration_no", flat=True)
            if comparison_key(value)
        }
        matched_rows = [row for row in unique_rows if comparison_key(row["registration_no"]) in existing_keys]
        new_rows = [row for row in unique_rows if comparison_key(row["registration_no"]) not in existing_keys]

        summary = {
            "selected_year": selected_year,
            "source_rows_selected": len(selected),
            "unique_rows": len(unique_rows),
            "existing_records_matched": len(matched_rows),
            "new_records": len(new_rows),
            "duplicate_source_rows_skipped": duplicate_rows,
            "conflicting_registration_rows_skipped": conflicting_rows,
            "future_or_invalid_rows_rejected": rejected,
        }
        self._write_summary(summary)
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("Dry run selected. No database records were changed."))
            return

        with transaction.atomic():
            batch = DataImportBatch.objects.create(
                source_file_name=workbook_path.name,
                source_file_path=str(workbook_path),
                source_kind="nursing_full_licence_recent",
                status="running",
                total_sheets=1,
                total_rows=len(selected),
            )
            sheet = ImportedWorkbookSheet.objects.create(
                batch=batch,
                sheet_name=source_sheet,
                sheet_type="full_licence_recent",
                raw_rows=len(selected),
                imported_rows=0,
                skipped_rows=len(matched_rows) + duplicate_rows + conflicting_rows,
                status="pending",
            )
            created = 0
            for row in new_rows:
                PracticingLicenseRecord.objects.create(
                    batch=batch,
                    sheet=sheet,
                    record_type="full",
                    target_model=row["target_model"],
                    source_sheet_name=source_sheet,
                    source_row=row["source_row"],
                    record_year=selected_year,
                    full_name=row["full_name"],
                    first_name=row["first_name"],
                    last_name=row["last_name"],
                    registration_no=row["registration_no"],
                    issued_date=row["issued_date"],
                    qualification_name=row["qualification_name"],
                    category=row["category"],
                    workplace_address=row["address"],
                    province=row["location"],
                    applicant_type="national",
                    raw_payload={
                        "source_workbook": workbook_path.name,
                        "full_licence_prefix": row["prefix"],
                        "full_licence_number": row["number"],
                        "specialist": row["specialist"],
                        "comparison": "new registration after normalized existing-record comparison",
                    },
                )
                created += 1

            sheet.imported_rows = created
            sheet.status = "processed"
            sheet.save(update_fields=["imported_rows", "status"])
            batch.status = "completed"
            batch.processed_sheets = 1
            batch.processed_rows = created
            batch.completed_at = timezone.now()
            batch.summary = {**summary, "created_records": created}
            batch.save(update_fields=[
                "status", "processed_sheets", "processed_rows", "completed_at", "summary",
            ])

        self.stdout.write(self.style.SUCCESS(
            f"Imported {created} unique {selected_year} full-licence records in batch #{batch.pk}."
        ))

    def _read_full_licence_rows(self, workbook_path):
        workbook = load_workbook(workbook_path, read_only=True, data_only=True)
        worksheet = workbook.active
        rows = []
        rejected = 0
        for source_row, values in enumerate(
            worksheet.iter_rows(min_row=5, max_col=18, values_only=True),
            start=5,
        ):
            name = normalize_name(values[10])
            prefix = clean_identifier(values[11])
            number = clean_identifier(values[12])
            registration_no = normalize_registration_no(prefix, number)
            issued_date = parse_date(values[13])
            if not name or not registration_no:
                continue
            if not issued_date or issued_date > date.today():
                rejected += 1
            first_name, last_name = split_name(name)
            specialist = normalize_text(values[16])
            category = normalize_text(values[17]) or specialist or "Registered Nurse"
            profession_text = f"{specialist} {category}".lower()
            target_model = "midwife" if "midwi" in profession_text else "nursingprofessional"
            rows.append({
                "source_row": source_row,
                "full_name": name,
                "first_name": first_name,
                "last_name": last_name,
                "prefix": prefix,
                "number": number,
                "registration_no": registration_no,
                "issued_date": issued_date,
                "address": normalize_text(values[14]),
                "location": normalize_text(values[15]),
                "specialist": specialist,
                "category": category,
                "qualification_name": specialist or category,
                "target_model": target_model,
            })
        return rows, worksheet.title, rejected

    def _deduplicate(self, rows):
        selected = {}
        duplicate_rows = 0
        conflicting_rows = 0
        for row in sorted(rows, key=lambda item: (item["issued_date"], item["source_row"]), reverse=True):
            key = comparison_key(row["registration_no"])
            existing = selected.get(key)
            if existing:
                if existing["full_name"].upper() != row["full_name"].upper():
                    conflicting_rows += 1
                else:
                    duplicate_rows += 1
                continue
            selected[key] = row
        return list(selected.values()), duplicate_rows, conflicting_rows

    def _write_summary(self, summary):
        self.stdout.write(f"Selected issue year: {summary['selected_year']}")
        self.stdout.write(f"Source rows selected: {summary['source_rows_selected']}")
        self.stdout.write(f"Unique registrations: {summary['unique_rows']}")
        self.stdout.write(f"Already in database: {summary['existing_records_matched']}")
        self.stdout.write(f"New records ready: {summary['new_records']}")
        self.stdout.write(f"Duplicate source rows skipped: {summary['duplicate_source_rows_skipped']}")
        self.stdout.write(f"Conflicting registration rows skipped: {summary['conflicting_registration_rows_skipped']}")
        self.stdout.write(f"Future/invalid dated rows rejected: {summary['future_or_invalid_rows_rejected']}")
