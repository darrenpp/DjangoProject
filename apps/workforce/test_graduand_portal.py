from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from apps.accounts.forms import PublicUserRegistrationForm
from apps.workforce.models import Application

class GraduandPortalTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='graduand-pilot',password='Graduand-test-123',role='graduand')
        self.nurse=get_user_model().objects.create_user(username='nurse-pilot',password='Graduand-test-123',role='nurse')

    def test_home_keeps_both_portals(self):
        response=self.client.get('/home/')
        self.assertContains(response,'Graduand Portal')
        self.assertContains(response,'Secure Correspondence')
        self.assertContains(response,'/accounts/graduand/login/')

    def test_dedicated_sign_in_accepts_graduands_and_rejects_other_roles(self):
        response=self.client.post(reverse('graduand_portal_login'),{'username':self.nurse.username,'password':'Graduand-test-123'})
        self.assertContains(response,'correct login page')
        self.assertNotIn('_auth_user_id',self.client.session)
        response=self.client.post(reverse('graduand_portal_login'),{'username':self.user.username,'password':'Graduand-test-123'})
        self.assertRedirects(response,reverse('graduand_licensing_portal'),fetch_redirect_response=False)

    def test_workspace_requires_graduand_role(self):
        self.assertEqual(self.client.get(reverse('graduand_licensing_portal')).status_code,302)
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse('graduand_licensing_portal')).status_code,403)
        self.assertEqual(self.client.get(reverse('graduand_portal_login')).status_code,403)

    def test_workspace_exposes_only_two_licensing_actions_and_own_history(self):
        own=Application.objects.create(form_code='NC1',submitted_by=self.user)
        Application.objects.create(form_code='NC2',submitted_by=self.nurse)
        Application.objects.create(form_code='NC3',submitted_by=self.user)
        self.client.force_login(self.user)
        response=self.client.get(reverse('graduand_licensing_portal'))
        self.assertContains(response,'Apply for provisional licence')
        self.assertContains(response,'Apply for full licence')
        self.assertEqual(list(response.context['applications']),[own])

    def test_only_nc1_and_nc2_can_be_opened(self):
        self.client.force_login(self.user)
        for code in ('NC1','NC2'):
            self.assertEqual(self.client.get(reverse('public_form_code_register',args=[code])).status_code,200,code)
        for code in ('NC3','NC8','MD1','MBRN','G3'):
            self.assertEqual(self.client.get(reverse('public_form_code_register',args=[code])).status_code,403,code)
            self.assertEqual(self.client.post(reverse('public_form_code_register',args=[code]),{}).status_code,403,code)
        self.assertEqual(self.client.post(reverse('public_nurse_renewal'),{}).status_code,403)

    def test_signup_only_allows_graduand_role(self):
        response=self.client.get(reverse('public_graduand_account_register'))
        self.assertEqual(response.status_code,200)
        form=response.context['form']
        self.assertEqual({value for value,label in form.fields['role'].choices},{'graduand'})
        self.assertEqual(response.context['signup_login_url'],reverse('graduand_portal_login'))
        with self.assertRaises(ValidationError):form.fields['role'].clean('nurse')
