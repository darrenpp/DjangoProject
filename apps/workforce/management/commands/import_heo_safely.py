"""Run the review-gated, idempotent Medical Board HEO staging importer."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.workforce.services.heo_safe_import import HEOSafeImportError, HEOSafeWorkbookImporter


class Command(BaseCommand):
    help = (
        "Dry-run a controlled HEO staging import by default. --apply requires an "
        "approved exact-schema profile and explicit approval reference."
    )

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="HEO workbook to inspect or import.")
        parser.add_argument("--approved-profile", default="", help="Approved HEO structural-profile JSON.")
        parser.add_argument("--approval-reference", default="", help="Authorised registrar approval reference in the profile.")
        parser.add_argument("--apply", action="store_true", help="Create only eligible HEO staging records after every safety gate passes.")
        parser.add_argument("--dry-run", action="store_true", help="Explicitly retain the default no-write mode.")
        parser.add_argument("--output", default="", help="Optional new JSON plan/result file. Existing files are never overwritten.")

    @staticmethod
    def _write_output(path_value, payload):
        if not path_value:
            return
        path = Path(path_value)
        if path.exists():
            raise CommandError(f"Refusing to overwrite existing output: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    def handle(self, *args, **options):
        if options["apply"] and options["dry_run"]:
            raise CommandError("Use either the default/--dry-run mode or --apply, not both.")
        try:
            importer = HEOSafeWorkbookImporter.from_approved_profile(
                options["file"],
                approval_profile=options["approved_profile"],
                approval_reference=options["approval_reference"],
            )
            plan = importer.build_plan()
            result = importer.apply(plan) if options["apply"] else plan
        except HEOSafeImportError as exc:
            raise CommandError(str(exc)) from exc

        self._write_output(options["output"], result)
        mode = "APPLIED" if options["apply"] else "DRY RUN"
        statistics = result["statistics"]
        self.stdout.write(self.style.SUCCESS(f"HEO safe import {mode} complete."))
        self.stdout.write(
            "Candidates: {candidate_rows}; eligible new: {eligible_new_records}; "
            "existing skipped: {existing_identifier_skipped}; quarantined: {quarantined_rows}.".format(**statistics)
        )
        if options["apply"]:
            self.stdout.write(
                f"Created staging records: {result['records_created']}; batch #{result['batch_id']}; "
                f"conflict reviews: {result['existing_identifier_conflict_reviews_created']}."
            )
        else:
            self.stdout.write(
                "No records were written. Apply is available only when every sheet fingerprint is approved "
                "under the supplied approval reference."
            )
        if options["output"]:
            self.stdout.write(self.style.SUCCESS(f"Wrote HEO safe-import result: {options['output']}"))
