from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.workforce.models import PractitionerNumberAssignmentBatch


class PractitionerNumberBatchDisplayTests(TestCase):
    def test_nursing_portal_displays_practitioner_number_batches(self):
        PractitionerNumberAssignmentBatch.objects.create(
            regulatory_scope="nursing",
            batch_year=2026,
            assigned_count=3,
            generated_count=2,
            matched_existing_count=1,
            completed_at=timezone.now(),
        )
        user = get_user_model().objects.create_user(
            username="nursing.batch.registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("nursing_council_portal"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Practitioner Number Batches")
        self.assertContains(response, "NC-PN-2026")
        self.assertContains(response, "Latest Assignment Batches")

    def test_medical_portal_displays_practitioner_number_batches(self):
        PractitionerNumberAssignmentBatch.objects.create(
            regulatory_scope="medical",
            batch_year=2026,
            assigned_count=5,
            generated_count=4,
            matched_existing_count=1,
            completed_at=timezone.now(),
        )
        user = get_user_model().objects.create_user(
            username="medical.batch.registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("medical_board_portal"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Practitioner Number Batches")
        self.assertContains(response, "MB-PN-2026")
        self.assertContains(response, "Latest Assignment Batches")
