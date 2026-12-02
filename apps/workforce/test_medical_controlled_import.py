from datetime import timedelta, timezone as dt_timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from django.test import TestCase, RequestFactory
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from openpyxl import Workbook
from apps.workforce.models import Application, MedicalBoardCase, MedicalImportReviewRow, MedicalImportPeriod, MedicalDoctor, PracticingLicenseRecord
from apps.workforce.services.medical_updated_import import parse_workbook, import_plan, parsed_date
from apps.workforce.services.medical_case_workflow import seed_configuration, act, GROUPS, reset_after_revision
from apps.dashboard import medical_import_review

class MedicalSourceTests(TestCase):
    def plan(self, root):
        path=Path(root)/'2. MBBS test.xlsx'
        book=Workbook(); sheet=book.active
        sheet.append(['NO','PN.#','NAME','ARCH#','DATE OF THE RECEIPT','AMOUNT'])
        sheet.append([1,'00123','Test Person','ARC-9','23/11/2026',100])
        sheet.append([1,'00123','Test Person','ARC-9','23/11/2026',100])
        book.save(path)
        return parse_workbook(path)
    def test_mapping_duplicates_and_idempotence_without_master_creation(self):
        with TemporaryDirectory() as root:
            plan=self.plan(root)
            self.assertEqual(plan['rows'],2)
            data=plan['sheets'][0]['rows'][0]['data']
            self.assertEqual(data['practitioner_number'],'00123')
            self.assertEqual(data['archive_reference'],'ARC-9')
            self.assertEqual(str(data['payment_date']),'2026-11-23')
            before=(MedicalDoctor.objects.count(),PracticingLicenseRecord.objects.count())
            batch,created=import_plan(plan)
            self.assertTrue(created)
            self.assertEqual(MedicalImportReviewRow.objects.filter(status='duplicate').count(),1)
            self.assertEqual(import_plan(plan),(batch,False))
            self.assertEqual(before,(MedicalDoctor.objects.count(),PracticingLicenseRecord.objects.count()))
    def test_dates_do_not_guess_two_digit_year(self):
        self.assertIsNone(parsed_date('1/2/26'))
        self.assertIsNone(parsed_date('2026'))
    def test_nursing_cannot_view_medical_sources(self):
        user=get_user_model().objects.create_user(username='nursing',role='registrar',department='Nursing Council')
        request=RequestFactory().get('/');request.user=user
        with self.assertRaises(Http404):medical_import_review.index(request)
    def test_medical_review_templates_render(self):
        with TemporaryDirectory() as root:
            batch,_=import_plan(self.plan(root))
            user=get_user_model().objects.create_user(username='admin',role='admin',is_superuser=True)
            request=RequestFactory().get('/');request.user=user
            self.assertEqual(medical_import_review.index(request).status_code,200)
            self.assertEqual(medical_import_review.detail(request,batch.medical_review_rows.first().pk).status_code,200)
    def test_accepted_source_remains_under_independent_verification(self):
        from apps.workforce.models import MissingDataReview
        from apps.dashboard.medical_import_review import FIELDS
        with TemporaryDirectory() as root:
            batch,_=import_plan(self.plan(root))
            row=batch.medical_review_rows.filter(status='under_review').first()
            user=get_user_model().objects.create_user(username='operator',role='admin',is_superuser=True)
            data={key:getattr(row,key) if getattr(row,key) is not None else '' for key in FIELDS}
            data.update(reference='Verified source workbook only',action='accept')
            request=RequestFactory().post('/',data);request.user=user
            self.assertEqual(medical_import_review.detail(request,row.pk).status_code,302)
            row.refresh_from_db()
            self.assertEqual(row.status,'accepted')
            self.assertEqual(row.imported_record.record_type,'workforce_listing')
            self.assertTrue(MissingDataReview.objects.filter(object_id=row.imported_record_id,status='under_review').exists())
            self.assertEqual(MedicalDoctor.objects.count(),0)

class MedicalCaseTests(TestCase):
    def setUp(self):
        seed_configuration()
        self.user=get_user_model().objects.create_user(username='admin',role='admin',is_superuser=True)
        self.app=Application.objects.create(form_code='CHW1',status='pending')
        self.case=MedicalBoardCase.objects.get(application=self.app)
    def run_action(self,action,**data):
        self.case.refresh_from_db()
        return act(self.case,self.user,action,{'version':self.case.updated_at.isoformat(),**data})
    def test_requires_exact_operational_group(self):
        with self.assertRaises(PermissionDenied):self.run_action('intake')
        self.case.refresh_from_db();self.assertEqual(self.case.state,'submitted')
    def test_equivalent_timezone_version_and_stale_version(self):
        self.user.groups.add(__import__('django.contrib.auth.models',fromlist=['Group']).Group.objects.get(name=GROUPS['intake']))
        version=self.case.updated_at.astimezone(dt_timezone(timedelta(hours=10))).isoformat()
        act(self.case,self.user,'intake',{'version':version})
        with self.assertRaises(ValidationError):act(self.case,self.user,'intake',{'version':version})
    def test_cannot_skip_evidence_or_fee(self):
        self.case.state='fee_documents';self.case.save()
        with self.assertRaises(ValidationError):self.run_action('send_to_registrar')
    def test_draft_policy_blocks_decision(self):
        self.case.state='board_decision';self.case.evidence={x:{'status':'accepted'} for x in ['identity','school_confirmation','training_completion']}
        self.case.fee_verification={'receipt':'x','fee_schedule_reference':''};self.case.save()
        with self.assertRaises(ValidationError):self.run_action('decide',outcome='approved',reason='x',reference='x',method='x')
        self.app.refresh_from_db();self.assertEqual(self.app.status,'pending')
    def test_revision_resets_checks(self):
        self.case.state='registrar_vetting';self.case.evidence={'identity':{'status':'accepted'}};self.case.fee_verification={'receipt':'x'};self.case.save()
        reset_after_revision(self.app,self.user)
        self.case.refresh_from_db();self.assertEqual(self.case.evidence,{});self.assertEqual(self.case.fee_verification,{})
    def test_case_templates_render(self):
        from apps.workforce.medical_case_views import queue,detail
        request=RequestFactory().get('/');request.user=self.user
        self.assertEqual(queue(request).status_code,200)
        self.assertEqual(detail(request,self.case.pk).status_code,200)

