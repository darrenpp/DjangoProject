from base64 import b64decode
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.dashboard.forms import MedicalBoardATPReceiptForm
from apps.dashboard.models import Receipt
from apps.workforce.forms import MedicalDoctorPublicRegistrationForm
from apps.workforce.models import (
    AuditLog,
    DataImportBatch,
    MedicalDoctor,
    PracticingLicenseRecord,
    ProfessionalDocument,
)


ONE_PIXEL_GIF = b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")


class MedicalBoardUploadAndReceiptTests(TestCase):
    def setUp(self):
        self.registrar = get_user_model().objects.create_user(
            username="medical_upload_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        self.doctor = MedicalDoctor.objects.create(
            first_name="Ovia",
            last_name="Medical",
            applicant_type="national",
            registration_no="MB-UPLOAD-100",
            gender="Female",
            primary_phone="70000001",
            email="ovia@example.test",
        )

    def test_medical_doctor_form_accepts_pdf_id_and_multiple_supporting_scans(self):
        form = MedicalDoctorPublicRegistrationForm(
            data={
                "first_name": "Ana",
                "last_name": "Doctor",
                "applicant_type": "national",
                "registration_no": "MB-PDF-100",
                "gender": "Female",
                "primary_phone": "70000002",
                "email": "ana@example.test",
            },
            files={
                "passport_photo": SimpleUploadedFile("passport.gif", ONE_PIXEL_GIF, content_type="image/gif"),
                "id_document_image": SimpleUploadedFile("identity.pdf", b"%PDF-1.4 medical id", content_type="application/pdf"),
                "supporting_documents": [
                    SimpleUploadedFile("scan-page-1.pdf", b"%PDF-1.4 page one", content_type="application/pdf"),
                    SimpleUploadedFile("scan-page-2.pdf", b"%PDF-1.4 page two", content_type="application/pdf"),
                ],
            },
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())
        doctor = form.save()
        documents = ProfessionalDocument.objects.filter(
            content_type=ContentType.objects.get_for_model(MedicalDoctor),
            object_id=doctor.pk,
        )
        self.assertEqual(documents.count(), 2)
        self.assertIn("identity", doctor.id_document_image.name)
        self.assertTrue(doctor.id_document_image.name.endswith(".pdf"))

    def test_existing_medical_attachments_are_not_required_when_editing(self):
        self.doctor.passport_photo = "profiles/passports/existing.png"
        self.doctor.id_document_image = "profiles/ids/existing.pdf"
        self.doctor.save(update_fields=["passport_photo", "id_document_image"])

        form = MedicalDoctorPublicRegistrationForm(
            data={
                "first_name": self.doctor.first_name,
                "last_name": self.doctor.last_name,
                "applicant_type": self.doctor.applicant_type,
                "registration_no": self.doctor.registration_no,
                "gender": self.doctor.gender,
                "primary_phone": self.doctor.primary_phone,
                "email": self.doctor.email,
            },
            instance=self.doctor,
        )

        self.assertFalse(form.fields["id_document_image"].required)
        self.assertNotIn("required", form.fields["id_document_image"].widget.attrs)
        self.assertTrue(form.is_valid(), form.errors.as_json())

    def test_staff_can_capture_audited_medical_atp_receipt_with_pdf_evidence(self):
        batch = DataImportBatch.objects.create(
            source_file_name="medical-atp-live.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        record = PracticingLicenseRecord.objects.create(
            batch=batch,
            source_sheet_name="ATP RECORD 2026",
            source_row=100,
            record_type="full_approved",
            target_model="medicaldoctor",
            full_name="Ovia Medical",
            registration_no=self.doctor.registration_no,
            record_year=2026,
        )
        self.client.force_login(self.registrar)
        response = self.client.post(
            reverse("medical_atp_receipt_create", args=["medicaldoctor", self.doctor.pk]),
            {
                "official_receipt_no": "MB-OR-2026-100",
                "amount": "150.00",
                "receipt_date": "2026-08-05",
                "payment_method": "Treasury cash",
                "atp_number": "ATP-MB-2026-100",
                "practitioner_number": "MB-UPLOAD-100",
                "description": "Annual authority to practise payment.",
                "receipt_image": SimpleUploadedFile("atp-receipt.pdf", b"%PDF-1.4 receipt", content_type="application/pdf"),
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        receipt = Receipt.objects.get(official_receipt_no="MB-OR-2026-100")
        self.assertEqual(receipt.atp_number, "ATP-MB-2026-100")
        self.assertEqual(receipt.amount, 150)
        self.assertEqual(receipt.receipt_date.date(), date(2026, 8, 5))
        self.assertEqual(receipt.payer_content_type, ContentType.objects.get_for_model(MedicalDoctor))
        self.assertEqual(receipt.payer_object_id, self.doctor.pk)
        self.assertIn("atp-receipt", receipt.receipt_image.name)
        self.assertTrue(receipt.receipt_image.name.endswith(".pdf"))
        self.assertTrue(AuditLog.objects.filter(
            action="MEDICAL_ATP_RECEIPT_CAPTURED",
            entity_type="MedicalDoctor",
            entity_id=str(self.doctor.pk),
        ).exists())
        record.refresh_from_db()
        self.assertEqual(record.reference_number, "MB-OR-2026-100")
        self.assertEqual(record.amount, 150)
        self.assertEqual(record.payment_date, date(2026, 8, 5))
        self.assertEqual(record.payment_method, "Treasury cash")
        self.assertEqual(record.raw_payload["_captured_atp_receipt"]["atp_number"], "ATP-MB-2026-100")
        self.assertTrue(AuditLog.objects.filter(
            action="PRACTICING_LICENCE_RECEIPT_SYNCED",
            entity_type="PracticingLicenseRecord",
            entity_id=str(record.pk),
        ).exists())

        edit_response = self.client.get(
            reverse("record_update", args=["practicinglicenserecord", record.pk]),
        )
        self.assertEqual(edit_response.status_code, 200)
        self.assertContains(edit_response, "Captured ATP payment details")
        self.assertContains(edit_response, "MB-OR-2026-100")
        self.assertContains(edit_response, "ATP-MB-2026-100")

    def test_registry_edit_retains_files_and_adds_multiple_scanned_documents(self):
        self.doctor.id_document_image = "profiles/ids/original-id.pdf"
        self.doctor.save(update_fields=["id_document_image"])
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("record_update", args=["medicaldoctor", self.doctor.pk]),
            {
                "first_name": self.doctor.first_name,
                "middle_name": "",
                "last_name": self.doctor.last_name,
                "applicant_type": self.doctor.applicant_type,
                "registration_no": self.doctor.registration_no,
                "registration_number": "",
                "gender": self.doctor.gender,
                "date_of_birth": "",
                "marital_status": "",
                "nationality": "",
                "primary_phone": self.doctor.primary_phone,
                "email": self.doctor.email,
                "full_address": "",
                "province": "",
                "cadre": "",
                "is_active": "on",
                "specialty": "",
                "license_expiry_date": "",
                "date_issued": "",
                "supporting_documents": [
                    SimpleUploadedFile("registry-scan-1.pdf", b"%PDF-1.4 scan one", content_type="application/pdf"),
                    SimpleUploadedFile("registry-scan-2.pdf", b"%PDF-1.4 scan two", content_type="application/pdf"),
                ],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.id_document_image.name, "profiles/ids/original-id.pdf")
        self.assertEqual(ProfessionalDocument.objects.filter(
            content_type=ContentType.objects.get_for_model(MedicalDoctor),
            object_id=self.doctor.pk,
        ).count(), 2)
        self.assertTrue(AuditLog.objects.filter(
            action="PROFESSIONAL_DOCUMENTS_ATTACHED",
            entity_type="MedicalDoctor",
            entity_id=str(self.doctor.pk),
        ).exists())

    def test_medical_licence_record_edit_accepts_multiple_id_and_supporting_documents(self):
        batch = DataImportBatch.objects.create(
            source_file_name="medical-atp-documents.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        record = PracticingLicenseRecord.objects.create(
            batch=batch,
            source_sheet_name="ATP RECORD 2026",
            source_row=101,
            record_type="practicing_license",
            target_model="medicaldoctor",
            full_name="Ovia Medical",
            registration_no=self.doctor.registration_no,
            record_year=2026,
        )
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("record_update", args=["practicinglicenserecord", record.pk]),
            {
                "batch": str(batch.pk),
                "sheet": "",
                "record_type": "practicing_license",
                "target_model": "medicaldoctor",
                "source_sheet_name": "ATP RECORD 2026",
                "source_row": "101",
                "record_year": "2026",
                "full_name": "Ovia Medical",
                "first_name": "Ovia",
                "last_name": "Medical",
                "gender": "",
                "date_of_birth": "",
                "registration_no": self.doctor.registration_no,
                "practitioner_number": "",
                "applicant_type": "",
                "nationality": "",
                "qualification_name": "",
                "category": "",
                "institution_name": "",
                "workplace_address": "",
                "province": "",
                "issued_date": "",
                "payment_date": "",
                "amount": "",
                "renewal_fee": "",
                "overseas_fee": "",
                "penalty_fee": "",
                "late_fee": "",
                "reference_number": "",
                "payment_method": "",
                "raw_payload": "{}",
                "supporting_documents": [
                    SimpleUploadedFile("national-id.pdf", b"%PDF-1.4 identity", content_type="application/pdf"),
                    SimpleUploadedFile("licence-evidence.pdf", b"%PDF-1.4 evidence", content_type="application/pdf"),
                ],
            },
        )

        self.assertEqual(response.status_code, 302)
        documents = ProfessionalDocument.objects.filter(
            content_type=ContentType.objects.get_for_model(PracticingLicenseRecord),
            object_id=record.pk,
        )
        self.assertEqual(documents.count(), 2)
        self.assertEqual(
            set(documents.values_list("document_label", flat=True)),
            {"Licence record ID / supporting document"},
        )
        detail_response = self.client.get(
            reverse("record_detail", args=["practicinglicenserecord", record.pk]),
        )
        self.assertContains(detail_response, "national-id")
        self.assertContains(detail_response, "licence-evidence")

    def test_atp_receipt_form_requires_payment_figures_but_not_evidence_file(self):
        form = MedicalBoardATPReceiptForm(
            data={
                "official_receipt_no": "MB-OR-2026-101",
                "amount": "75.00",
                "receipt_date": "2026-08-05",
                "payment_method": "Bank deposit",
            },
            practitioner=self.doctor,
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertFalse(form.fields["receipt_image"].required)
