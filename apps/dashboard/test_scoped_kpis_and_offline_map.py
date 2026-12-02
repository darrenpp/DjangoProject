from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.dashboard.models import MappedEntity
from apps.dashboard.scoped_kpis import build_scoped_kpis
from apps.workforce.models import Application


class ScopedKpiTests(TestCase):
    def setUp(self):
        self.registrar = get_user_model().objects.create_user(
            username="kpi.registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        Application.objects.create(form_code="NC3", status="pending", identity_verification_status="manual_review")
        Application.objects.create(form_code="MD1", status="pending", identity_verification_status="pending")

    def _value_for(self, payload, label):
        for group in payload["groups"]:
            for item in group["items"]:
                if item["label"] == label:
                    return item["value"]
        self.fail(f"KPI label not found: {label}")

    def test_nursing_kpis_exclude_medical_applications(self):
        payload = build_scoped_kpis(self.registrar, "nursing")

        self.assertEqual(self._value_for(payload, "Pending applications"), 1)
        self.assertEqual(self._value_for(payload, "ATP renewals pending"), 1)
        self.assertEqual(self._value_for(payload, "Identity manual reviews"), 1)

    def test_medical_kpis_exclude_nursing_applications(self):
        payload = build_scoped_kpis(self.registrar, "medical")

        self.assertEqual(self._value_for(payload, "Pending applications"), 1)
        self.assertEqual(self._value_for(payload, "Specialist apps pending"), 0)
        self.assertEqual(self._value_for(payload, "Identity manual reviews"), 0)


class OfflineMapTests(TestCase):
    def test_workforce_map_renders_offline_layer_without_google_key(self):
        MappedEntity.objects.create(
            name="Offline Nursing School",
            normalized_name="offline nursing school",
            entity_type="school",
            office_scope="nursing",
            province="National Capital District",
            latitude="-9.4438",
            longitude="147.1803",
            verification_status="verified",
        )

        response = self.client.get(reverse("workforce_map"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Live Facility Map")
        self.assertIsNotNone(response.context["map_data"]["tiles"])
        self.assertContains(response, "offlineWorkforceMap")
        self.assertContains(response, "Offline Nursing School")
