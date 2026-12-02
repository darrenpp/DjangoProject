from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import OperationalAccessRequest
from apps.accounts.operational_access import DATA_ENTRY_ACCESS_REASON
from apps.dashboard.access import can_manage_regulatory_operations
from apps.notifications.models import Notification


@override_settings(REGULATORY_ML_ENABLED=False)
class DataEntryAccessButtonTests(TestCase):
    def setUp(self):
        self.reviewer = get_user_model().objects.create_user(
            username="data-entry-reviewer", role="reviewer", department="Nursing Council",
            role_approved=True, system_admin_approved=True,
        )
        self.registrar = get_user_model().objects.create_user(
            username="data-entry-registrar", role="registrar", department="Nursing Council",
            role_approved=True, system_admin_approved=True,
        )
        self.client.force_login(self.reviewer)

    def test_clear_button_is_on_profile_and_both_office_dashboards(self):
        for department, dashboard in [("Nursing Council", "nursing_council_portal"), ("Medical Board", "medical_board_portal")]:
            self.reviewer.department = department
            self.reviewer.save(update_fields=["department"])
            for page in ("user_profile", dashboard):
                response = self.client.get(reverse(page))
                self.assertContains(response, "Request Data Entry Access")
                self.assertContains(response, reverse("request_full_access"))
                self.assertContains(response, DATA_ENTRY_ACCESS_REASON)

    def test_request_shows_pending_status_without_granting_access_or_creating_duplicates(self):
        initial_staff_flag = self.reviewer.is_staff
        response = self.client.post(reverse("request_full_access"), {"reason": DATA_ENTRY_ACCESS_REASON}, follow=True)
        self.assertContains(response, "Data Entry Request Pending")
        self.assertNotContains(response, "> Request Data Entry Access")
        request = OperationalAccessRequest.objects.get(user=self.reviewer)
        self.assertEqual(request.requested_office, "nursing")
        self.assertEqual(request.reason, DATA_ENTRY_ACCESS_REASON)
        self.assertEqual(request.status, "pending")
        self.reviewer.refresh_from_db()
        self.assertFalse(can_manage_regulatory_operations(self.reviewer))
        self.assertFalse(self.reviewer.is_superuser)
        self.assertEqual(self.reviewer.is_staff, initial_staff_flag)
        self.assertEqual(Notification.objects.filter(user=self.registrar).count(), 1)
        self.client.post(reverse("request_full_access"), {"reason": DATA_ENTRY_ACCESS_REASON})
        self.assertEqual(OperationalAccessRequest.objects.filter(user=self.reviewer).count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.registrar).count(), 1)

    def test_rejected_request_can_be_resubmitted_and_notifies_approver_again(self):
        self.client.post(reverse("request_full_access"))
        request = OperationalAccessRequest.objects.get(user=self.reviewer)
        request.status = "rejected"
        request.decision_note = "Confirm your data entry duties with your manager."
        request.save(update_fields=["status", "decision_note"])
        response = self.client.get(reverse("user_profile"))
        self.assertContains(response, "Request Data Entry Access")
        self.assertContains(response, request.decision_note)
        self.client.post(reverse("request_full_access"))
        self.assertEqual(OperationalAccessRequest.objects.filter(user=self.reviewer, status="pending").count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.registrar).count(), 2)

    def test_button_disappears_after_approval_and_is_not_available_to_applicants(self):
        self.client.post(reverse("request_full_access"))
        request = OperationalAccessRequest.objects.get(user=self.reviewer)
        self.client.force_login(self.registrar)
        self.client.post(reverse("decide_operational_access_request", args=[request.pk, "approve"]))
        self.reviewer.refresh_from_db()
        self.assertTrue(can_manage_regulatory_operations(self.reviewer))
        self.assertFalse(self.reviewer.is_superuser)
        self.assertEqual(self.reviewer.role, "reviewer")
        self.client.force_login(self.reviewer)
        response = self.client.get(reverse("user_profile"))
        self.assertNotContains(response, "Request Data Entry Access")
        self.assertNotContains(response, "Data Entry Request Pending")
        applicant = get_user_model().objects.create_user(username="data-entry-applicant", role="nurse")
        self.client.force_login(applicant)
        response = self.client.get(reverse("user_profile"))
        self.assertNotContains(response, "Request Data Entry Access")
        self.client.post(reverse("request_full_access"))
        self.assertFalse(OperationalAccessRequest.objects.filter(user=applicant).exists())
