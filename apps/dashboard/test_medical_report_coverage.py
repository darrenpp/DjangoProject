from io import BytesIO
from django.test import TestCase
from django.utils import timezone
from openpyxl import load_workbook
from apps.dashboard.medical_report_coverage import build_medical_source_coverage
from apps.dashboard.reports import build_monthly_analytics_payload, build_monthly_analytics_excel, build_yearly_analytics_excel, build_monthly_analytics_pdf, build_yearly_analytics_pdf
from apps.workforce.models import DataImportBatch, ImportedWorkbookSheet
from apps.workforce.medical_models import MedicalImportReviewRow


class MedicalCadreCoverageTests(TestCase):
    def setUp(self):
        batch = DataImportBatch.objects.create(source_file_name='HEO-EHO.xlsx', source_kind='medical_updated_review', status='completed', completed_at=timezone.now())
        sheet = ImportedWorkbookSheet.objects.create(batch=batch, sheet_name='HEO')
        for index, (category, status) in enumerate([('Health Extension Officer', 'under_review'), ('Environmental Health Officer', 'under_review'), ('Environmental Health Officer', 'duplicate'), ('ENVIRONMENTAL HEALTH OFFICER', 'accepted'), ('Dental Therapist', 'rejected')], 1):
            MedicalImportReviewRow.objects.create(batch=batch, sheet=sheet, source_row=index, fingerprint=str(index), category=category, status=status)
        incomplete = DataImportBatch.objects.create(source_file_name='not-complete.xlsx', status='running')
        other_sheet = ImportedWorkbookSheet.objects.create(batch=incomplete, sheet_name='HEO')
        MedicalImportReviewRow.objects.create(batch=incomplete, sheet=other_sheet, source_row=1, fingerprint='incomplete', category='Health Extension Officer')

    def test_all_cadres_statuses_and_pha_exclusions_without_inflating_people(self):
        coverage = build_medical_source_coverage()
        self.assertEqual(coverage['total'], 5)
        eho = next(r for r in coverage['rows'] if r['category'].casefold() == 'environmental health officer')
        self.assertEqual((eho['total'], eho['under_review'], eho['accepted'], eho['duplicate'], eho['pha_unassigned']), (3, 1, 1, 1, 2))
        data = build_monthly_analytics_payload('medical')['medical']
        self.assertEqual(data['current_registry_total'], 0)
        self.assertEqual(data['total_records'], 0)
        self.assertEqual(data['medical_source_coverage']['total'], 5)
        self.assertNotIn('medical_source_coverage', build_monthly_analytics_payload('nursing')['nursing'])

    def test_monthly_and_yearly_exports_include_all_source_cadres(self):
        for builder in [build_monthly_analytics_excel, build_yearly_analytics_excel]:
            workbook = load_workbook(BytesIO(builder('medical')), read_only=True)
            values = list(workbook['Medical Source Cadres'].values)
            labels = [row[0] for row in values]
            self.assertIn('Health Extension Officer', labels)
            self.assertIn('Environmental Health Officer', labels)
            self.assertIn('Dental Therapist', labels)
            workbook.close()
        for builder in [build_monthly_analytics_pdf, build_yearly_analytics_pdf]:
            content = builder('medical')
            self.assertTrue(content.startswith(b'%PDF'))
