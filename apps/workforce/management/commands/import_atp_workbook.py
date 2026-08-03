from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.dashboard.registry_archive import active_import_record_queryset, upsert_archive_record
from apps.workforce.models import PracticingLicenseRecord
from apps.workforce.services.data_quality import audit_imported_license_rows, audit_professional_profiles
from apps.workforce.services.ndata_workbook_import import NDataWorkbookImporter


DEFAULT_ATP_WORKBOOK = Path(
    r"C:\Users\darre\OneDrive\Documents\ProjectApps\databasedocuments\spreadsheets\ATP_LATEST_FROM_JOYCE\2026 Current ATP-DATA Statistics & Tracking latest.xlsx"
)


class Command(BaseCommand):
    help = "Import the current Authority To Practice workbook into the Nursing Council analytics store."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            type=str,
            default=str(DEFAULT_ATP_WORKBOOK),
            help="Path to the ATP workbook.",
        )
        parser.add_argument(
            "--sync-live-profiles",
            action="store_true",
            help=(
                "Also create/update live professional and application rows. "
                "Leave disabled for ATP cycle imports so licence renewals do not inflate live worker totals."
            ),
        )
        parser.add_argument(
            "--sheet",
            dest="sheet_names",
            action="append",
            default=[],
            help=(
                "Optional exact worksheet tab to import. Repeat this option to import multiple tabs. "
                "When omitted, all supported ATP record and payment sheets are imported."
            ),
        )
        parser.add_argument(
            "--deduplicate-cycle-identities",
            action="store_true",
            help="Keep only one practicing-license row per governed practitioner identity in each ATP year.",
        )
        parser.add_argument(
            "--replace-year",
            type=int,
            help=(
                "After a successful import, archive older active Nursing ATP rows for this year. "
                "The new batch remains the sole active source for that ATP cycle."
            ),
        )

    def handle(self, *args, **options):
        workbook = Path(options["file"])
        if not workbook.exists():
            raise CommandError(f"Workbook not found: {workbook}")

        sheet_names = [name.strip() for name in options["sheet_names"] if name and name.strip()]
        replace_year = options.get("replace_year")
        archived_previous_rows = 0
        try:
            with transaction.atomic():
                importer = NDataWorkbookImporter(
                    workbook_path=workbook,
                    sync_live_profiles=options["sync_live_profiles"],
                    sheet_names=sheet_names,
                    deduplicate_cycle_identities=options["deduplicate_cycle_identities"],
                )
                batch = importer.import_workbook()
                if replace_year:
                    previous_rows = active_import_record_queryset(
                        PracticingLicenseRecord.objects.filter(
                            record_type="practicing_license",
                            record_year=replace_year,
                            target_model__in=("nursingprofessional", "midwife", "nurseaide"),
                        ).exclude(batch=batch),
                        scope="nursing",
                    )
                    for record in previous_rows.iterator():
                        upsert_archive_record(
                            record,
                            reason="inactive",
                            status="archived",
                            age=None,
                            latest_renewal_year=replace_year,
                            evidence={
                                "reason": "Superseded by a controlled current ATP cycle import.",
                                "replacement_batch_id": batch.pk,
                                "replacement_source": batch.source_file_name,
                            },
                            scope="nursing",
                        )
                        archived_previous_rows += 1
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        profile_audit = audit_professional_profiles(send_notifications=False)
        import_audit = audit_imported_license_rows(batch=batch)

        self.stdout.write(self.style.SUCCESS(f"Imported ATP workbook batch #{batch.id}"))
        self.stdout.write(f"Status: {batch.status}")
        self.stdout.write(f"Sheets processed: {batch.processed_sheets}/{batch.total_sheets}")
        if sheet_names:
            self.stdout.write(f"Selected sheets: {', '.join(sheet_names)}")
        if replace_year:
            self.stdout.write(f"Previous {replace_year} ATP rows archived: {archived_previous_rows}")
        self.stdout.write(f"Rows imported: {batch.processed_rows}")
        self.stdout.write(f"Missing profile audit: {profile_audit}")
        self.stdout.write(f"Missing import-row audit: {import_audit}")
        self.stdout.write(f"Summary: {batch.summary}")
