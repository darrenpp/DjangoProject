from django.test import TestCase
from django.utils import timezone

from apps.workforce.models import (
    CommunityHealthWorker,
    DataImportBatch,
    MedicalDoctor,
    NursingProfessional,
    PracticingLicenseRecord,
    PractitionerNumberAssignmentBatch,
    PractitionerNumberSequence,
)
from apps.workforce.services.practitioner_numbers import assign_missing_practitioner_numbers


class PlatformRecordIDTests(TestCase):
    def test_professional_records_receive_platform_ids(self):
        nurse = NursingProfessional.objects.create(
            first_name="Meri",
            last_name="Nurse",
            registration_no="NC-LEGACY-1",
        )
        doctor = MedicalDoctor.objects.create(
            first_name="Dokta",
            last_name="Board",
            registration_no="MB-LEGACY-1",
        )

        self.assertEqual(nurse.platform_id, f"NC-NUR-{nurse.pk:06d}")
        self.assertEqual(doctor.platform_id, f"MB-MD-{doctor.pk:06d}")
        self.assertNotEqual(nurse.platform_id, nurse.registration_no)
        self.assertNotEqual(doctor.platform_id, doctor.registration_no)

    def test_imported_activity_rows_receive_scope_platform_ids(self):
        batch = DataImportBatch.objects.create(
            source_file_name="scope-test.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
            completed_at=timezone.now(),
        )
        medical_row = PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="full",
            target_model="medicaldoctor",
            source_sheet_name="Doctors",
            source_row=1,
            record_year=2026,
            full_name="Medical Row",
            registration_no="MB-ROW-1",
        )
        nursing_row = PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="practicing_license",
            target_model="nursingprofessional",
            source_sheet_name="Nurses",
            source_row=2,
            record_year=2026,
            full_name="Nursing Row",
            practitioner_number="NC-ROW-1",
        )

        self.assertEqual(medical_row.platform_id, f"MB-IMP-{medical_row.pk:09d}")
        self.assertEqual(nursing_row.platform_id, f"NC-IMP-{nursing_row.pk:09d}")


class PractitionerNumberAssignmentTests(TestCase):
    def test_missing_practitioner_numbers_are_matched_or_generated_by_year(self):
        current_year = timezone.localdate().year
        doctor = MedicalDoctor.objects.create(
            first_name="Existing",
            last_name="Doctor",
            registration_no="MB-REG-1",
            registration_number="MP-EXISTING-7",
        )
        nurse = NursingProfessional.objects.create(
            first_name="New",
            last_name="Nurse",
            registration_no="NC-REG-1",
        )
        batch = DataImportBatch.objects.create(
            source_file_name="missing-practitioner.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
            completed_at=timezone.now(),
        )
        matched_medical_row = PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="full",
            target_model="medicaldoctor",
            source_sheet_name="Doctors",
            source_row=1,
            record_year=2024,
            full_name="Existing Doctor",
            registration_no="MB-REG-1",
        )
        generated_medical_row = PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="full",
            target_model="medicaldoctor",
            source_sheet_name="Doctors",
            source_row=2,
            record_year=2024,
            full_name="Generated Doctor",
            registration_no="MB-REG-2",
        )

        result = assign_missing_practitioner_numbers(regulatory_scope="all")

        self.assertEqual(result["matched_existing_count"], 1)
        self.assertGreaterEqual(result["generated_count"], 2)
        doctor.refresh_from_db()
        nurse.refresh_from_db()
        matched_medical_row.refresh_from_db()
        generated_medical_row.refresh_from_db()

        self.assertEqual(doctor.registration_number, "MP-EXISTING-7")
        self.assertEqual(matched_medical_row.practitioner_number, "MP-EXISTING-7")
        self.assertEqual(nurse.registration_number, f"NC-PN-{current_year}-000001")
        self.assertEqual(generated_medical_row.practitioner_number, "MB-PN-2024-000001")
        self.assertTrue(
            PractitionerNumberAssignmentBatch.objects.filter(
                regulatory_scope="medical",
                batch_year=2024,
                generated_count=1,
                matched_existing_count=1,
            ).exists()
        )
        self.assertTrue(
            PractitionerNumberSequence.objects.filter(
                regulatory_scope="medical",
                year=2024,
                prefix="MB-PN",
                next_number=2,
            ).exists()
        )

    def test_chw_placeholder_community_ids_are_not_copied_as_practitioner_numbers(self):
        current_year = timezone.localdate().year
        first_chw = CommunityHealthWorker.objects.create(
            first_name="Placeholder",
            last_name="One",
            registration_no="CHW-PLACE-1",
            community_id="000000",
        )
        second_chw = CommunityHealthWorker.objects.create(
            first_name="Placeholder",
            last_name="Two",
            registration_no="CHW-PLACE-2",
            community_id="000000",
        )

        result = assign_missing_practitioner_numbers(regulatory_scope="medical")

        first_chw.refresh_from_db()
        second_chw.refresh_from_db()
        self.assertEqual(result["matched_existing_count"], 0)
        self.assertEqual(result["generated_count"], 2)
        self.assertEqual(first_chw.registration_number, f"MB-PN-{current_year}-000001")
        self.assertEqual(second_chw.registration_number, f"MB-PN-{current_year}-000002")
