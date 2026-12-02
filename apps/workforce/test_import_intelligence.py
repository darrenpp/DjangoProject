import json

from django.test import SimpleTestCase

from apps.workforce.services.import_intelligence import (
    analyse_import_schema,
    build_preview_report,
    approved_profile_from_review,
    proposed_mapping_profile,
)


class ImportIntelligenceTests(SimpleTestCase):
    def test_preview_is_structural_and_excludes_row_values(self):
        report = build_preview_report(
            ["First Name", "Last Name", "Registration No", "Province", "Cadre"],
            [{"First Name": "Private Name", "Last Name": "Private Family", "Registration No": "NC-1", "Province": "NCD", "Cadre": "Registered Nurse"}],
            sheet_name="Nursing Council Registered Nurses",
            source_name="nursing_register.xlsx",
        )

        self.assertEqual(report["scope"]["scope"], "nursing")
        self.assertEqual(report["target"]["target_model"], "nursingprofessional")
        self.assertNotIn("Private Name", json.dumps(report))
        self.assertNotIn("NC-1", json.dumps(report))

    def test_profile_reuse_requires_the_exact_schema(self):
        headers = ["First Name", "Last Name", "Registration No", "Province", "Cadre"]
        proposed = proposed_mapping_profile(analyse_import_schema(headers, sheet_name="Nursing Council Registered Nurses"))
        approved = approved_profile_from_review(proposed, approval_reference="IMPORT-MAP-001")

        reused = analyse_import_schema(headers, sheet_name="Nursing Council Registered Nurses", approved_profile=approved)
        changed = analyse_import_schema(headers + ["Unknown Column"], sheet_name="Nursing Council Registered Nurses", approved_profile=approved)

        self.assertTrue(reused["approved_profile_used"])
        self.assertFalse(changed["approved_profile_used"])
