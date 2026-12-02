import io
import json
from datetime import date,timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.core import signing
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.http import Http404
from django.test import TestCase,RequestFactory,Client,override_settings
from django.utils import timezone
from apps.workforce.models import DataImportBatch,PracticingLicenseRecord,AuditLog
from .models import NursingAnalyticsSnapshot,NursingLifecycleFact
from .cleansing_models import CleansingRun,CleansingProposal,CleansingChange,CleansingRelationship,CleansingDocument
from .cleansing_agents import checks,proposal,analyze_run
from .cleansing_sources import digest,get_record
from .cleansing_review import decide,reverse
from . import cleansing_views as views
from . import cleansing_local


class CleansingWorkbenchTests(TestCase):
    def setUp(self):
        self.nc=get_user_model().objects.create_user(username='clean-nc',role='registrar',department='Nursing Council',role_approved=True,system_admin_approved=True)
        self.mb=get_user_model().objects.create_user(username='clean-mb',role='registrar',department='Medical Board',role_approved=True,system_admin_approved=True)
        self.batch=DataImportBatch.objects.create(source_file_name='Original.xlsx',source_kind='ndata_workbook',status='completed')
        self.row=PracticingLicenseRecord.objects.create(batch=self.batch,record_type='workforce_listing',target_model='nursingprofessional',source_sheet_name='Nurses',source_row=1,full_name='Synthetic Person',registration_no='REG001',gender='F',province='NCD',raw_payload={'cells':[{'header':'Gender','value':'F','column':3}]})
        self.run=CleansingRun.objects.create(scope='nursing',status='running',requested_by=self.nc,dataset='activity')
        self.factory=RequestFactory()
    def request(self,user,data=None,post=False):
        request=self.factory.post('/',data or {}) if post else self.factory.get('/',data or {})
        request.user=user;return request
    def correction(self):
        items,_=checks(self.run,self.row,'activity')
        item=next(p for p in items if p.action=='correction');item.save();return item

    def test_scan_only_proposes_and_preserves_original(self):
        initial=digest(self.row,'activity');analyze_run(self.run)
        self.row.refresh_from_db();self.assertEqual(digest(self.row,'activity'),initial)
        self.assertTrue(CleansingProposal.objects.filter(agent='standardizer').exists())
        self.assertEqual(CleansingChange.objects.count(),0)

    def test_correction_requires_officer_confirmation_and_reference(self):
        item=self.correction()
        with self.assertRaises(ValidationError):decide(item.pk,self.nc,'accept','')
        with self.assertRaises(ValidationError):decide(item.pk,self.nc,'accept','Checked',False)
        self.row.refresh_from_db();self.assertEqual(self.row.gender,'F')

    def test_apply_and_reverse_are_audited_and_source_cells_preserved(self):
        item=self.correction();raw=self.row.raw_payload
        decide(item.pk,self.nc,'accept','Checked source row',True)
        self.row.refresh_from_db();self.assertEqual(self.row.gender,'Female');self.assertEqual(self.row.province,'National Capital District');self.assertEqual(self.row.raw_payload,raw)
        reverse(item.pk,self.nc,'Corrected source interpretation')
        self.row.refresh_from_db();self.assertEqual(self.row.gender,'F');self.assertEqual(self.row.province,'NCD')
        self.assertTrue(AuditLog.objects.filter(action='cleansing_reversed').exists())

    def test_stale_proposal_never_overwrites_newer_edit(self):
        item=self.correction();PracticingLicenseRecord.objects.filter(pk=self.row.pk).update(gender='Male')
        decided=decide(item.pk,self.nc,'accept','Checked',True)
        self.assertEqual(decided.status,'stale');self.row.refresh_from_db();self.assertEqual(self.row.gender,'Male')

    def test_reversal_blocked_after_intervening_change(self):
        item=self.correction();decide(item.pk,self.nc,'accept','Checked',True)
        PracticingLicenseRecord.objects.filter(pk=self.row.pk).update(province='Morobe Province')
        with self.assertRaises(ValidationError):reverse(item.pk,self.nc,'Undo')

    def test_legal_and_identifier_fields_cannot_be_changed(self):
        for field in ['record_type','registration_no','full_name','target_model']:
            item=proposal(self.run,self.row,'activity','standardizer','correction','Bad patch',patch={field:'changed'});item.save()
            with self.assertRaises(ValidationError):decide(item.pk,self.nc,'accept','Checked',True)

    def test_cross_office_read_and_write_are_blocked(self):
        item=self.correction()
        with self.assertRaises(PermissionDenied):decide(item.pk,self.mb,'accept','Checked',True)
        with self.assertRaises(Http404):views.detail(self.request(self.mb),item.pk)
        with self.assertRaises(Http404):get_record('medical','activity',self.row.pk)

    def test_read_only_staff_cannot_scan_or_decide(self):
        user=get_user_model().objects.create_user(username='observer',role='reviewer',department='Nursing Council')
        with self.assertRaises(PermissionDenied):views.start(self.request(user,{'dataset':'all'},True))
        with self.assertRaises(PermissionDenied):decide(self.correction().pk,user,'accept','Checked',True)

    def test_model_advisory_cannot_be_accepted_as_correction(self):
        item=proposal(self.run,self.row,'activity','model','issue','Untrusted model advice');item.save()
        with self.assertRaises(ValidationError):decide(item.pk,self.nc,'accept','Checked',True)

    def test_missing_gender_is_not_inferred_from_name(self):
        self.row.gender='';self.row.raw_payload={}
        items,findings=checks(self.run,self.row,'activity')
        self.assertIn('gender_not_captured',findings)
        self.assertFalse(any('gender' in p.proposed for p in items))

    def test_retained_source_cell_can_propose_missing_value(self):
        self.row.gender=''
        items,_=checks(self.run,self.row,'activity')
        self.assertTrue(any(p.agent=='evidence' and p.proposed.get('gender')=='Female' for p in items))

    def test_conflicting_source_cells_are_not_filled(self):
        self.row.gender='';self.row.raw_payload={'cells':[{'header':'Gender','value':'F'},{'header':'Gender','value':'M'}]}
        items,_=checks(self.run,self.row,'activity')
        self.assertFalse(any(p.agent=='evidence' and 'gender' in p.proposed for p in items))

    def test_birth_dates_before_2000_are_not_automatically_invalid(self):
        self.row.date_of_birth=date(1980,1,1)
        _,findings=checks(self.run,self.row,'activity')
        self.assertNotIn('birth_date_before_1900',findings);self.assertNotIn('birth_date_in_future',findings)

    def test_candidate_relationship_never_merges_or_deletes(self):
        other=PracticingLicenseRecord.objects.create(batch=self.batch,record_type='practicing_license',target_model='nursingprofessional',source_sheet_name='Nurses',source_row=2,full_name=self.row.full_name,registration_no='REG001',record_year=2025)
        analyze_run(self.run)
        item=CleansingProposal.objects.filter(action='identity',severity='review').first();self.assertIsNotNone(item)
        decide(item.pk,self.nc,'accept','Independent file comparison',True)
        self.assertEqual(PracticingLicenseRecord.objects.count(),2);self.assertEqual(CleansingRelationship.objects.count(),1)

    def test_conflicting_dob_blocks_identity_confirmation(self):
        self.row.date_of_birth=date(1980,1,1);self.row.save()
        other=PracticingLicenseRecord.objects.create(batch=self.batch,record_type='workforce_listing',target_model='nursingprofessional',source_sheet_name='Nurses',source_row=2,full_name=self.row.full_name,registration_no='REG001',date_of_birth=date(1990,1,1))
        analyze_run(self.run);item=CleansingProposal.objects.filter(action='identity',severity='conflict').first()
        self.assertIsNotNone(item)
        with self.assertRaises(ValidationError):decide(item.pk,self.nc,'accept','Checked',True)

    def test_repeat_scan_is_idempotent_for_same_source(self):
        analyze_run(self.run);before=CleansingProposal.objects.count();analyze_run(self.run)
        self.assertEqual(CleansingProposal.objects.count(),before)

    def test_same_workbook_versions_are_link_candidates_only(self):
        for i in range(2):NursingAnalyticsSnapshot.objects.create(source_file_name=f'Version {i}',source_file_hash='same-source')
        self.run.dataset='versions';analyze_run(self.run)
        self.assertEqual(CleansingProposal.objects.filter(action='source_version').count(),1)
        self.assertEqual(NursingAnalyticsSnapshot.objects.count(),2)

    def test_lifecycle_correction_refreshes_legacy_groups(self):
        snapshot=NursingAnalyticsSnapshot.objects.create(source_file_name='Lifecycle',source_file_hash='one',is_active=True)
        fact=NursingLifecycleFact.objects.create(snapshot=snapshot,record_id='one',lifecycle_stage='Authority to Practice',sex='F',province='NCD',cadre='Nurse')
        items,_=checks(self.run,fact,'lifecycle');item=next(p for p in items if p.action=='correction');item.save()
        decide(item.pk,self.nc,'accept','Checked source',True)
        fact.refresh_from_db();self.assertEqual(fact.sex,'Female')
        self.assertEqual(snapshot.province_year_metrics.get().province,'National Capital District')

    def test_rejected_issues_do_not_count_as_resolved(self):
        item=proposal(self.run,self.row,'activity','profiler','issue','Missing data',findings=['birth_date_not_captured']);item.save()
        decide(item.pk,self.nc,'reject','Not applicable')
        self.assertEqual(views.stats('nursing')['resolved_after_recheck'],0)

    def test_recheck_requires_real_resolution(self):
        item=proposal(self.run,self.row,'activity','profiler','issue','Missing DOB',findings=['birth_date_not_captured']);item.save()
        response=views.decision(self.request(self.nc,{'action':'recheck','reference':'Check'},True),item.pk);self.assertEqual(response.status_code,400)
        PracticingLicenseRecord.objects.filter(pk=self.row.pk).update(date_of_birth=date(1980,1,1))
        response=views.decision(self.request(self.nc,{'action':'recheck','reference':'Source supplied'},True),item.pk);self.assertEqual(response.status_code,302)
        self.assertEqual(views.stats('nursing')['resolved_after_recheck'],1)

    def test_workbench_and_detail_templates_and_private_cache(self):
        item=self.correction()
        response=views.workbench(self.request(self.nc));self.assertContains(response,'Local AI Cleansing Workbench');self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual(views.detail(self.request(self.nc),item.pk).status_code,200)

    def test_anon_redirected_and_writes_require_csrf(self):
        self.assertEqual(self.client.get('/dashboard/cleansing/').status_code,302)
        client=Client(enforce_csrf_checks=True);client.force_login(self.nc)
        response=client.post('/dashboard/cleansing/start/',{'dataset':'all'},HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code,403,dict(response.headers))

    @override_settings(CLEANSING_OLLAMA_URL='https://example.com')
    def test_non_loopback_model_is_rejected_without_network(self):
        with patch('apps.dashboard.cleansing_local.build_opener') as opener:
            with self.assertRaises(ValueError):cleansing_local.local_request('/api/tags')
            opener.assert_not_called()

    @override_settings(CLEANSING_LOCAL_AI_ENABLED=True)
    def test_model_receives_codes_only_and_has_no_write_contract(self):
        def respond(path,payload=None):
            if payload is None:return {'models':[{'name':'qwen2.5:0.5b'}]}
            self.assertEqual(path,'/api/chat');self.assertNotIn('Synthetic Person',str(payload))
            self.assertEqual(set(payload['format']['properties']),{'summary'})
            return {'message':{'content':'{"summary":"Ask the officer to verify the original birth date."}'}}
        with patch('apps.dashboard.cleansing_local.local_request',side_effect=respond):
            text,model=cleansing_local.summarize(['birth_date_not_captured'])
            self.assertIn('verify',text)

    def test_uploaded_document_private_download_and_literal_correction(self):
        from reportlab.pdfgen.canvas import Canvas
        buffer=io.BytesIO();canvas=Canvas(buffer);canvas.drawString(20,750,'Date of birth: 1980-01-01');canvas.save()
        item=self.correction()
        with TemporaryDirectory() as root,override_settings(PRIVATE_COLLECTION_ROOT=root):
            file=SimpleUploadedFile('source.pdf',buffer.getvalue(),content_type='application/pdf')
            response=views.upload(self.request(self.nc,{'file':file},True),item.pk);self.assertEqual(response.status_code,302)
            doc=CleansingDocument.objects.get();self.assertIn('1980-01-01',doc.pages[0]['text'])
            with self.assertRaises(ValueError):_ = doc.file.url
            with self.assertRaises(Http404):views.download(self.request(self.mb),doc.pk)
            response=views.evidenced_correction(self.request(self.nc,{'document':doc.pk,'field':'date_of_birth','value':'1980-01-01','page':'1'},True),item.pk)
            self.assertEqual(response.status_code,302)
            self.row.refresh_from_db();self.assertIsNone(self.row.date_of_birth)
            response=views.evidenced_correction(self.request(self.nc,{'document':doc.pk,'field':'date_of_birth','value':'1990-01-01','page':'1'},True),item.pk)
            self.assertEqual(response.status_code,400)

    def test_group_review_requires_displayed_ids_and_confirmation(self):
        item=self.correction()
        response=views.group_review(self.request(self.nc),item.pk);self.assertEqual(response.status_code,200)
        response=views.group_review(self.request(self.nc,{'proposal_ids':str(item.pk),'reference':'Batch check'},True),item.pk)
        self.assertEqual(response.status_code,400)
        token=signing.dumps({'ids':[item.pk],'user':self.nc.pk,'scope':'nursing','example':item.pk},salt='cleansing-group')
        response=views.group_review(self.request(self.nc,{'proposal_ids':str(item.pk),'reference':'Batch check','confirmed':'on','selection':token},True),item.pk)
        self.assertEqual(response.status_code,302)
        self.row.refresh_from_db();self.assertEqual(self.row.gender,'Female')

    def test_group_review_excludes_other_office_and_other_rule(self):
        item=self.correction()
        bad=proposal(self.run,self.row,'activity','standardizer','correction','Other mapping',patch={'gender':'Male'});bad.save()
        token=signing.dumps({'ids':[item.pk,bad.pk],'user':self.nc.pk,'scope':'nursing','example':item.pk},salt='cleansing-group')
        response=views.group_review(self.request(self.nc,{'proposal_ids':str(item.pk)+','+str(bad.pk),'reference':'Batch check','confirmed':'on','selection':token},True),item.pk)
        self.assertEqual(response.status_code,400);self.assertEqual(CleansingChange.objects.count(),0)
        with self.assertRaises(Http404):views.group_review(self.request(self.mb),item.pk)

    def test_version_agent_finds_identical_rows_when_workbook_metadata_changes(self):
        for i in range(2):
            version=NursingAnalyticsSnapshot.objects.create(source_file_name=f'Version {i}',source_file_hash=f'different-hash-{i}')
            NursingLifecycleFact.objects.create(snapshot=version,record_id='shared',lifecycle_stage='Authority to Practice',cycle_year=2025,full_name='Synthetic Person')
        self.run.dataset='versions';analyze_run(self.run)
        self.assertEqual(CleansingProposal.objects.filter(action='source_version').count(),1)

    def test_version_agent_does_not_equate_different_legal_status_fields(self):
        for i in range(2):
            version=NursingAnalyticsSnapshot.objects.create(source_file_name=f'Version {i}',source_file_hash=f'different-hash-{i}')
            NursingLifecycleFact.objects.create(snapshot=version,record_id='shared',lifecycle_stage='Authority to Practice',cycle_year=2025,full_name='Synthetic Person',licence_status='approved' if i==0 else 'pending')
        self.run.dataset='versions';analyze_run(self.run)
        self.assertEqual(CleansingProposal.objects.filter(action='source_version').count(),0)

    def test_version_link_rechecks_current_fact_content(self):
        facts=[]
        for i in range(2):
            version=NursingAnalyticsSnapshot.objects.create(source_file_name=f'Version {i}',source_file_hash=f'hash-{i}')
            facts.append(NursingLifecycleFact.objects.create(snapshot=version,record_id='shared',lifecycle_stage='Authority to Practice',cycle_year=2025,full_name='Synthetic Person'))
        self.run.dataset='versions';analyze_run(self.run)
        item=CleansingProposal.objects.get(action='source_version')
        NursingLifecycleFact.objects.filter(pk=facts[0].pk).update(licence_status='Changed after scan')
        result=decide(item.pk,self.nc,'accept','Checked',True)
        self.assertEqual(result.status,'stale');self.assertEqual(CleansingRelationship.objects.count(),0)

    def test_archive_labels_can_be_corrected_without_changing_archive_status(self):
        from .models import RegistryArchiveRecord
        obj=RegistryArchiveRecord.objects.create(archive_key='example',scope='nursing',source_model='NursingProfessional',source_label='Synthetic archive record',registration_no='REG001',province='NCD',archive_reason='manual_review',archive_status='review_required')
        items,findings=checks(self.run,obj,'archive')
        self.assertNotIn('birth_date_not_captured',findings)
        item=next(p for p in items if p.action=='correction');item.save()
        decide(item.pk,self.nc,'accept','Approved province alias',True)
        obj.refresh_from_db();self.assertEqual(obj.province,'National Capital District');self.assertEqual(obj.archive_status,'review_required')

    def test_group_ids_cannot_be_added_to_a_signed_selection(self):
        item=self.correction()
        token=signing.dumps({'ids':[item.pk],'user':self.nc.pk,'scope':'nursing','example':item.pk},salt='cleansing-group')
        response=views.group_review(self.request(self.nc,{'proposal_ids':str(item.pk)+',99999','reference':'Checked','confirmed':'on','selection':token},True),item.pk)
        self.assertEqual(response.status_code,400);self.assertEqual(CleansingChange.objects.count(),0)
