from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.dashboard.medical_recent import recent_medical_applications, recent_medical_records, recent_section
from apps.workforce.models import Application, Cadre, DataImportBatch, MedicalDoctor, PracticingLicenseRecord


class MedicalRecentApplicationsTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def section(self, params=None):
        return recent_section(
            self.factory.get('/', params or {}), recent_medical_applications(),
            'recent_apps', 'recent-medical-applications',
        )

    def test_all_applications_are_reachable_newest_first_without_nursing_rows(self):
        applications = [Application.objects.create(form_code='MD1') for _ in range(17)]
        Application.objects.create(form_code='G1')
        section = self.section()
        self.assertEqual(section['page'].paginator.count, 17)
        self.assertEqual(section['page'][0], applications[-1])
        self.assertEqual(list(self.section({'recent_apps_page': 2})['page']), list(reversed(applications[:2])))
        self.assertEqual(self.section({'recent_apps_page': 'invalid'})['page'].number, 1)

    def test_filters_combine_and_preserve_other_dashboard_parameters(self):
        match = Application.objects.create(form_code='HEO1', payload={'specialty': 'Public Health'})
        Application.objects.create(form_code='MD1', payload={'specialty': 'Public Health'})
        Application.objects.create(form_code='HEO1', payload={'specialty': 'Emergency Medicine'})
        section = self.section({'recent_apps_cadre': 'Health Extension Officer',
                                'recent_apps_specialty': 'Public Health', 'medical_province': 'Central'})
        self.assertEqual(list(section['page']), [match])
        self.assertIn(('medical_province', 'Central'), section['hidden_params'])
        self.assertIn('medical_province=Central', section['reset_url'])
        self.assertNotIn('recent_apps_cadre', section['reset_url'])
        self.assertIn('Medical Doctor', section['options']['cadre'])
        self.assertEqual(self.section({'recent_apps_cadre': 'Unknown'})['page'].paginator.count, 0)

    def test_linked_cadre_and_specialty_and_unlinked_fallbacks(self):
        cadre = Cadre.objects.create(name='Health Extension Officer', category='medical')
        doctor = MedicalDoctor.objects.create(first_name='Recent', last_name='Applicant', cadre=cadre, specialty='Surgery')
        application = Application.objects.create(form_code='MBRN',
            content_type=ContentType.objects.get_for_model(doctor), object_id=doctor.pk)
        row = recent_medical_applications().get(pk=application.pk)
        self.assertEqual(row.recent_cadre, 'Health Extension Officer')
        self.assertEqual(row.recent_specialty, 'Surgery')
        application.payload = {'specialty': 'Public Health'}
        application.save()
        self.assertEqual(recent_medical_applications().get(pk=application.pk).recent_specialty, 'Public Health')
        unlinked = Application.objects.create(form_code='CHW1')
        row = recent_medical_applications().get(pk=unlinked.pk)
        self.assertEqual(row.recent_cadre, 'Community Health Worker')
        self.assertEqual(row.recent_specialty, 'Not recorded')

    def test_imported_records_order_by_addition_and_filter_cadre_specialty(self):
        batch = DataImportBatch.objects.create(source_file_name='recent.xlsx', source_kind='medical_board_workbook', status='completed')
        older = PracticingLicenseRecord.objects.create(batch=batch, record_type='full', target_model='medicaldoctor', full_name='Earlier import', record_year=2026)
        newer = PracticingLicenseRecord.objects.create(batch=batch, source_row=2, record_type='full', target_model='other', full_name='New HEO import', record_year=2000, category='Health Extension Officer', specialty='Public Health')
        PracticingLicenseRecord.objects.filter(pk=older.pk).update(created_at=timezone.now() - timedelta(days=1))
        queryset = recent_medical_records(PracticingLicenseRecord.objects.all())
        self.assertEqual(queryset.first(), newer)
        section = recent_section(self.factory.get('/', {'recent_records_cadre': 'Health Extension Officer', 'recent_records_specialty': 'Public Health'}), queryset, 'recent_records', 'recent-medical-records')
        self.assertEqual(list(section['page']), [newer])
