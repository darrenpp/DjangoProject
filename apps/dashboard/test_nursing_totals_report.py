from datetime import date
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from docx import Document
from openpyxl import load_workbook

from .models import NursingAnalyticsSnapshot, NursingLifecycleFact, GeneratedReportArtifact
from .nursing_totals_report import build_nursing_totals_payload, render_nursing_totals


class NursingTotalsReportTests(TestCase):
    def setUp(self):
        self.snapshot = NursingAnalyticsSnapshot.objects.create(
            source_file_name='nursing.xlsx', source_file_hash='a'*64,
            workbook_generated_on=date(2026,5,27), is_active=True)
        self.year = timezone.now().year
        self.add('rn','Registered Nurse','Full Licence')
        self.add('mw','Midwifery','Full Licence')
        self.add('atp1','Midwife','Authority to Practice',cycle_year=self.year-1)
        self.add('atp2','Midwife','Authority to Practice')
        self.add('excluded','Midwife','Authority to Practice',include_in_official_totals=False)
        self.add('provisional','Midwifery Graduand','Provisional Licence')
        self.user = get_user_model().objects.create_user(
            username='nc-totals',role='registrar',department='Nursing Council',
            role_approved=True,system_admin_approved=True)

    def add(self, record_id, cadre, stage, **kwargs):
        defaults={'cycle_year':self.year,'source_workbook':'ATP_Cleansed',
                  'source_sheet':'ATP test','person_group_key':'same-person'}
        defaults.update(kwargs)
        return NursingLifecycleFact.objects.create(snapshot=self.snapshot,record_id=record_id,
                                                    cadre=cadre,lifecycle_stage=stage,**defaults)

    def test_totals_keep_renewals_separate_and_exclude_inactive_and_flagged_rows(self):
        old=NursingAnalyticsSnapshot.objects.create(source_file_name='old.xlsx',source_file_hash='b'*64)
        NursingLifecycleFact.objects.create(snapshot=old,record_id='old',cadre='Midwife',lifecycle_stage='Authority to Practice')
        p=build_nursing_totals_payload()
        sections={s['title']:s for s in p['sections']}
        self.assertEqual(sections['Midwife ATP total — explanation and source']['rows'],
                         [[str(self.year-1),1],[str(self.year),1],['TOTAL',2]])
        self.assertEqual(sections['How the midwifery figures differ']['rows'][1][1],1)
        self.assertEqual(sections['Lifecycle totals']['rows'][-1][-1],5)
        self.assertIn(['Excluded by official-totals flag',1],sections['Identity and reconciliation checks']['rows'])
        # One matching group with multiple rows is not silently converted into a headcount.
        self.assertIn(['Distinct nonblank analytics matching groups',1],sections['Identity and reconciliation checks']['rows'])
        self.add('new','Midwife','Authority to Practice')
        updated=build_nursing_totals_payload()
        self.assertIn('Midwife ATP: 3 historical records',updated['intro'][1])

    def test_all_formats_contain_clarification_and_source(self):
        import fitz
        payload=build_nursing_totals_payload()
        for fmt in ('docx','pdf','xlsx'):
            content=render_nursing_totals(payload,fmt)
            if fmt=='docx':
                d=Document(BytesIO(content))
                text=' '.join(p.text for p in d.paragraphs)+' '.join(c.text for t in d.tables for row in t.rows for c in row.cells)
            elif fmt=='pdf':
                with fitz.open(stream=content,filetype='pdf') as pdf:
                    text=' '.join(page.get_text() for page in pdf)
            else:
                w=load_workbook(BytesIO(content),data_only=True)
                text=' '.join(str(c.value) for s in w for row in s for c in row)
            self.assertIn('ATP_Cleansed',text)
            self.assertIn('not a verified headcount',text)
            self.assertIn('nursing.xlsx',text)
            self.assertIn('2026-05-27',text)

    def test_downloads_are_archived_in_nursing_scope(self):
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            self.client.force_login(self.user)
            for fmt in ('pdf','docx','xlsx'):
                response=self.client.get(reverse('export_nursing_totals',args=[fmt]))
                self.assertEqual(response.status_code,200)
                self.assertIn('attachment;',response['Content-Disposition'])
                self.assertEqual(response['Cache-Control'],'private, no-store')
            self.assertEqual(GeneratedReportArtifact.objects.filter(scope='nursing',generated_by=self.user).count(),3)

    def test_access_and_missing_snapshot(self):
        url=reverse('export_nursing_totals',args=['pdf'])
        self.assertEqual(self.client.get(url).status_code,302)
        self.client.force_login(self.user)
        for changes in ({'department':'Medical Board'}, {'role_approved':False},
                        {'role':'nurse'}, {'role':'reviewer','operations_approved':False},
                        {'role':'reviewer','department':'Nursing Council Finance','operations_approved':True}):
            user=get_user_model().objects.get(pk=self.user.pk)
            for key,value in changes.items(): setattr(user,key,value)
            with patch('apps.dashboard.nursing_totals_report.build_nursing_totals_payload') as build:
                from django.test import RequestFactory
                from .nursing_totals_report import export_nursing_totals
                from django.http import Http404
                request=RequestFactory().get(url); request.user=user
                with self.assertRaises(Http404): export_nursing_totals(request,'pdf')
                build.assert_not_called()
        self.assertEqual(self.client.get(reverse('export_nursing_totals',args=['bad'])).status_code,404)
        self.snapshot.delete()
        response=self.client.get(url)
        self.assertEqual(response.status_code,409)
        self.assertContains(response,'No active Nursing Council dataset',status_code=409)
        self.assertFalse(GeneratedReportArtifact.objects.exists())

    def test_excel_source_text_cannot_become_formula(self):
        NursingLifecycleFact.objects.filter(record_id='atp1').update(source_sheet='=1+1')
        workbook=load_workbook(BytesIO(render_nursing_totals(build_nursing_totals_payload(),'xlsx')))
        cells=[c for s in workbook for row in s for c in row if c.value=='=1+1']
        self.assertTrue(cells)
        self.assertTrue(all(c.data_type=='s' for c in cells))

    def test_approved_reviewer_and_system_admin_can_export(self):
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            for name, attributes in (
                ('nc-approved-reviewer', {'role':'reviewer','department':'Nursing Council',
                 'role_approved':True,'system_admin_approved':True,'operations_approved':True}),
                ('nc-system-admin', {'role':'admin','is_superuser':True,'is_staff':True}),
            ):
                user=get_user_model().objects.create_user(username=name,**attributes)
                self.client.force_login(user)
                response=self.client.get(reverse('export_nursing_totals',args=['docx']))
                self.assertEqual(response.status_code,200)
                self.assertTrue(GeneratedReportArtifact.objects.filter(generated_by=user,scope='nursing').exists())
