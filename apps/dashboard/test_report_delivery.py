from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.dashboard.context_processors import _staff_page_guide
from apps.dashboard.models import AIAssistantActionRequest, GeneratedReportArtifact
from apps.workforce.models import AuditLog


class GeneratedReportDeliveryTests(TestCase):
    def setUp(self):
        self.media_root = TemporaryDirectory()
        self.addCleanup(self.media_root.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

        user_model = get_user_model()
        self.admin = user_model.objects.create_user(
            username='report.delivery.admin',
            password='StrongPass123!',
            role='admin',
            is_staff=True,
            is_superuser=True,
        )
        self.medical_registrar = user_model.objects.create_user(
            username='report.delivery.medical',
            password='StrongPass123!',
            role='registrar',
            department='Medical Board',
            role_approved=True,
            system_admin_approved=True,
        )

    def test_missing_saved_report_file_returns_404(self):
        artifact = GeneratedReportArtifact.objects.create(
            report_key='monthly_analytics', scope='all', title='Missing report',
            filename='missing.pdf', content_type='application/pdf',
            file='generated_reports/nonexistent.pdf', generated_by=self.admin,
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse('generated_report_file', args=[artifact.pk]))
        self.assertEqual(response.status_code, 404)

    def test_cross_office_link_offers_only_the_current_office_report(self):
        from django.core.files.base import ContentFile
        nursing_user = get_user_model().objects.create_user(
            username='report.delivery.nursing.scope', role='registrar',
            department='Nursing Council', role_approved=True, system_admin_approved=True,
        )
        medical = GeneratedReportArtifact.objects.create(
            report_key='monthly_analytics', scope='medical', title='Private medical report',
            filename='private-medical.pdf', content_type='application/pdf', generated_by=self.medical_registrar,
        )
        medical.file.save('private-medical.pdf', ContentFile(b'%PDF-1.4 medical'))
        nursing = GeneratedReportArtifact.objects.create(
            report_key='monthly_analytics', scope='nursing', title='Nursing PHA report',
            filename='nursing.pdf', content_type='application/pdf', generated_by=nursing_user,
        )
        nursing.file.save('nursing.pdf', ContentFile(b'%PDF-1.4 nursing'))
        self.client.force_login(nursing_user)
        for name in ['generated_report_detail', 'generated_report_file']:
            response = self.client.get(reverse(name, args=[medical.pk]))
            self.assertContains(response, 'not available in your current workspace', status_code=404)
            self.assertContains(response, reverse('generated_report_detail', args=[nursing.pk]), status_code=404)
            self.assertNotContains(response, 'Private medical report', status_code=404)
            self.assertNotContains(response, 'private-medical.pdf', status_code=404)
            self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        response = self.client.get(reverse('generated_report_file', args=[nursing.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()
        self.client.force_login(self.medical_registrar)
        response = self.client.get(reverse('generated_report_file', args=[medical.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()

    @patch('apps.dashboard.views._official_report_output')
    def test_approved_ai_report_is_saved_audited_and_opened_from_report_library(self, build_output):
        build_output.return_value = {
            'title': 'Monthly analytics report',
            'filename': 'nursing_monthly.pdf',
            'content': b'%PDF-1.4\nreport',
            'content_type': 'application/pdf',
            'freshness_scope': 'nursing',
        }
        action_request = AIAssistantActionRequest.objects.create(
            action_type='report_draft',
            scope='nursing',
            status=AIAssistantActionRequest.STATUS_APPROVED,
            title='Prepare monthly analytics report',
            action_payload={'report_key': 'monthly_analytics'},
            requested_by=self.admin,
        )

        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('staff_ai_action_request_generate_report', args=[action_request.pk]),
        )

        artifact = GeneratedReportArtifact.objects.get(action_request=action_request)
        self.assertRedirects(response, reverse('generated_report_detail', args=[artifact.pk]))
        self.assertTrue(artifact.file.storage.exists(artifact.file.name))
        action_request.refresh_from_db()
        self.assertEqual(action_request.status, AIAssistantActionRequest.STATUS_COMPLETED)
        self.assertTrue(AuditLog.objects.filter(
            action='REPORT_GENERATED',
            entity_type='GeneratedReportArtifact',
            entity_id=str(artifact.pk),
            actor=self.admin,
        ).exists())
        self.assertTrue(AuditLog.objects.filter(
            action='AI_ACTION_REQUEST_COMPLETED',
            entity_type='AIAssistantActionRequest',
            entity_id=str(action_request.pk),
            actor=self.admin,
        ).exists())
        self.assertContains(self.client.get(reverse('generated_report_list')), artifact.filename)
        self.assertContains(self.client.get(reverse('generated_report_detail', args=[artifact.pk])), 'Download')

        self.client.force_login(self.medical_registrar)
        self.assertEqual(
            self.client.get(reverse('generated_report_detail', args=[artifact.pk])).status_code,
            404,
        )

    @patch('apps.dashboard.views._official_report_output')
    def test_authorised_registrar_can_generate_report_without_action_queue(self, build_output):
        build_output.return_value = {
            'title': 'Monthly analytics report',
            'filename': 'nursing_direct_monthly.pdf',
            'content': b'%PDF-1.4\ndirect report',
            'content_type': 'application/pdf',
            'freshness_scope': 'nursing',
        }
        registrar = get_user_model().objects.create_user(
            username='report.delivery.nursing.registrar',
            password='StrongPass123!',
            role='registrar',
            department='Nursing Council',
            role_approved=True,
            system_admin_approved=True,
        )
        self.client.force_login(registrar)

        response = self.client.post(
            reverse('staff_ai_generate_report_directly'),
            data='{"report_key":"monthly_analytics","assistant_message_id":"42"}',
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 200)
        artifact = GeneratedReportArtifact.objects.get(filename='nursing_direct_monthly.pdf')
        self.assertEqual(response.json()['report_url'], reverse('generated_report_detail', args=[artifact.pk]))
        self.assertFalse(AIAssistantActionRequest.objects.exists())
        self.assertTrue(AuditLog.objects.filter(
            action='AI_REPORT_GENERATED_DIRECT',
            entity_type='GeneratedReportArtifact',
            entity_id=str(artifact.pk),
            actor=registrar,
        ).exists())

    def test_scope_workspace_shows_the_correct_applicant_interface(self):
        user_model = get_user_model()
        nurse = user_model.objects.create_user(
            username='report.delivery.nurse',
            password='StrongPass123!',
            role='nurse',
        )
        self.client.force_login(nurse)

        response = self.client.get(
            reverse('scope_workspace') + '?continue=public_nurse_provisional_register',
        )

        self.assertContains(response, 'Nursing Council workspace')
        self.assertContains(response, 'Your step-by-step guide')
        self.assertContains(response, 'Upload required evidence')
        self.assertContains(response, 'Continue my registration')
        self.assertContains(response, reverse('public_nurse_provisional_register'))

    def test_staff_page_shows_a_first_visit_guide(self):
        self.client.force_login(self.medical_registrar)

        response = self.client.get(reverse('scope_workspace'))

        self.assertContains(response, 'First visit guide')
        self.assertContains(response, 'Page Guide')
        self.assertContains(response, 'numbered onboarding steps')
        self.assertContains(response, 'PNG Medical Board')
        self.assertContains(response, 'page-guide-modal--medical')

    def test_each_major_staff_section_has_a_specific_page_guide(self):
        request_factory = RequestFactory()

        def guide_for(url_name):
            request = request_factory.get('/dashboard/example/')
            request.resolver_match = SimpleNamespace(url_name=url_name)
            return _staff_page_guide(request, self.medical_registrar)

        workspace_guide = guide_for('scope_workspace')
        facilities_guide = guide_for('facilities_directory')
        complaints_guide = guide_for('complaint_case_list')

        self.assertEqual(workspace_guide['key'], 'v2-scope_workspace')
        self.assertEqual(workspace_guide['title'], 'My Workspace guide')
        self.assertEqual(facilities_guide['title'], 'Facilities and institutions guide')
        self.assertIn('facility or institution', facilities_guide['steps'][1])
        self.assertEqual(complaints_guide['title'], 'Complaints and ICMS guide')
        self.assertIn('not a finding', complaints_guide['terms'][0]['description'])
