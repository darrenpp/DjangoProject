from __future__ import annotations

import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from openpyxl import Workbook

from apps.common.models import DuplicateReviewQueue
from apps.workforce.models import DataImportBatch, ImportedWorkbookSheet, MedicalDoctor, PracticingLicenseRecord
from apps.workforce.services.heo_import_cleansing import HEO_CATEGORY, analyse_heo_workbook
from apps.workforce.services.heo_safe_import import HEOSafeImportError, HEOSafeWorkbookImporter


class HEOSafeImportTests(TestCase):
    approval_reference = "MB-HEO-TEST-001"

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)
        self.workbook_path = Path(self.temp_directory.name) / "reviewed-heo.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "HEO reviewed listing"
        sheet.append(["Medical Board Health Extension Officer listing"])
        sheet.append(["NO.", "NAMES", "NEXT DUE DATE", "QUALIFICATION", "PROVISIONAL", "FULL REGISTRATION", "PRACTITIONER NO."])
        sheet.append(["1", "Alice New", "2026", "Diploma", "", "FULL-1", "PN-1"])
        sheet.append(["2", "Alice New", "2026", "Diploma", "", "FULL-1", "PN-1"])
        sheet.append(["3", "No Identifier", "2026", "Diploma", "PROV-3", "", ""])
        sheet.append(["4", "Conflicting Candidate", "2026", "Diploma", "", "FULL-100", "PN-100"])
        sheet.append(["5", "Bob New", "2026", "Diploma", "", "", "PN-2"])
        workbook.save(self.workbook_path)

        existing_batch = DataImportBatch.objects.create(source_file_name="existing-heo.xlsx")
        existing_sheet = ImportedWorkbookSheet.objects.create(batch=existing_batch, sheet_name="Existing HEO")
        self.existing_record = PracticingLicenseRecord.objects.create(
            batch=existing_batch,
            sheet=existing_sheet,
            record_type="full",
            target_model="other",
            source_sheet_name="Existing HEO",
            source_row=2,
            record_year=2025,
            full_name="Existing HEO Officer",
            registration_no="FULL-100",
            practitioner_number="PN-100",
            category=HEO_CATEGORY,
        )
        self.profile_path = Path(self.temp_directory.name) / "approved-heo-profile.json"
        preview = analyse_heo_workbook(self.workbook_path)
        profiles = []
        for proposal in preview["learning"]["proposed_profiles"]:
            profiles.append({
                **proposal,
                "approval_status": "approved",
                "approval_reference": self.approval_reference,
            })
        self.profile_path.write_text(json.dumps({"profiles": profiles}), encoding="utf-8")

    def _importer(self, *, profile=True, reference=None):
        return HEOSafeWorkbookImporter.from_approved_profile(
            self.workbook_path,
            approval_profile=str(self.profile_path) if profile else "",
            approval_reference=reference if reference is not None else self.approval_reference,
        )

    def test_dry_run_is_read_only_and_quarantines_unsafe_rows(self):
        before_batches = DataImportBatch.objects.count()
        before_records = PracticingLicenseRecord.objects.count()

        plan = self._importer().build_plan()

        self.assertTrue(plan["approval"]["ready_to_apply"])
        self.assertEqual(plan["statistics"]["eligible_new_records"], 2)
        self.assertEqual(plan["statistics"]["duplicate_source_rows_skipped"], 1)
        self.assertEqual(plan["statistics"]["quarantined_conflicting_existing_identifier"], 1)
        self.assertGreaterEqual(plan["statistics"]["quarantined_rows"], 2)
        self.assertEqual(DataImportBatch.objects.count(), before_batches)
        self.assertEqual(PracticingLicenseRecord.objects.count(), before_records)
        self.assertNotIn("Alice New", json.dumps(plan))
        self.assertNotIn("PN-1", json.dumps(plan))

    def test_apply_creates_only_new_staging_rows_and_review_queue_conflict(self):
        result = self._importer().apply()

        self.assertFalse(result["preview_only"])
        self.assertEqual(result["records_created"], 2)
        batch = DataImportBatch.objects.get(pk=result["batch_id"])
        self.assertEqual(batch.source_kind, "medical_board_heo_safe")
        self.assertTrue(batch.source_sha256)
        self.assertEqual(batch.processed_rows, 2)
        imported = PracticingLicenseRecord.objects.filter(batch=batch)
        self.assertEqual(imported.count(), 2)
        self.assertEqual(imported.filter(category=HEO_CATEGORY, target_model="other").count(), 2)
        self.assertTrue(imported.exclude(import_identity_key__isnull=True).count(), 2)
        self.assertEqual(MedicalDoctor.objects.count(), 0)
        conflict = DuplicateReviewQueue.objects.get(content_type__model="practicinglicenserecord", object_id=self.existing_record.id)
        self.assertEqual(conflict.suspected_duplicate["audit_type"], "heo_existing_identifier_conflict")
        self.assertEqual(conflict.suspected_duplicate["resolution"], "authorised_reviewer_required_no_automatic_merge_or_overwrite")

    def test_apply_requires_exact_schema_approval_and_rejects_reimport(self):
        unapproved = self._importer(profile=False)
        with self.assertRaises(HEOSafeImportError):
            unapproved.apply()

        result = self._importer().apply()
        record_count = PracticingLicenseRecord.objects.count()
        with self.assertRaises(HEOSafeImportError):
            self._importer().apply()
        self.assertEqual(PracticingLicenseRecord.objects.count(), record_count)
        self.assertTrue(DataImportBatch.objects.filter(pk=result["batch_id"], source_sha256__isnull=False).exists())

    def test_command_defaults_to_dry_run_and_refuses_unapproved_apply(self):
        output = StringIO()
        call_command("import_heo_safely", "--file", str(self.workbook_path), stdout=output)
        self.assertIn("HEO safe import DRY RUN complete.", output.getvalue())
        self.assertEqual(PracticingLicenseRecord.objects.filter(category=HEO_CATEGORY).count(), 1)

        with self.assertRaises(CommandError):
            call_command(
                "import_heo_safely",
                "--file", str(self.workbook_path),
                "--approval-reference", self.approval_reference,
                "--apply",
            )
