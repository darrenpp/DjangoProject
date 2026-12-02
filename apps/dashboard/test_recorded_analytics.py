import io
import json
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import RequestFactory, TestCase
from django.utils import timezone
from apps.workforce.models import DataImportBatch, PracticingLicenseRecord, NursingProfessional, NursingScreeningCase
from .models import NursingAnalyticsSnapshot, NursingLifecycleFact, RegistryArchiveRecord
from .analytics_service import build, snapshot
from .analytics_views import drill, export


class RecordedAnalyticsTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='recorded-nc',role='registrar',department='Nursing Council',role_approved=True,system_admin_approved=True)
        self.medical=get_user_model().objects.create_user(username='recorded-mb',role='registrar',department='Medical Board',role_approved=True,system_admin_approved=True)
        self.old=NursingAnalyticsSnapshot.objects.create(source_file_name='Older version.xlsx',source_file_hash='old',is_active=False)
        self.latest=NursingAnalyticsSnapshot.objects.create(source_file_name='Latest version.xlsx',source_file_hash='new',is_active=True)
        for version in [self.old,self.latest]:
            for i,(stage,sex,year) in enumerate([('Authority to Practice','F',2025),('Authority to Practice','M',2026),('Full Licence','F',2026)]):
                NursingLifecycleFact.objects.create(snapshot=version,record_id=str(i),lifecycle_stage=stage,sex=sex,cycle_year=year,full_name='Private lifecycle name',province='Morobe',include_in_official_totals=i!=2)
        NursingProfessional.objects.create(first_name='Only',last_name='Live entry')
        batch=DataImportBatch.objects.create(source_file_name='History.xlsx',source_kind='ndata_workbook',status='completed')
        for i in range(4):
            PracticingLicenseRecord.objects.create(batch=batch,source_sheet_name='Sheet',source_row=i,record_type='practicing_license',target_model='nursingprofessional',full_name='Private imported name',gender='F' if i<3 else 'M',record_year=2026)
        RegistryArchiveRecord.objects.create(archive_key='nc',scope='nursing',source_model='NursingProfessional',source_label='Private NC archive',archive_reason='manual_review')
        RegistryArchiveRecord.objects.create(archive_key='mb',scope='medical',source_model='MedicalDoctor',source_label='Private MB archive',archive_reason='manual_review')
        NursingScreeningCase.objects.create(case_key='screening',full_name='Private screening name')
        self.factory=RequestFactory()

    def request(self,user,params):
        request=self.factory.get('/dashboard/analytics/',params);request.user=user;return request

    def test_default_counts_latest_version_without_doubling(self):
        payload=build('nursing',{})
        self.assertEqual(payload['metrics']['registry_entries'],1)
        data=payload['recorded_data']
        self.assertEqual(data['metrics']['operational_rows'],4)
        self.assertEqual(data['metrics']['lifecycle_rows'],3)
        self.assertEqual(data['metrics']['lifecycle_atp_rows'],2)
        self.assertEqual(data['metrics']['lifecycle_full_rows'],1)
        self.assertEqual(data['metrics']['archived_rows'],1)
        self.assertEqual(data['metrics']['screening_rows'],1)
        self.assertEqual(len(data['versions']),2)
        self.assertFalse(data['all_versions'])

    def test_all_versions_is_explicit_and_older_version_selectable(self):
        all_data=build('nursing',{'lifecycle_snapshot':'all'})['recorded_data']
        self.assertEqual(all_data['metrics']['lifecycle_rows'],6);self.assertTrue(all_data['all_versions'])
        selected=build('nursing',{'lifecycle_snapshot':str(self.old.pk)})['recorded_data']
        self.assertEqual(selected['selected_snapshot']['id'],self.old.pk)
        self.assertEqual(selected['metrics']['lifecycle_rows'],3)

    def test_lifecycle_gender_counts_all_source_rows_including_held(self):
        layer=build('nursing',{})['recorded_data']['layers']['lifecycle']
        self.assertEqual(sum(row['value'] for row in layer['gender']),3)
        self.assertEqual({row['label']:row['value'] for row in layer['gender']},{'Female':2,'Male':1})

    def test_stage_selection_filters_gender_and_year_together(self):
        filters={'recorded_layer':'lifecycle','recorded_stage':'Authority to Practice'}
        payload=build('nursing',filters)
        selected=payload['recorded_data']['layers']['lifecycle']
        self.assertEqual(selected['total'],2)
        self.assertEqual(sum(row['value'] for row in selected['gender']),2)
        self.assertEqual(payload['recorded_data']['layers']['operational']['total'],4)
        response=drill(self.request(self.user,{'dataset':'lifecycle',**filters}))
        self.assertContains(response,'2 records match')

    def test_operational_demographics_do_not_use_small_live_registry(self):
        payload=build('nursing',{})
        series=payload['recorded_data']['layers']['operational']['gender']
        self.assertEqual(sum(row['value'] for row in series),4)
        self.assertEqual(payload['metrics']['registry_entries'],1)

    def test_year_filter_applies_to_each_recorded_dataset(self):
        data=build('nursing',{'year':'2026'})['recorded_data']
        self.assertEqual(data['metrics']['lifecycle_rows'],2)
        self.assertEqual(data['metrics']['operational_rows'],4)

    def test_snapshot_pins_latest_lifecycle_version(self):
        payload=build('nursing',{})
        obj=snapshot(self.user,'nursing','Pinned',payload)
        self.assertEqual(obj.payload['filters']['lifecycle_snapshot'],str(self.latest.pk))
        self.assertEqual(payload['filters']['lifecycle_snapshot'],'latest')
        self.latest.is_active=False;self.latest.save()
        self.old.is_active=True;self.old.save()
        obj.refresh_from_db()
        self.assertEqual(obj.payload['recorded_data']['selected_snapshot']['id'],self.latest.pk)

    def test_medical_cannot_query_nursing_facts_or_screening(self):
        for name in ['lifecycle','screening','index']:
            with self.assertRaises(Http404):drill(self.request(self.medical,{'dataset':name,'scope':'medical'}))
        data=build('medical',{})['recorded_data']
        self.assertNotIn('lifecycle',data['layers'])
        self.assertEqual(data['versions'],[])

    def test_archive_drill_is_office_scoped(self):
        response=drill(self.request(self.user,{'dataset':'archive'}))
        self.assertContains(response,'Private NC archive');self.assertNotContains(response,'Private MB archive')

    def test_aggregates_do_not_contain_person_names_and_export_contains_inventory(self):
        payload=build('nursing',{})
        self.assertNotIn('Private lifecycle name',json.dumps(payload))
        self.assertNotIn('Private imported name',json.dumps(payload))
        response=export(self.request(self.user,{}),'csv')
        self.assertIn(b'Lifecycle workbook observations',response.content)
        self.assertIn(b'Recorded layer',response.content)

    def test_unknown_version_rejected(self):
        with self.assertRaises(ValidationError):build('nursing',{'lifecycle_snapshot':'999999'})
