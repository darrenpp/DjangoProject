import io
import json
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.http import Http404
from django.test import RequestFactory, TestCase, Client
from django.utils import timezone
from apps.workforce.models import NursingProfessional, MedicalDoctor, Application, DataImportBatch, ImportedWorkbookSheet, MedicalImportReviewRow, NursingImportReviewRow, AuditLog
from .analytics_models import AnalyticsEvidence, AnalyticsSavedView, AnalyticsSnapshot, AnalyticsAlert, AnalyticsIdentityLink
from .analytics_service import build, snapshot, clean_filters, suppressed_release
from .analytics_forms import EvidenceForm
from . import analytics_views as views


class AnalyticsWorkspaceTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.nurse = get_user_model().objects.create_user(username='analytics-nc', role='registrar', department='Nursing Council', role_approved=True, system_admin_approved=True)
        self.medical = get_user_model().objects.create_user(username='analytics-mb', role='registrar', department='Medical Board', role_approved=True, system_admin_approved=True)
        self.admin = get_user_model().objects.create_user(username='analytics-admin', role='admin', is_superuser=True)
        self.person = NursingProfessional.objects.create(first_name='Synthetic', last_name='Nurse', province='Morobe')
        self.doctor = MedicalDoctor.objects.create(first_name='Synthetic', last_name='Doctor')
        batch = DataImportBatch.objects.create(source_file_name='NC.xlsx', source_kind='nursing_test', status='completed')
        NursingImportReviewRow.objects.create(batch=batch, source_row=1, source_sheet='test', full_name='Private example', cycle_year=self.today.year)
        batch = DataImportBatch.objects.create(source_file_name='MB.xlsx', source_kind='medical_test', status='completed')
        sheet = ImportedWorkbookSheet.objects.create(batch=batch, sheet_name='test')
        MedicalImportReviewRow.objects.create(batch=batch, sheet=sheet, source_row=1, fingerprint='x', category='Doctor', full_name='Private doctor')
        self.factory = RequestFactory()

    def request(self, user, data=None, method='get'):
        request = getattr(self.factory, method)('/dashboard/analytics/', data=data or {}, content_type='application/json' if method == 'post' else None)
        request.user = user
        return request

    def evidence(self, **extra):
        values = dict(scope='nursing', kind='authority', subject_model='nursingprofessional', subject_id=self.person.pk,
                      reference='Authority-1', source='Checked authority register', method='Independent verification', province='Morobe',
                      effective_date=self.today-timedelta(days=365), end_date=self.today+timedelta(days=20), confirmed_on=self.today,
                      authority_type='ATP', verified_by=self.nurse)
        values.update(extra)
        return AnalyticsEvidence.objects.create(**values)

    def test_office_isolation_and_no_personal_names_in_aggregates(self):
        for user, requested, expected in [(self.nurse, 'medical', 'nursing'), (self.medical, 'nursing', 'medical')]:
            result = json.loads(views.metrics(self.request(user, {'scope': requested})).content)
            self.assertEqual(result['scope'], expected)
            self.assertNotIn('Private example', str(result)); self.assertNotIn('Private doctor', str(result))
            self.assertEqual(result['metrics']['source_rows'], 1)

    def test_invalid_filters_are_rejected(self):
        for data in [{'year': 'xyz'}, {'as_of': 'yesterday'}, {'as_of': (self.today+timedelta(days=1)).isoformat()}, 'bad']:
            with self.assertRaises(ValidationError): clean_filters(data)

    def test_applicant_denied(self):
        user = get_user_model().objects.create_user(username='applicant', role='nurse')
        with self.assertRaises(Http404): views.metrics(self.request(user))

    def test_anonymous_redirected_and_post_requires_csrf(self):
        self.assertEqual(self.client.get('/dashboard/analytics/metrics/').status_code, 302)
        client = Client(enforce_csrf_checks=True); client.force_login(self.nurse)
        self.assertEqual(client.post('/dashboard/analytics/views/', '{}', content_type='application/json').status_code, 403)

    def test_authorities_count_people_not_repeat_evidence(self):
        self.evidence(); self.evidence(reference='Authority-2')
        result = build('nursing', {})
        self.assertEqual(result['metrics']['current_authorities'], 1)
        self.assertEqual(result['metrics']['practising_people'], 0)

    def test_employment_requires_current_authority_and_recent_confirmation(self):
        self.evidence(); self.evidence(reference='Posting', kind='posting', end_date=None)
        self.assertEqual(build('nursing', {})['metrics']['practising_people'], 1)
        AnalyticsEvidence.objects.filter(kind='posting').update(confirmed_on=self.today-timedelta(days=366))
        self.assertEqual(build('nursing', {})['metrics']['practising_people'], 0)

    def test_unknown_province_review_is_unavailable_not_zero(self):
        result = build('nursing', {'province': 'Morobe'})
        self.assertIsNone(result['metrics']['source_rows'])
        self.assertIsNone(result['metrics']['review_pending'])

    def test_population_rate_requires_documented_denominator(self):
        self.evidence(); self.evidence(reference='Posting', kind='posting', end_date=None)
        self.assertIsNone(build('nursing', {})['rates'][0]['per_10000'])
        self.evidence(reference='Population', kind='population', subject_id=None, subject_model='', population=10000, boundary_version='2024 boundaries')
        self.assertEqual(build('nursing', {})['rates'][0]['per_10000'], 1)

    def test_renewal_cohort_denominator_excludes_future_due_cycles(self):
        self.evidence(renewal_due=self.today-timedelta(days=1))
        self.evidence(reference='Future', renewal_due=self.today+timedelta(days=1))
        result = build('nursing', {})
        self.assertEqual(result['metrics']['renewals_due'], 1)
        self.assertEqual(result['metrics']['renewal_rate'], 0)

    def test_replacement_requires_explicit_approved_application_link(self):
        previous = self.evidence(renewal_due=self.today-timedelta(days=1))
        app = Application.objects.create(form_code='NC3', status='approved', approved_date=self.today-timedelta(days=2))
        self.evidence(reference='Renewed', previous_authority=previous, application=app)
        self.assertEqual(build('nursing', {})['metrics']['renewal_rate'], 100)

    def test_snapshots_are_owner_scoped_and_do_not_change(self):
        payload = build('nursing', {}); obj = snapshot(self.nurse, 'nursing', 'Example', payload)
        self.evidence()
        obj.refresh_from_db(); self.assertEqual(obj.payload['metrics']['current_authorities'], 0)
        with self.assertRaises(Http404): views.snapshot_detail(self.request(self.admin, {'scope': 'nursing'}), obj.pk)
        self.assertEqual(len(obj.checksum), 64)

    def test_saved_views_scope_owned_and_filters_validated(self):
        response = views.saved_views(self.request(self.nurse, {'name': 'Example', 'filters': {'year': str(self.today.year)}, 'tab': 'renewals'}, 'post'))
        self.assertEqual(response.status_code, 200)
        result = json.loads(views.saved_views(self.request(self.medical)).content)
        self.assertEqual(result['views'], [])
        bad = views.saved_views(self.request(self.nurse, {'name':'Bad','filters':'bad'}, 'post'))
        self.assertEqual(bad.status_code, 400)

    def test_scheduler_snapshots_and_threshold_alerts_are_daily_idempotent(self):
        AnalyticsSavedView.objects.create(owner=self.nurse, scope='nursing', name='Pending review', scheduled=True,
                                          filters={}, alert_metric='review_pending', alert_threshold=0)
        for _ in range(2): call_command('refresh_analytics', stdout=io.StringIO())
        self.assertEqual(AnalyticsSnapshot.objects.count(), 1)
        self.assertEqual(AnalyticsAlert.objects.count(), 1)

    def test_cross_office_capture_invalid(self):
        form = EvidenceForm('nursing', data={'kind':'authority', 'subject_model':'medicaldoctor', 'subject_id': self.doctor.pk})
        self.assertFalse(form.is_valid())

    def test_population_form_requires_boundaries_and_positive_population(self):
        data = {'kind':'population', 'reference':'P1', 'source':'NSO', 'method':'Official release', 'effective_date':str(self.today), 'confirmed_on':str(self.today), 'population':0}
        form = EvidenceForm('nursing', data=data)
        self.assertFalse(form.is_valid()); self.assertIn('population', form.errors); self.assertIn('boundary_version', form.errors)

    def test_withdrawn_evidence_excluded_and_audited(self):
        obj = self.evidence()
        response = views.withdraw(self.request(self.nurse, {'reason':'Source corrected'}, 'post'), obj.pk)
        # RequestFactory JSON does not populate request.POST for a form endpoint.
        self.assertEqual(response.status_code, 400)
        request = self.factory.post('/', {'reason':'Source corrected'}); request.user = self.nurse
        response = views.withdraw(request, obj.pk)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(build('nursing', {})['metrics']['current_authorities'], 0)
        self.assertTrue(AuditLog.objects.filter(action='analytics_evidence_withdraw').exists())

    def test_exports_have_metadata_and_no_formula_injection(self):
        self.assertEqual(views.safe_cell('=WEBSERVICE("x")')[0], "'")
        for output in ['csv','xlsx','pdf']:
            response = views.export(self.request(self.nurse), output)
            self.assertEqual(response.status_code, 200); self.assertGreater(len(response.content), 100)
        self.assertTrue(AuditLog.objects.filter(action='analytics_export').exists())

    def test_drill_dimension_allowlist_and_templates(self):
        response = views.drill(self.request(self.nurse, {'dataset':'sources'}))
        self.assertContains(response, 'Private example')
        self.assertNotContains(response, 'Private doctor')
        response = views.drill(self.request(self.nurse, {'dataset':'sources','dimension':'raw_payload','value':'secret'}))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(views.capture(self.request(self.nurse)).status_code, 200)

    def test_release_is_conservative_and_not_public(self):
        payload = build('nursing', {})
        self.assertTrue(suppressed_release(payload, 5)['suppressed'])
        obj = snapshot(self.nurse, 'nursing', 'Test', payload)
        response = self.client.get(f'/dashboard/analytics/snapshots/{obj.pk}/release/')
        self.assertEqual(response.status_code, 302)

    def test_confirmed_identity_links_deduplicate_registry_pairs(self):
        from apps.workforce.models import Midwife
        import uuid
        other = Midwife.objects.create(first_name='Same', last_name='Person')
        self.evidence(); self.evidence(reference='Second category', subject_model='midwife', subject_id=other.pk)
        key = uuid.uuid4()
        for model, pk in [('nursingprofessional', self.person.pk), ('midwife', other.pk)]:
            AnalyticsIdentityLink.objects.create(scope='nursing', canonical_key=key, subject_model=model, subject_id=pk, proof_reference='Checked identity', verified_by=self.nurse)
        self.assertEqual(build('nursing', {})['metrics']['current_authorities'], 1)

    def test_authority_type_filter_does_not_imply_source_classifications(self):
        self.evidence(authority_type='ATP')
        data = build('nursing', {'authority_type':'ATP'})
        self.assertEqual(data['metrics']['current_authorities'], 1)
        self.assertIsNone(data['metrics']['source_rows'])
        self.assertIsNone(data['metrics']['activity_rows'])

    def test_capture_cannot_grant_legal_approval(self):
        app = Application.objects.create(form_code='NC3', status='pending')
        data = {'kind':'authority', 'subject_model':'nursingprofessional', 'subject_id':self.person.pk,
                'reference':'Checked', 'source':'Proof register', 'method':'Independent check', 'effective_date':str(self.today),
                'end_date':str(self.today+timedelta(days=365)), 'confirmed_on':str(self.today), 'authority_type':'ATP',
                'authority_status':'current', 'identity_checked':True, 'application':app.pk}
        self.assertFalse(EvidenceForm('nursing', data=data).is_valid())
        app.refresh_from_db(); self.assertEqual(app.status, 'pending')

    def test_non_operational_office_user_cannot_capture_or_reconcile(self):
        user = get_user_model().objects.create_user(username='read-only-mb', role='reviewer', department='Medical Board')
        from django.core.exceptions import PermissionDenied
        for handler in [views.capture, views.identities]:
            with self.assertRaises(PermissionDenied): handler(self.request(user))

    def test_cross_office_snapshot_id_cannot_be_exported(self):
        obj = snapshot(self.medical, 'medical', 'Medical snapshot', build('medical', {}))
        with self.assertRaises(Http404): views.export(self.request(self.nurse, {'snapshot':str(obj.pk)}), 'csv')

    def test_counts_and_table_reconcile(self):
        payload = build('nursing', {})
        response = views.drill(self.request(self.nurse, {'dataset':'sources'}))
        self.assertEqual(payload['metrics']['source_rows'], 1)
        self.assertContains(response, '1 records match')
        self.assertIn('no-store', response['Cache-Control'])

    def test_saved_dashboard_allows_only_approved_series(self):
        request = self.request(self.nurse, {'name':'Custom','tab':'explore','configuration':{'widgets':[{'series':'raw_sql','type':'bar'}]}}, 'post')
        self.assertEqual(views.saved_views(request).status_code, 400)
        request = self.request(self.nurse, {'name':'Custom','tab':'explore','configuration':{'widgets':[{'series':'cadres','type':'bar'}]}}, 'post')
        self.assertEqual(views.saved_views(request).status_code, 200)
        self.assertEqual(AnalyticsSavedView.objects.get().configuration['widgets'][0]['series'], 'cadres')

    def test_current_authority_drill_excludes_expired_evidence(self):
        self.evidence(reference='Current authority')
        self.evidence(reference='Expired authority', end_date=self.today-timedelta(days=1))
        response = views.drill(self.request(self.nurse, {'dataset':'evidence','condition':'current_authority'}))
        self.assertContains(response, 'Current authority')
        self.assertNotContains(response, 'Expired authority')
