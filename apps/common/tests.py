from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.workforce.models import DataImportBatch, PracticingLicenseRecord


class RecordScopeIsolationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.medical_registrar = user_model.objects.create_user(
            username="medical.records.registrar",
            password="testpass123",
            role="registrar",
            department="Medical Board",
        )
        self.nursing_registrar = user_model.objects.create_user(
            username="nursing.records.registrar",
            password="testpass123",
            role="registrar",
            department="Nursing Council",
        )
        self.nursing_batch = DataImportBatch.objects.create(
            source_file_name="nursing.xlsx",
            source_kind="nursing_license_workbook",
            status="completed",
        )
        self.medical_batch = DataImportBatch.objects.create(
            source_file_name="medical.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        self.nursing_record = PracticingLicenseRecord.objects.create(
            batch=self.nursing_batch,
            record_type="practicing_license",
            target_model="nursingprofessional",
            source_sheet_name="ATP",
            source_row=1,
            full_name="Nursing Council Person",
            registration_no="NC-001",
        )
        self.medical_record = PracticingLicenseRecord.objects.create(
            batch=self.medical_batch,
            record_type="practicing_license",
            target_model="medicaldoctor",
            source_sheet_name="Medical",
            source_row=1,
            full_name="Medical Board Person",
            registration_no="MB-001",
        )

    def test_medical_user_cannot_open_nursing_practicing_record_by_direct_url(self):
        self.client.force_login(self.medical_registrar)
        response = self.client.get(
            reverse("record_detail", args=["practicinglicenserecord", self.nursing_record.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_nursing_user_cannot_open_medical_practicing_record_by_direct_url(self):
        self.client.force_login(self.nursing_registrar)
        response = self.client.get(
            reverse("record_detail", args=["practicinglicenserecord", self.medical_record.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_medical_user_can_open_medical_practicing_record(self):
        self.client.force_login(self.medical_registrar)
        response = self.client.get(
            reverse("record_detail", args=["practicinglicenserecord", self.medical_record.pk])
        )

        self.assertEqual(response.status_code, 200)
