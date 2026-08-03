from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from PIL import Image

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
