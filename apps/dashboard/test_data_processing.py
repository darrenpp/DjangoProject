from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.http import Http404
from apps.dashboard.data_processing import data_processing_metrics, data_processing_visualization
from apps.workforce.models import DataImportBatch, NursingImportReviewRow
from apps.workforce.medical_models import MedicalImportReviewRow
from apps.workforce.models import ImportedWorkbookSheet
import json


class ProcessingVisualizationTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_user(username='flow-admin',role='admin')
        self.nurse=get_user_model().objects.create_user(username='flow-nursing',role='registrar',department='Nursing Council',role_approved=True,system_admin_approved=True)
        self.medical=get_user_model().objects.create_user(username='flow-medical',role='registrar',department='Medical Board',role_approved=True,system_admin_approved=True)
        self.applicant=get_user_model().objects.create_user(username='flow-applicant',role='nurse')
        nursing=DataImportBatch.objects.create(source_file_name='Nursing private file.xlsx',source_kind='nursing_midwifery_cohort',status='completed')
        NursingImportReviewRow.objects.create(batch=nursing,source_sheet='2026',source_row=1,cadre='Midwife',full_name='Private Nursing Name')
        medical=DataImportBatch.objects.create(source_file_name='Medical private file.xlsx',source_kind='medical_updated_review',status='completed')
        sheet=ImportedWorkbookSheet.objects.create(batch=medical,sheet_name='Medical')
        for number in range(2):
            MedicalImportReviewRow.objects.create(batch=medical,sheet=sheet,source_row=number+1,fingerprint=str(number),category='Health Extension Officer',full_name='Private Medical Name')
        self.factory=RequestFactory()

    def request(self,user,scope):
        request=self.factory.get('/dashboard/data-processing/metrics/',{'scope':scope});request.user=user
        return request

    def test_office_staff_cannot_switch_into_other_office(self):
        nursing=json.loads(data_processing_metrics(self.request(self.nurse,'medical')).content)
        medical=json.loads(data_processing_metrics(self.request(self.medical,'nursing')).content)
        self.assertEqual((nursing['scope'],nursing['source_rows']),('nursing',1))
        self.assertEqual((medical['scope'],medical['source_rows']),('medical',2))
        self.assertNotIn('Private',str(nursing))
        self.assertNotIn('Private',str(medical))

    def test_applicant_denied_and_anonymous_redirected(self):
        with self.assertRaises(Http404):data_processing_metrics(self.request(self.applicant,'nursing'))
        self.assertEqual(self.client.get('/dashboard/data-processing/metrics/').status_code,302)

    def test_admin_can_view_each_office_and_page_renders(self):
        for scope,total in [('nursing',1),('medical',2)]:
            request=self.request(self.admin,scope)
            self.assertEqual(json.loads(data_processing_metrics(request).content)['source_rows'],total)
            response=data_processing_visualization(request)
            self.assertContains(response,'Follow the data journey')
            self.assertContains(response,'processing-initial-metrics')
