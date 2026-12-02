from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse

from apps.workforce.models import Application, NursingProfessional, PracticingLicenseRecord, DataImportBatch


class ReviewCentreApplicationQueueTests(TestCase):
    def setUp(self):
        self.registrar = get_user_model().objects.create_user(
            username="queue.registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.nurse = NursingProfessional.objects.create(
            first_name="Queue",
            last_name="Applicant",
            registration_no="NC6-QUEUE-100",
        )
        self.nc6 = Application.objects.create(
            content_type=ContentType.objects.get_for_model(self.nurse),
            object_id=self.nurse.pk,
            form_code="NC6",
            form_title="NC 6 Statement of Competency for Full Licence - Nursing",
            pathway="local_nursing_graduate",
            status="pending",
            payload={"full_name": "Queue Applicant"},
        )
        Application.objects.create(
            form_code="MD1",
            form_title="Medical Registration",
            pathway="medical_board",
            status="pending",
            payload={"full_name": "Medical Applicant"},
        )
        self.nc3 = Application.objects.create(
            content_type=ContentType.objects.get_for_model(self.nurse),
            object_id=self.nurse.pk,
            form_code="NC3",
            form_title="Renewal of Licence / Authority to Practice",
            pathway="local_nursing_graduate",
            status="pending",
            payload={"full_name": "Queue ATP Applicant"},
        )

    def test_pending_application_card_opens_scoped_searchable_queue_with_nc6_submission(self):
        self.client.force_login(self.registrar)

        response = self.client.get(
            reverse("review_centre"),
            {"scope": "nursing", "queue": "applications", "application_q": "NC6-QUEUE-100"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pending Applications - Nursing Council")
        self.assertContains(response, "NC 6 Statement of Competency for Full Licence - Nursing")
        self.assertContains(response, "Queue Applicant")
        self.assertContains(response, reverse("application_detail", args=[self.nc6.pk]))
        self.assertNotContains(response, "Medical Applicant")
        card = next(card for card in response.context["review_cards"] if card["title"] == "Pending Applications")
        self.assertEqual(
            card["href"],
            reverse("review_centre") + "?scope=nursing&queue=applications",
        )

    def test_atp_card_opens_nc3_approval_list_for_registrar(self):
        self.client.force_login(self.registrar)

        response = self.client.get(
            reverse("review_centre"),
            {"scope": "nursing", "queue": "atp_applications"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ATP Renewal Applications - NC3 / Authority to Practice")
        self.assertContains(response, "Renewal of Licence / Authority to Practice")
        self.assertContains(response, "Queue Applicant")
        self.assertContains(response, reverse("application_detail", args=[self.nc3.pk]))
        self.assertNotContains(response, "Medical Applicant")
        card = next(card for card in response.context["review_cards"] if card["title"] == "ATP Renewal Applications")
        self.assertEqual(
            card["href"],
            reverse("review_centre") + "?scope=nursing&queue=atp_applications",
        )

    def test_registry_search_includes_edit_actions_for_scoped_registrar_records(self):
        batch = DataImportBatch.objects.create(
            source_file_name="queue-search.xlsx",
            source_kind="ndata_workbook",
            status="completed",
        )
        imported = PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="practicing_license",
            target_model="nursingprofessional",
            full_name="Queue Applicant",
            registration_no="NC6-QUEUE-100",
            record_year=2026,
        )
        self.client.force_login(self.registrar)

        response = self.client.get(reverse("dashboard_search"), {"q": "NC6-QUEUE-100"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_edit_records"])
        self.assertContains(response, reverse("record_update", args=["nursingprofessional", self.nurse.pk]))
        self.assertContains(response, reverse("record_update", args=["practicinglicenserecord", imported.pk]))
        self.assertContains(response, reverse("application_detail", args=[self.nc6.pk]))

    def test_nc6_review_page_uses_nc6_labels_instead_of_nc2_only_labels(self):
        self.client.force_login(self.registrar)

        response = self.client.get(reverse("application_detail", args=[self.nc6.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "NC6 Supporting Document")
        self.assertContains(response, "Electronic NC6 Entry")
        self.assertNotContains(response, "Signed Paper NC2")
