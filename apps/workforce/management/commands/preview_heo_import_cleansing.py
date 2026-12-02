"""Produce a read-only Medical Board HEO cleansing and alignment preview."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.workforce.services.heo_import_cleansing import HEOPreviewError, analyse_heo_workbook


class Command(BaseCommand):
    help = "Preview HEO cleansing, field alignment and aggregate data quality without importing or modifying records."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="HEO workbook to inspect.")
        parser.add_argument("--compare-existing", action="store_true", help="Read existing HEO staging identifiers for aggregate exact-match counts; never writes data.")
        parser.add_argument("--output", default="", help="Optional new JSON output path. Existing files are never overwritten.")
        parser.add_argument("--approved-profile", default="", help="Optional authorised structural-profile JSON. It is used only for exact-schema recognition.")

    @staticmethod
    def _approved_fingerprints(path_value):
        if not path_value:
            return frozenset()
        path = Path(path_value)
        if not path.is_file():
            raise CommandError(f"Approved structural profile not found: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CommandError(f"Approved structural profile is not valid JSON: {exc}") from exc
        profiles = payload.get("profiles", [payload]) if isinstance(payload, dict) else []
        if not isinstance(profiles, list):
            raise CommandError("Approved structural profile must be a JSON object or a profiles bundle.")
        return frozenset(
            str(profile.get("schema_fingerprint"))
            for profile in profiles
            if isinstance(profile, dict)
            and profile.get("approval_status") == "approved"
            and profile.get("learning_scope") == "structural_schema_only"
            and profile.get("office_scope") == "medical"
            and profile.get("record_classification") == "alliedhealth"
            and profile.get("schema_fingerprint")
        )

    def handle(self, *args, **options):
        try:
            report = analyse_heo_workbook(
                options["file"],
                compare_existing=options["compare_existing"],
                approved_schema_fingerprints=self._approved_fingerprints(options["approved_profile"]),
            )
        except HEOPreviewError as exc:
            raise CommandError(str(exc)) from exc
        if options["output"]:
            output = Path(options["output"])
            if output.exists():
                raise CommandError(f"Refusing to overwrite existing preview report: {output}")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"Wrote read-only HEO cleansing preview: {output}"))
        self.stdout.write(self.style.SUCCESS("HEO cleansing preview complete (no database writes)."))
        self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
