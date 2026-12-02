from io import BytesIO
import json
import os
from tempfile import NamedTemporaryFile

from django.test import SimpleTestCase
from openpyxl import Workbook

from apps.workforce.services.heo_import_cleansing import analyse_heo_workbook


class HEOImportCleansingTests(SimpleTestCase):
    def test_preview_classifies_and_aligns_heo_without_returning_row_values(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "HEO listing"
        sheet.append(["Department of Health Medical Board Health Extension Officers"])
        sheet.append(["NO.", "NAMES", "NEXT DUE DATE", "QUALIFICATION", "PROVISIONAL", "FULL REGISTRATION", "PRACTITIONER NO."])
        sheet.append(["1", "Private Example", "2026", "Diploma", "", "FULL-1", "PN-1"])
        sheet.append(["2", "Private Example", "2026", "Diploma", "", "FULL-1", "PN-1"])
        sheet.append(["", "Grand Total", "", "", "", "", ""])
        content = BytesIO(); workbook.save(content)
        with NamedTemporaryFile(delete=False, suffix=".xlsx") as handle:
            handle.write(content.getvalue())
            workbook_path = handle.name
        try:
            report = analyse_heo_workbook(workbook_path)
            fingerprint = report["sheet_reports"][0]["source_schema"]["schema_fingerprint"]
            approved_report = analyse_heo_workbook(
                workbook_path,
                approved_schema_fingerprints=frozenset({fingerprint}),
            )
        finally:
            os.unlink(workbook_path)

        sheet_report = report["sheet_reports"][0]
        self.assertEqual(report["classification"]["scope_key"], "medical")
        self.assertEqual(report["destination"]["model"], "workforce.PracticingLicenseRecord")
        self.assertEqual(sheet_report["statistics"]["candidate_rows"], 2)
        self.assertEqual(sheet_report["statistics"]["record_type_candidates"], {"full": 2})
        self.assertEqual(sheet_report["statistics"]["duplicate_candidate_rows"], 1)
        self.assertEqual(sheet_report["statistics"]["quarantined_rows"], 1)
        self.assertEqual(report["workbook_statistics"]["unique_candidate_rows_after_deduplication"], 1)
        self.assertEqual(approved_report["learning"]["approved_profiles_used"], 1)
        rendered = json.dumps(report)
        self.assertNotIn("Private Example", rendered)
        self.assertNotIn("PN-1", rendered)
