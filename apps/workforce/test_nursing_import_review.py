import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.http import Http404
from django.test import RequestFactory, TestCase
from openpyxl import Workbook

from apps.dashboard.nursing_import_review import nursing_import_review, nursing_import_review_notice
from apps.workforce.models import DataImportBatch, MissingDataReview, NursingImportReviewRow, PracticingLicenseRecord
from apps.workforce.services.data_quality import quality_approved_import_records
from apps.workforce.services.nursing_import_review import stage_nursing_import_review


class NursingImportReviewTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / 'source.xlsx'
        self.audit_path = Path(temporary.name) / 'audit.json'
        headers = ['Full Name', 'Registration No', 'Cadre Mapping', 'ATP Cycle Year']
        values = [('Imported Nurse', 'GD 100', 'Registered Nurse', 2026),
                  ('Conflicting Nurse', 'GD 200', 'Registered Nurse', 2026),
                  ('Duplicate Nurse', 'GD 300', 'Registered Nurse', 2026)]
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Data_Entry_Template'
        sheet.append(headers)
        for row in values:
            sheet.append(row)
        workbook.save(self.source)
        self.audit = {'rows': [
            {'row': number, 'data': dict(zip(headers, row)), 'status': status,
             'reason': reason, 'matches': []}
            for number, row, status, reason in zip(range(2, 5), values,
                ['ready', 'review', 'duplicate'], ['New record', 'Conflicting registration', 'Existing ATP'])
        ]}
        self.audit_path.write_text(json.dumps(self.audit), encoding='utf-8')
        self.original = DataImportBatch.objects.create(
            source_file_name=self.source.name, source_file_path=str(self.source),
            source_sha256=hashlib.sha256(self.source.read_bytes()).hexdigest(),
            source_kind='nursing_data_entry_template', status='completed',
        )
        self.record = PracticingLicenseRecord.objects.create(
            batch=self.original, source_sheet_name=sheet.title, source_row=2,
            record_type='practicing_license', target_model='nursingprofessional',
            full_name='Imported Nurse', registration_no='GD 100', record_year=2026,
        )
        self.staff = get_user_model().objects.create_user(
            username='reviewstaff', role='registrar', department='Nursing Council',
        )

    def stage(self):
        return stage_nursing_import_review(original_batch_id=self.original.pk, audit_path=self.audit_path)

    def test_staging_preserves_source_and_is_idempotent_without_live_duplicates(self):
        batch, created = self.stage()
        self.assertTrue(created)
        self.assertEqual(batch.nursing_review_rows.count(), 3)
        self.assertEqual(batch.summary['under_review'], 2)
        self.assertEqual(PracticingLicenseRecord.objects.count(), 1)
        linked = batch.nursing_review_rows.get(source_row=2)
        self.assertEqual(linked.imported_record, self.record)
        self.assertEqual(linked.raw_payload, self.audit['rows'][0]['data'])
        self.assertEqual(batch.nursing_review_rows.get(source_row=4).status, 'duplicate_skipped')
        again, created = self.stage()
        self.assertFalse(created)
        self.assertEqual(again.pk, batch.pk)
        self.assertEqual(NursingImportReviewRow.objects.count(), 3)
        self.assertEqual(MissingDataReview.objects.count(), 1)

    def test_held_imports_stay_out_of_quality_approved_totals_even_if_generic_audit_resolves(self):
        self.assertEqual(quality_approved_import_records(PracticingLicenseRecord.objects.all()).count(), 1)
        self.stage()
        MissingDataReview.objects.update(status='resolved')
        self.assertEqual(quality_approved_import_records(PracticingLicenseRecord.objects.all()).count(), 0)
        NursingImportReviewRow.objects.filter(imported_record=self.record).update(status='cleared')
        self.assertEqual(quality_approved_import_records(PracticingLicenseRecord.objects.all()).count(), 1)

    def test_incomplete_or_tampered_audit_cannot_partially_stage(self):
        self.audit['rows'][1]['data']['Full Name'] = 'Changed Name'
        self.audit_path.write_text(json.dumps(self.audit), encoding='utf-8')
        with self.assertRaisesMessage(ValueError, 'Source data differs'):
            self.stage()
        self.assertEqual(DataImportBatch.objects.count(), 1)
        self.assertEqual(NursingImportReviewRow.objects.count(), 0)
        self.assertEqual(MissingDataReview.objects.count(), 0)

    def test_changed_workbook_is_rejected(self):
        self.source.write_bytes(b'changed')
        with self.assertRaisesMessage(ValueError, 'Source workbook differs'):
            self.stage()
        self.assertEqual(NursingImportReviewRow.objects.count(), 0)

    def test_staff_page_filters_and_keeps_duplicates_separate(self):
        self.stage()
        factory = RequestFactory()
        request = factory.get('/dashboard/nursing-council/import-review/', {'placement': 'staged'})
        request.user = self.staff
        response = nursing_import_review(request)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Conflicting Nurse')
        self.assertNotContains(response, 'Imported Nurse')
        self.assertNotContains(response, 'Duplicate Nurse')
        request = factory.get('/', {'status': 'duplicate_skipped'})
        request.user = self.staff
        response = nursing_import_review(request)
        self.assertContains(response, 'Duplicate Nurse')
        self.assertNotContains(response, 'Conflicting Nurse')
        notice = nursing_import_review_notice()['nursing_import_review_notice']
        self.assertEqual((notice['pending'], notice['linked'], notice['staged'], notice['duplicates']), (2, 1, 1, 1))

    def test_medical_and_practitioner_accounts_cannot_read_nursing_imports(self):
        for role, department in [('registrar', 'Medical Board'), ('nurse', 'Nursing Council')]:
            self.staff.role = role
            self.staff.department = department
            request = RequestFactory().get('/')
            request.user = self.staff
            with self.assertRaises(Http404):
                nursing_import_review(request)
