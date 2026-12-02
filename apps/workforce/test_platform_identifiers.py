from django.test import TestCase

from apps.workforce.models import DataImportBatch, NursingProfessional, PracticingLicenseRecord


class PlatformIdentifierTests(TestCase):
    def test_bulk_created_rows_receive_scope_specific_platform_ids(self):
        batch = DataImportBatch.objects.create(
            source_file_name="platform-identifier-test.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        nurses = NursingProfessional.objects.bulk_create([
            NursingProfessional(
                first_name="Bulk",
                last_name="Nurse",
                registration_no="NC-PLATFORM-BULK-1",
            ),
        ])
        imports = PracticingLicenseRecord.objects.bulk_create([
            PracticingLicenseRecord(
                batch=batch,
                record_type="payment",
                target_model="nursingprofessional",
                source_sheet_name="Bulk Payments",
                source_row=1,
                full_name="Bulk Imported Record",
            ),
        ])

        self.assertEqual(nurses[0].platform_id, f"NC-NUR-{nurses[0].pk:06d}")
        self.assertEqual(imports[0].platform_id, f"NC-IMP-{imports[0].pk:09d}")
