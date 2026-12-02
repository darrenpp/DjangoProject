from datetime import date
from io import StringIO
from tempfile import TemporaryDirectory
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.dashboard.models import Receipt
from apps.dashboard.review_queries import open_data_quality_reviews
from apps.dashboard.scoped_kpis import build_scoped_kpis
from apps.dashboard.views import _data_quality_review_queryset_for_user, _receipt_review_queryset_for_scope
from apps.workforce.models import Application, AuditLog, CommunityHealthWorker, DataImportBatch, MedicalDoctor, MissingDataReview, NursingProfessional, PracticingLicenseRecord
from apps.workforce.services.data_quality import _upsert_review
from apps.workforce.services.medical_review_sync import medical_record_issues, sync_medical_record_review


class MedicalReviewSyncTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='medical.sync', role='registrar', department='Medical Board')
        self.batch = DataImportBatch.objects.create(source_file_name='medical-sync.xlsx', source_kind='medical_board_workbook')
        self.record = CommunityHealthWorker.objects.create(
            first_name='Helen', last_name='Mora', registration_no='CHW-SYNC-1', applicant_type='national',
            nationality='Papua New Guinea', primary_phone='70000001', gender='Female', date_of_birth=date(1988, 1, 1),
            province='Central', community_id='CHW-001', training_level='Certificate',
        )
        self.review, _ = _upsert_review(self.record, medical_record_issues(self.record))

    def test_correcting_last_issue_resolves_task_without_approving_application(self):
        app = Application.objects.create(form_code='CHW1', status='pending')
        self.assertEqual(open_data_quality_reviews('medical').count(), 1)
        self.record.email = 'helen@example.org'
        self.record.save()
        self.review.refresh_from_db()
        app.refresh_from_db()
        self.assertEqual(self.review.status, 'resolved')
        self.assertEqual(self.review.missing_fields, [])
        self.assertEqual(self.review.missing_count, 0)
        self.assertIsNotNone(self.review.resolved_at)
        self.assertEqual(open_data_quality_reviews('medical').count(), 0)
        self.assertEqual(app.status, 'pending')
        self.assertTrue(AuditLog.objects.filter(action='MEDICAL_DATA_REVIEW_RECONCILED').exists())

    def test_partial_correction_refreshes_issues_and_preserves_notified_state(self):
        self.record.primary_phone = ''
        self.record.save()
        MissingDataReview.objects.filter(pk=self.review.pk).update(status='notified')
        self.record.email = 'helen@example.org'
        self.record.save()
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'notified')
        self.assertEqual(self.review.missing_fields, ['Phone number'])
        self.assertEqual(self.review.missing_count, 1)

    def test_resolved_record_reopens_when_a_new_problem_is_saved(self):
        self.record.email = 'helen@example.org'
        self.record.save()
        self.record.community_id = ''
        self.record.save()
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'under_review')
        self.assertEqual(self.review.missing_fields, ['Community ID'])
        self.assertIsNone(self.review.resolved_at)

    def test_unchanged_save_is_idempotent_and_manual_resolution_is_respected(self):
        MissingDataReview.objects.filter(pk=self.review.pk).update(status='resolved')
        self.record.save()
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'resolved')
        count = AuditLog.objects.count()
        self.record.save()
        self.assertEqual(AuditLog.objects.count(), count)

    def test_medical_import_correction_updates_only_its_own_review(self):
        record = PracticingLicenseRecord.objects.create(
            batch=self.batch,
            full_name='Adam Mora', target_model='medicaldoctor', record_type='full',
            registration_no='MD-SYNC-1', record_year=2026, applicant_type='national', nationality='Papua New Guinea',
        )
        review, _ = _upsert_review(record, medical_record_issues(record))
        record.issued_date = date(2026, 1, 1)
        record.save()
        review.refresh_from_db()
        self.assertEqual(review.status, 'resolved')
        nurse = NursingProfessional.objects.create(first_name='Lina', last_name='Mora', registration_no='RN-SYNC-1')
        nursing_review, _ = _upsert_review(nurse, ['Phone number'])
        nurse.primary_phone = '70000002'
        nurse.save()
        nursing_review.refresh_from_db()
        self.assertEqual(nursing_review.status, 'under_review')

    def test_kpi_and_queue_count_same_medical_profiles_imports_and_receipts(self):
        imported = PracticingLicenseRecord.objects.create(batch=self.batch, target_model='medicaldoctor', full_name='Adam Mora', source_row=1)
        _upsert_review(imported, ['Record year'])
        nursing = PracticingLicenseRecord.objects.create(batch=self.batch, target_model='nursingprofessional', full_name='Lina Mora', source_row=2)
        _upsert_review(nursing, ['Record year'])
        receipt = Receipt.objects.create(receipt_number='SYNC-PAY-1', amount=70,
            payer_content_type=ContentType.objects.get_for_model(self.record), payer_object_id=self.record.pk)
        MissingDataReview.objects.create(content_type=ContentType.objects.get_for_model(receipt), object_id=receipt.pk,
                                        professional_type='Receipt / Payment', missing_fields=['Evidence'], missing_count=1)
        payload = build_scoped_kpis(self.user, 'medical')
        tiles = {tile['label']: tile['value'] for group in payload['groups'] for tile in group['items']}
        self.assertEqual(tiles['Data-quality reviews'], 3)
        self.assertEqual(_data_quality_review_queryset_for_user(self.user, 'medical').count(), 3)
        self.assertEqual(_receipt_review_queryset_for_scope('medical').count(), 1)
        self.assertEqual(tiles['Pending receipt reviews'], 1)
        receipt.status = 'completed'
        receipt.save()
        payload = build_scoped_kpis(self.user, 'medical')
        tiles = {tile['label']: tile['value'] for group in payload['groups'] for tile in group['items']}
        self.assertEqual(tiles['Pending receipt reviews'], 0)

    def test_new_staff_entered_record_gets_task_only_when_it_has_issues(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('record_create', args=['medicaldoctor']), {
            'first_name': 'Adam', 'last_name': 'Mora', 'registration_no': 'MD-STAFF-1', 'applicant_type': 'national',
            'nationality': 'Papua New Guinea',
        })
        self.assertEqual(response.status_code, 302, getattr(response, 'context', None))
        doctor = MedicalDoctor.objects.get(registration_no='MD-STAFF-1')
        review = MissingDataReview.objects.get(content_type=ContentType.objects.get_for_model(doctor), object_id=doctor.pk)
        self.assertEqual(review.missing_fields, medical_record_issues(doctor))
        detail = self.client.get(response.url)
        self.assertContains(detail, 'still need information')

    def test_unclassified_nursing_import_is_not_medical_review_work(self):
        batch = DataImportBatch.objects.create(source_file_name='nursing.xlsx', source_kind='nursing_workbook')
        record = PracticingLicenseRecord.objects.create(batch=batch, target_model='other', full_name='Lina Mora')
        review, _ = _upsert_review(record, ['Record year'])
        record.record_year = 2026
        record.save()
        review.refresh_from_db()
        self.assertEqual(review.missing_fields, ['Record year'])
        self.assertNotIn(review.pk, open_data_quality_reviews('medical').values_list('pk', flat=True))

    def test_reconciliation_preview_does_not_write_and_apply_preserves_ledger(self):
        CommunityHealthWorker.objects.filter(pk=self.record.pk).update(email='helen@example.org')
        output = StringIO()
        call_command('reconcile_medical_reviews', stdout=output)
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'under_review')
        self.assertIn('"would_resolve": 1', output.getvalue())
        with TemporaryDirectory() as root:
            ledger = Path(root) / 'before.jsonl'
            call_command('reconcile_medical_reviews', apply=True, audit_file=str(ledger), stdout=StringIO())
            self.assertTrue(ledger.is_file())
            self.assertIn('under_review', ledger.read_text())
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'resolved')

    def test_staff_assistant_counts_refresh_after_cached_record_correction(self):
        from apps.dashboard.staff_ai import build_staff_ai_context
        initial = build_staff_ai_context(self.user, detailed=False)
        self.assertEqual(initial['missing_review_count'], 1)
        self.record.email = 'helen@example.org'
        self.record.save()
        refreshed = build_staff_ai_context(self.user, detailed=False)
        self.assertEqual(refreshed['missing_review_count'], 0)
