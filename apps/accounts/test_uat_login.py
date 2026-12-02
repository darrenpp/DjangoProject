from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(REQUIRE_STAFF_MFA=False)
class UATPasswordLoginTests(TestCase):
    def setUp(self):
        self.password = 'OnlyForIsolatedUATTests123!'
        self.user = get_user_model().objects.create_user(
            username='uat.staff', password=self.password, role='reviewer',
            email='uat.staff@example.test', department='Medical Board',
        )

    @patch('apps.accounts.security.send_mail')
    def test_approved_staff_login_without_email(self, send_mail):
        for role in ('admin', 'registrar', 'reviewer'):
            with self.subTest(role=role):
                self.user.role = role
                self.user.save()
                self.client.logout()
                response = self.client.post(reverse('staff_login'), {
                    'username': self.user.username, 'password': self.password,
                })
                self.assertEqual(response.status_code, 302)
                self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        send_mail.assert_not_called()

    def test_wrong_password_is_still_rejected(self):
        self.client.post(reverse('staff_login'), {
            'username': self.user.username, 'password': 'IncorrectPassword123!',
        })
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_unapproved_staff_still_cannot_login(self):
        self.user.system_admin_approved = False
        self.user.save()
        response = self.client.post(reverse('staff_login'), {
            'username': self.user.username, 'password': self.password,
        })
        self.assertContains(response, 'waiting for System Admin approval')
        self.assertNotIn('_auth_user_id', self.client.session)

    @override_settings(REQUIRE_STAFF_MFA=True)
    @patch('apps.accounts.security.send_mail', side_effect=OSError('Unavailable SMTP'))
    def test_production_mfa_remains_fail_closed(self, send_mail):
        response = self.client.post(reverse('staff_login'), {
            'username': self.user.username, 'password': self.password,
        }, follow=True)
        self.assertContains(response, 'Security verification could not be sent')
        self.assertNotIn('_auth_user_id', self.client.session)
        send_mail.assert_called_once()
