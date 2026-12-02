from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.workforce.models import AuditLog, DataImportBatch, LicenceCollectionRegister, PracticingLicenseRecord


class LicenceCollectionTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user(username='collector', role='registrar',
            department='Nursing Council', role_approved=True, system_admin_approved=True)
        self.client.force_login(self.staff)
        self.data = dict(applicant_name='Example Nurse', certificate_number='GD 1234',
            hospital_clinic_or_institution='Example Hospital', collected_by='Collector',
            date_collected='2026-08-01', issued_confirmed='on')

    def url(self, kind='full'):
        return reverse('licence_collection_register', args=[kind])

    def test_all_registers_save_edit_search_and_audit(self):
        for kind in ['full', 'provisional', 'overseas', 'temporary']:
            with self.subTest(kind=kind):
                response = self.client.post(self.url(kind), self.data)
                self.assertRedirects(response, self.url(kind))
                entry = LicenceCollectionRegister.objects.get(register_type=kind)
                self.assertEqual(entry.entry_number, 1)
                self.assertEqual(entry.created_by, self.staff)
                self.assertContains(self.client.get(self.url(kind)), f'{kind.title()} Licence Collection Register')
                self.assertContains(self.client.get(self.url(kind), {'q': 'GD 1234'}), 'Example Nurse')
                edit_url = reverse('licence_collection_register_edit', args=[kind, entry.pk])
                self.assertRedirects(self.client.post(edit_url, {**self.data, 'collected_by': 'Updated Collector'}), self.url(kind))
                entry.refresh_from_db()
                self.assertEqual(entry.collected_by, 'Updated Collector')
                self.assertEqual(entry.entry_number, 1)
                self.assertTrue(AuditLog.objects.filter(entity_type='LicenceCollectionRegister', entity_id=str(entry.pk), action='LICENCE_COLLECTION_UPDATED').exists())
        self.assertEqual(LicenceCollectionRegister.objects.count(), 4)

    def test_duplicates_confirmation_dates_and_wrong_register_edit(self):
        self.client.post(self.url(), self.data)
        response = self.client.post(self.url(), {**self.data, 'certificate_number': 'gd 1234'})
        self.assertContains(response, 'already has a collection entry')
        self.assertEqual(LicenceCollectionRegister.objects.count(), 1)
        for extra in [{'issued_confirmed': ''}, {'date_collected': '2099-01-01'}, {'date_submitted': '2026-08-02'}]:
            response = self.client.post(self.url(), {**self.data, 'certificate_number': 'GD 5678', **extra})
            self.assertTrue(response.context['form'].errors)
        entry = LicenceCollectionRegister.objects.get()
        self.assertEqual(self.client.get(reverse('licence_collection_register_edit', args=['temporary', entry.pk])).status_code, 404)

    def test_linked_records_are_scoped_and_do_not_change_licence(self):
        batch = DataImportBatch.objects.create(source_file_name='test.xlsx', source_kind='ndata_workbook')
        for index, (record_type, target, allowed) in enumerate([
            ('full_approved', 'nursingprofessional', True), ('full', 'nursingprofessional', False),
            ('full_approved', 'medicaldoctor', False), ('temporary', 'nursingprofessional', False),
        ]):
            record = PracticingLicenseRecord.objects.create(batch=batch, source_sheet_name='test', source_row=index,
                record_type=record_type, target_model=target, full_name='Linked Nurse')
            response = self.client.post(self.url(), {**self.data, 'certificate_number': f'CERT-{index}', 'practicing_record': record.pk})
            self.assertEqual(response.status_code, 302 if allowed else 200)
            record.refresh_from_db()
            self.assertEqual(record.record_type, record_type)
        self.assertEqual(LicenceCollectionRegister.objects.count(), 1)

    def test_permissions_and_private_evidence(self):
        with TemporaryDirectory() as private_root, override_settings(PRIVATE_COLLECTION_ROOT=private_root):
            response = self.client.post(self.url(), {**self.data, 'collection_evidence': SimpleUploadedFile('signed.pdf', b'%PDF-1.4 test')})
            self.assertEqual(response.status_code, 302)
            entry = LicenceCollectionRegister.objects.get()
            self.assertEqual(self.client.get(reverse('licence_collection_register_edit', args=['full', entry.pk])).status_code, 200)
            evidence_url = reverse('licence_collection_evidence', args=[entry.pk])
            response = self.client.get(evidence_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.4 test')
            response.close()
            for role, department in [('nurse', 'Nursing Council'), ('registrar', 'Medical Board')]:
                user = get_user_model().objects.create_user(username=role, role=role, department=department,
                    role_approved=True, system_admin_approved=True)
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url()).status_code, 403)
                self.assertEqual(self.client.post(self.url(), self.data).status_code, 403)
                self.assertEqual(self.client.get(evidence_url).status_code, 403)
            viewer = get_user_model().objects.create_user(username='viewer', role='reviewer', department='Nursing Council',
                role_approved=True, system_admin_approved=True, operations_approved=False)
            self.client.force_login(viewer)
            self.assertContains(self.client.get(self.url()), 'view-only access')
            self.assertEqual(self.client.post(self.url(), self.data).status_code, 403)
            self.client.logout()
            self.assertEqual(self.client.get(evidence_url).status_code, 302)

    def test_pagination_and_next_number(self):
        self.client.post(self.url(), self.data)
        self.client.post(self.url(), {**self.data, 'certificate_number': 'SECOND'})
        self.assertEqual(LicenceCollectionRegister.objects.get(certificate_number='SECOND').entry_number, 2)
        LicenceCollectionRegister.objects.bulk_create([
            LicenceCollectionRegister(register_type='full', register_year=2026, entry_number=i,
                certificate_number=f'CERT-{i}', applicant_name='Pagination Nurse', collected_by='Collector', date_collected='2026-08-01')
            for i in range(3, 55)
        ])
        response = self.client.get(self.url(), {'page': 2})
        self.assertEqual(len(response.context['entries']), 4)
        self.assertContains(response, 'Page 2 of 2')
        self.assertEqual(len(self.client.get(self.url(), {'print': '1'}).context['entries']), 54)
