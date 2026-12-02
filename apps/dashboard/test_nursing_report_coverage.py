from io import BytesIO
from django.test import TestCase
from openpyxl import load_workbook
from apps.dashboard.nursing_report_coverage import build_nursing_source_coverage
from apps.dashboard.reports import build_monthly_analytics_payload, build_monthly_analytics_excel, build_monthly_analytics_pdf, build_yearly_analytics_pdf
from apps.workforce.models import DataImportBatch, NursingImportReviewRow, PracticingLicenseRecord


class NursingReportCoverageTests(TestCase):
    def setUp(self):
        nursing = DataImportBatch.objects.create(source_file_name='nursing.xlsx', source_kind='nursing_midwifery_cohort', status='completed')
        medical = DataImportBatch.objects.create(source_file_name='medical.xlsx', source_kind='medical_board_workbook', status='completed')
        NursingImportReviewRow.objects.create(batch=nursing, source_sheet='2026', source_row=1, cadre='Midwife', full_name='Nursing Example')
        NursingImportReviewRow.objects.create(batch=nursing, source_sheet='2026', source_row=2, cadre='Registered Nurse', status='duplicate_skipped')
        NursingImportReviewRow.objects.create(batch=medical, source_sheet='2026', source_row=1, cadre='Health Extension Officer', full_name='Medical Secret')
        PracticingLicenseRecord.objects.create(batch=medical, record_type='workforce_listing', target_model='midwife', source_sheet_name='Wrong label', source_row=1, full_name='Medical Secret')

    def test_nursing_coverage_excludes_medical_sources(self):
        coverage = build_nursing_source_coverage()
        self.assertEqual((coverage['total'], coverage['under_review'], coverage['duplicates']), (2, 1, 1))
        self.assertEqual({r['category'] for r in coverage['rows']}, {'Midwife', 'Registered Nurse'})
        payload = build_monthly_analytics_payload('nursing')['nursing']
        self.assertEqual(payload['total_records'], 0)
        self.assertNotIn('medical_source_coverage', payload)
        self.assertEqual(payload['nursing_source_coverage']['total'], 2)

    def test_nursing_workbook_has_own_coverage_and_no_medical_data(self):
        workbook = load_workbook(BytesIO(build_monthly_analytics_excel('nursing')), read_only=True)
        self.assertIn('Nursing Source Coverage', workbook.sheetnames)
        self.assertNotIn('Medical Source Cadres', workbook.sheetnames)
        values = str([list(sheet.values) for sheet in workbook])
        self.assertNotIn('Medical Secret', values)
        self.assertNotIn('Health Extension Officer', values)
        workbook.close()
        for builder in [build_monthly_analytics_pdf, build_yearly_analytics_pdf]:
            self.assertTrue(builder('nursing').startswith(b'%PDF'))
