from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.workforce.models import (
    Application,
    ApplicationFormResponse,
    AuditLog,
    NursingProfessional,
)


class ApplicationSubmissionEditTests(TestCase):
    def setUp(self):
        self.registrar = get_user_model().objects.create_user(
            username="nc2.editor",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.professional = NursingProfessional.objects.create(
            first_name="Initial",
            last_name="Applicant",
            registration_no="PRO-NC2-EDIT-100",
        )
        self.application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(self.professional),
            object_id=self.professional.pk,
            form_code="NC2",
            form_title="Application for Full Registration and Licence to Practise - PNG",
            pathway="local_nursing_graduate",
            status="pending",
            payload={
                "provisional_licence_number": "PRO-NC2-EDIT-100",
                "first_name": "Initial",
                "last_name": "Applicant",
            },
        )

    def test_registrar_can_open_and_correct_incomplete_nc2_submission(self):
        self.client.force_login(self.registrar)

        workflow_response = self.client.get(
            reverse("application_update", args=[self.application.pk]),
        )
        self.assertEqual(workflow_response.status_code, 200)
        self.assertContains(workflow_response, "Edit submitted NC2 form")
        self.assertContains(
            workflow_response,
            reverse("application_submission_update", args=[self.application.pk]),
        )

        edit_url = reverse("application_submission_update", args=[self.application.pk])
        response = self.client.get(edit_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Edit submitted NC2 form")
        self.assertContains(response, "Part A: Personal Details")
        self.assertContains(response, "Part F: Payment Details")

        response = self.client.post(
            edit_url,
            {
                "provisional_licence_number": "PRO-NC2-EDIT-100",
                "first_name": "Corrected",
                "last_name": "Applicant",
                "nursing_categories": ["general_nurse"],
                "applicant_e_signature": "Corrected Applicant",
                "paper_application": SimpleUploadedFile(
                    "corrected-nc2.pdf",
                    b"%PDF-1.4 corrected NC2",
                    content_type="application/pdf",
                ),
            },
        )

        self.assertRedirects(response, reverse("application_detail", args=[self.application.pk]))
        self.application.refresh_from_db()
        self.assertEqual(self.application.status, "pending")
        self.assertEqual(self.application.payload["first_name"], "Corrected")
        self.assertEqual(self.application.applicant_e_signature, "Corrected Applicant")
        self.assertIn("corrected-nc2", self.application.paper_application.name)
        self.assertTrue(self.application.paper_application.name.endswith(".pdf"))
        self.assertTrue(
            ApplicationFormResponse.objects.filter(
                application=self.application,
                form_code="NC2",
                response_json__first_name="Corrected",
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action="APPLICATION_SUBMISSION_UPDATED",
                entity_id=str(self.application.pk),
            ).exists()
        )

    def test_submitted_form_editor_is_not_available_after_approval(self):
        self.application.status = "approved"
        self.application.save(update_fields=["status"])
        self.client.force_login(self.registrar)

        response = self.client.get(
            reverse("application_submission_update", args=[self.application.pk]),
        )

        self.assertEqual(response.status_code, 404)
