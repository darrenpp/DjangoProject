from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image

from apps.documents.models import Document, DocumentFolder, DocumentVersion

from .ai_pipeline import evaluate_import_readiness, preprocess_form_image
from .extraction import analyse_ocr_text
from .forms import OCRStructuredReviewForm
from .models import OCRCorrection, OCRDocument


class StructuredOCRExtractionTests(SimpleTestCase):
    def test_image_preparation_records_local_cleanup_steps(self):
        image = Image.new("RGB", (800, 1100), "white")
        prepared, metadata = preprocess_form_image(image)

        self.assertEqual(prepared.mode, "RGB")
        self.assertTrue(metadata["contrast_enhancement"])
        self.assertTrue(metadata["shadow_reduction"])
        self.assertIn("deskew_degrees", metadata)

    def test_classifies_nc2_and_extracts_applicant_registration_fields(self):
        result = analyse_ocr_text(
            """
            FORM NC 2 APPLICATION FOR FULL REGISTRATION AND LICENCE TO PRACTISE - PNG
            Family Name/Surname Kalo First Name Maria
            Date of Birth 23/05/1997 Nationality Papua New Guinea
            Gender Female Contact No 71234567 Email Address maria.kalo@example.com
            Provisional Registration No RN-12343 Practitioner No P-7788
            Name of Employer Port Moresby General Hospital
            Place of Work Nursing Office
            """
        )

        self.assertEqual(result["form_type"], "NC2")
        self.assertEqual(result["regulatory_body"], "nursing")
        self.assertEqual(result["fields"]["applicant_name"], "Maria Kalo")
        self.assertEqual(result["fields"]["date_of_birth"], "1997-05-23")
        self.assertEqual(result["fields"]["registration_number"], "RN-12343")
        self.assertEqual(result["fields"]["practitioner_number"], "P-7788")

    def test_classifies_nc6_competency_form(self):
        result = analyse_ocr_text(
            "NC 6 Statement of Competency for Full Licence - Nursing (PNG and Overseas) "
            "Name of Applicant Anna Wari Name of Employment Agency Provincial Health Authority"
        )

        self.assertEqual(result["form_type"], "NC6")
        self.assertEqual(result["regulatory_body"], "nursing")
        self.assertEqual(result["fields"]["applicant_name"], "Anna Wari")

    def test_classifies_noisy_scanned_nc2_and_rejects_non_numeric_identifier_noise(self):
        result = analyse_ocr_text(
            "PAPUA NEW GUINEA NURSING COUNCIL AFFLACATION FOR FULL REGISTRATION "
            "AND LICENCETO PRACTISE PNG Practitioner No pustn"
        )

        self.assertEqual(result["form_type"], "NC2")
        self.assertEqual(result["regulatory_body"], "nursing")
        self.assertNotIn("practitioner_number", result["fields"])

    def test_sideways_form_uses_classifiable_rotated_ocr_result(self):
        unreadable = [
            (None, "3 3 8 X 2 6 6 R 0", 0.38),
        ]
        upright = [
            (None, "PAPUA NEW GUINEA NURSING COUNCIL", 0.91),
            (None, "FORM NC 2", 0.95),
            (None, "APPLICATION FOR FULL REGISTRATION AND LICENCE TO PRACTISE", 0.89),
        ]
        document = OCRDocument()

        with TemporaryDirectory() as temp_dir:
            image_path = Path(temp_dir) / "sideways-form.png"
            Image.new("RGB", (1200, 800), "white").save(image_path)
            with mock.patch.object(
                document,
                "_readtext",
                side_effect=[unreadable, upright],
            ) as readtext:
                text, confidences, rotation = document._ocr_image_best_orientation(
                    object(),
                    image_path,
                )

        self.assertEqual(readtext.call_count, 2)
        self.assertEqual(rotation, 90)
        self.assertIn("FORM NC 2", text)
        self.assertGreater(sum(confidences) / len(confidences), 0.8)

    def test_unreviewed_output_is_never_ready_for_automatic_import(self):
        readiness = evaluate_import_readiness(
            "NC2",
            {"applicant_name": "Anna Wari", "date_of_birth": "1997-05-23"},
            {"applicant_name": 0.99, "date_of_birth": 0.99},
            "new",
        )

        self.assertFalse(readiness["ready"])


class ReviewedExampleLearningTests(TestCase):
    def setUp(self):
        self.reviewer = get_user_model().objects.create_superuser(
            username="ocr-registrar",
            email="registrar@example.test",
            password="Temporary-Test-Password-1!",
        )
        self.document = OCRDocument.objects.create(
            file="ocr_uploads/nc2-scan.pdf",
            form_type="NC2",
            regulatory_body="nursing",
            review_status="needs_review",
            extracted_fields={
                "applicant_name": "Ana Wari",
                "date_of_birth": "1997-05-23",
                "registration_number": "RN-123",
            },
            field_confidences={
                "applicant_name": 0.61,
                "date_of_birth": 0.88,
                "registration_number": 0.75,
            },
        )

    def test_only_corrected_registrar_approved_record_becomes_training_example(self):
        form = OCRStructuredReviewForm(
            data={
                "form_type": "NC2",
                "regulatory_body": "nursing",
                "review_status": "corrected",
                "applicant_name": "Anna Wari",
                "date_of_birth": "1997-05-23",
                "registration_number": "RN-123",
                "contact_number": "71234567",
                "approve_for_training": "on",
            },
            ocr_document=self.document,
            reviewer=self.reviewer,
            allow_training_approval=True,
        )

        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        correction = OCRCorrection.objects.get(ocr_document=saved)
        self.assertTrue(correction.approved_for_training)
        self.assertEqual(correction.corrected_by, self.reviewer)
        self.assertEqual(saved.field_confidences["applicant_name"], 1.0)
        self.assertTrue(saved.import_ready)

    def test_unverified_record_cannot_be_approved_for_training(self):
        form = OCRStructuredReviewForm(
            data={
                "form_type": "NC2",
                "regulatory_body": "nursing",
                "review_status": "reviewed",
                "applicant_name": "Anna Wari",
                "date_of_birth": "1997-05-23",
                "registration_number": "RN-123",
                "approve_for_training": "on",
            },
            ocr_document=self.document,
            reviewer=self.reviewer,
            allow_training_approval=True,
        )

        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        correction = OCRCorrection.objects.get(ocr_document=saved)
        self.assertFalse(correction.approved_for_training)
        self.assertFalse(saved.import_ready)


class OCRScopeIsolationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.medical_registrar = user_model.objects.create_user(
            username="medical.scope.registrar",
            password="testpass123",
            role="registrar",
            department="Medical Board",
        )
        self.nursing_registrar = user_model.objects.create_user(
            username="nursing.scope.registrar",
            password="testpass123",
            role="registrar",
            department="Nursing Council",
        )
        self.medical_folder = DocumentFolder.objects.create(
            office_scope="medical",
            name="Medical Board OCR",
        )
        self.medical_document = Document.objects.create(
            office_scope="medical",
            title="Medical OCR Document",
            folder=self.medical_folder,
            status="active",
        )
        self.medical_version = DocumentVersion.objects.create(
            document=self.medical_document,
            version_number=1,
            file=SimpleUploadedFile("medical-ocr.txt", b"medical", content_type="text/plain"),
        )

    def test_medical_review_form_excludes_nursing_form_and_body_choices(self):
        ocr_document = OCRDocument.objects.create(
            file="ocr_uploads/misclassified.pdf",
            document_version=self.medical_version,
            form_type="NC2",
            regulatory_body="nursing",
        )

        form = OCRStructuredReviewForm(
            ocr_document=ocr_document,
            reviewer=self.medical_registrar,
            office_scope="medical",
            visible_scopes=["general", "medical"],
        )

        form_type_values = {value for value, _label in form.fields["form_type"].choices}
        regulatory_values = {value for value, _label in form.fields["regulatory_body"].choices}
        self.assertNotIn("NC2", form_type_values)
        self.assertNotIn("nursing", regulatory_values)
        self.assertIn("MD1", form_type_values)
        self.assertIn("medical", regulatory_values)
        self.assertEqual(form.initial["form_type"], "UNKNOWN")
        self.assertEqual(form.initial["regulatory_body"], "medical")

    def test_medical_user_cannot_open_standalone_nursing_ocr_record(self):
        ocr_document = OCRDocument.objects.create(
            file="ocr_uploads/nursing.pdf",
            form_type="NC2",
            regulatory_body="nursing",
        )

        self.client.force_login(self.medical_registrar)
        response = self.client.get(reverse("ocr_detail", args=[ocr_document.pk]))

        self.assertEqual(response.status_code, 403)

    def test_medical_user_cannot_see_general_document_with_nursing_ocr_record(self):
        general_folder = DocumentFolder.objects.create(
            office_scope="general",
            name="Shared OCR",
        )
        general_document = Document.objects.create(
            office_scope="general",
            title="Shared OCR Document",
            folder=general_folder,
            status="active",
        )
        general_version = DocumentVersion.objects.create(
            document=general_document,
            version_number=1,
            file=SimpleUploadedFile("shared-ocr.txt", b"shared", content_type="text/plain"),
        )
        ocr_document = OCRDocument.objects.create(
            file="ocr_uploads/general-nursing.pdf",
            document_version=general_version,
            form_type="NC2",
            regulatory_body="nursing",
        )

        self.client.force_login(self.medical_registrar)
        response = self.client.get(reverse("ocr_import"))

        visible_ocr_ids = {item.pk for item in response.context["ocr_documents"].object_list}
        self.assertNotIn(ocr_document.pk, visible_ocr_ids)

        detail_response = self.client.get(reverse("ocr_detail", args=[ocr_document.pk]))
        self.assertEqual(detail_response.status_code, 403)

    def test_medical_ocr_queue_filters_choices_and_records_to_medical_scope(self):
        medical_ocr = OCRDocument.objects.create(
            file="ocr_uploads/medical.pdf",
            form_type="MD1",
            regulatory_body="medical",
        )
        OCRDocument.objects.create(
            file="ocr_uploads/nursing.pdf",
            form_type="NC2",
            regulatory_body="nursing",
        )

        self.client.force_login(self.medical_registrar)
        response = self.client.get(reverse("ocr_import"))

        self.assertEqual(response.status_code, 200)
        form_type_values = {value for value, _label in response.context["form_type_choices"]}
        regulatory_values = {value for value, _label in response.context["regulatory_body_choices"]}
        visible_ocr_ids = {item.pk for item in response.context["ocr_documents"].object_list}
        self.assertNotIn("NC2", form_type_values)
        self.assertNotIn("nursing", regulatory_values)
        self.assertIn("MD1", form_type_values)
        self.assertEqual(visible_ocr_ids, {medical_ocr.pk})

    def test_medical_user_cannot_save_nursing_classification_by_tampering(self):
        ocr_document = OCRDocument.objects.create(
            file="ocr_uploads/medical.pdf",
            document_version=self.medical_version,
            form_type="MD1",
            regulatory_body="medical",
        )

        self.client.force_login(self.medical_registrar)
        response = self.client.post(
            reverse("ocr_detail", args=[ocr_document.pk]),
            {
                "form_type": "NC2",
                "regulatory_body": "nursing",
                "review_status": "corrected",
                "applicant_name": "Tampered Classification",
            },
        )

        self.assertEqual(response.status_code, 400)
        ocr_document.refresh_from_db()
        self.assertEqual(ocr_document.form_type, "MD1")
        self.assertEqual(ocr_document.regulatory_body, "medical")
