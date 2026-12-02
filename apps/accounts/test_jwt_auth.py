from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class JWTAuthenticationTests(TestCase):
    def test_non_staff_account_can_receive_a_standard_token_pair(self):
        user = get_user_model().objects.create_user(
            username="jwt.applicant",
            password="StrongPass123!",
            role="nurse",
        )

        response = self.client.post(reverse("token_obtain_pair"), {"username": user.username, "password": "StrongPass123!"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        self.assertIn("refresh", response.json())

    def test_unapproved_staff_account_cannot_receive_a_token(self):
        user = get_user_model().objects.create_user(
            username="jwt.pending.registrar",
            password="StrongPass123!",
            role="registrar",
        )
        get_user_model().objects.filter(pk=user.pk).update(role_approved=False, system_admin_approved=False)

        response = self.client.post(reverse("token_obtain_pair"), {"username": user.username, "password": "StrongPass123!"})

        self.assertEqual(response.status_code, 401)
        self.assertIn("awaiting", str(response.json()["detail"]).lower())
