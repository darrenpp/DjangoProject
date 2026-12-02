from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.dashboard.models import Receipt
from apps.workforce.models import (
    Application, AuditLog, DataImportBatch, NursingImportReviewRow, NursingProfessional,
    NursingScreeningCase, NursingScreeningDocument, NursingScreeningPayment, PracticingLicenseRecord,
)
from apps.workforce.services.nursing_screening import (
    accept_case, core_issues, matching_candidates, merge_payment, parse_date, parse_workbook,
    payment_issues, receipt_key, stage_workbook, verify_payment,
)


REPORT_DATE = date(2026, 9, 30)


def workbook_bytes(*, comment='Full license recommended', approved_only=False):
    wb = Workbook()
    screening = wb.active
    screening.title = 'September 2026'
    approved = wb.create_sheet('Approved list Sept 2026 ')
    rows = [
        [1, 'Example Nurse', 'PNG', 'Example Hospital', 'Yes', 'Yes', 'Yes', 'Yes', 120, comment,
         'Example School', 2024, 'Diploma in General Nursing', 7001, 'NCD', 'Female', '01.02.2000', '70000000',
         'example@example.com', 'R100', datetime(2026, 8, 1), 'R100', '01.08.2026'],
        [2, 'Another Nurse', 'PNG', 'Another Hospital', 'Yes', 'Yes', 'Yes', 'Yes', 50, 'Readdress proper letter',
         'Another School', 2025, 'Diploma in General Nursing', 7002, 'Central', 'Male', '03.04.2001', '71111111',
         'another@example.com', 'BSP Deposit', '02.08.2026', None, None],
    ]
    for s in [screening, approved]:
        s.append(['Meeting details'])
        s.append(['NO', "APPLICANT'S FULL NAME"])
    for row in rows:
        screening.append(row)
    screening.append([None, 'Total', None, None, 2])
    screening.append(['NO', "APPLICANT'S FULL NAME"])
    approved.append(rows[0])
    if approved_only:
        approved.append([3, 'Unmatched Applicant', 'PNG'] + [None]*10 + [999])
    stream = BytesIO()
    wb.save(stream)
    return stream.getvalue()


class NursingScreeningTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(PRIVATE_COLLECTION_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.staff = get_user_model().objects.create_user(username='nc_screening', role='registrar',
            department='Nursing Council', role_approved=True, system_admin_approved=True)
        self.client.force_login(self.staff)
        self.content = workbook_bytes()

    def stage(self, content=None):
        return stage_workbook(content or self.content, 'screened.xlsx', cycle_date=REPORT_DATE, actor=self.staff)[0]

    def ready(self):
        self.stage()
        case = NursingScreeningCase.objects.get(provisional_number='7001')
        case.review_status = 'ready'
        case.review_notes = 'Documents and identity checked.'
        case.save()
        return case

    def accept(self):
        case = self.ready()
        app = accept_case(case.pk, actor=self.staff, notes='Identity and source checked.', confirm=True)
        case.refresh_from_db()
        return case, app

    def evidence(self, case):
        return NursingScreeningDocument.objects.create(case=case, kind='receipt', uploaded_by=self.staff,
            file=SimpleUploadedFile('receipt.pdf', b'%PDF-1.4 evidence'))

    def test_parser_counts_only_applicants_and_keeps_approved_membership_separate(self):
        rows = parse_workbook(self.content, cycle_date=REPORT_DATE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(r['data']['on_approved_list'] is True for r in rows), 1)
        self.assertEqual(sum(r['data']['recorded_total'] for r in rows), Decimal('170'))
        self.assertEqual(sum(len(r['payments']) for r in rows), 3)
        self.assertEqual(rows[0]['data']['province'], 'National Capital District')
        self.assertEqual(parse_date('10.09.02026'), None)
        self.assertEqual(parse_date('29.02.2026'), None)
        self.assertEqual(parse_date('2026-08-01T00:00:00'), date(2026, 8, 1))

    def test_staging_has_no_live_profile_application_licence_or_receipt_side_effects(self):
        batch = self.stage()
        self.assertEqual(NursingScreeningCase.objects.count(), 2)
        self.assertEqual(NursingScreeningPayment.objects.count(), 3)
        self.assertEqual(NursingImportReviewRow.objects.filter(batch=batch).count(), 2)
        self.assertEqual(NursingProfessional.objects.count(), 0)
        self.assertEqual(Application.objects.count(), 0)
        self.assertEqual(PracticingLicenseRecord.objects.count(), 0)
        self.assertEqual(Receipt.objects.count(), 0)
        self.assertTrue(batch.source_file_path)
        self.assertEqual(NursingScreeningPayment.objects.get(kind='registration', case__provisional_number='7001').payment_date, date(2026, 8, 1))

    def test_same_file_reimport_is_idempotent_and_date_mismatch_is_rejected(self):
        batch = self.stage()
        again, created = stage_workbook(self.content, 'renamed.xlsx', cycle_date=REPORT_DATE, actor=self.staff)
        self.assertFalse(created)
        self.assertEqual(again.pk, batch.pk)
        self.assertEqual(NursingScreeningCase.objects.count(), 2)
        with self.assertRaisesMessage(ValueError, 'another screening date'):
            stage_workbook(self.content, 'renamed.xlsx', cycle_date=date(2026,10,1))

    def test_revised_source_flags_conflict_without_overwriting_case(self):
        self.stage()
        batch = self.stage(workbook_bytes(comment='Changed source statement'))
        self.assertEqual(batch.summary['conflicts'], 1)
        self.assertEqual(batch.summary['unchanged'], 1)
        self.assertEqual(NursingScreeningCase.objects.count(), 2)
        self.assertEqual(NursingScreeningCase.objects.get(provisional_number='7001').screening_comment, 'Full license recommended')
        self.assertEqual(NursingScreeningPayment.objects.count(), 3)

    def test_invalid_workbook_and_approved_only_rows_are_atomic(self):
        for content in [b'not excel', workbook_bytes(approved_only=True)]:
            with self.assertRaises(ValueError):
                stage_workbook(content, 'bad.xlsx', cycle_date=REPORT_DATE)
        self.assertEqual(DataImportBatch.objects.count(), 0)

    def test_dashboard_format_import_reads_actual_receipt_amounts_but_never_trusts_verified_label(self):
        wb = Workbook()
        s = wb.active
        s.title = 'Data_Entry'
        s.append([])
        headers = ['Record ID','Full Name','Provisional Number','Committee List','Date of Birth','Institution','Qualification','Graduation Year','Country','Sex']
        for j,h in enumerate(headers,1):s.cell(6,j,h)
        for j,v in enumerate(['X1','Dashboard Nurse','8000','On approved list',datetime(2000,1,1),'School','Diploma',2024,'PNG','Female'],1):s.cell(7,j,v)
        r = wb.create_sheet('Receipt_Capture')
        for j,h in enumerate(['Record ID','Receipt Number','Amount PGK','Receipt Date','Payment Type','Verification Status'],1):r.cell(6,j,h)
        for j,v in enumerate(['X1','R999',50,datetime(2026,8,1),'Full registration','Verified'],1):r.cell(7,j,v)
        stream = BytesIO();wb.save(stream)
        self.stage(stream.getvalue())
        p = NursingScreeningPayment.objects.get()
        self.assertEqual(p.amount, Decimal('50'))
        self.assertEqual(p.payment_date, date(2026,8,1))
        self.assertIsNone(p.receipt_id)
        self.assertEqual(Receipt.objects.count(), 0)

    def test_accept_creates_pending_application_inactive_profile_and_no_legal_identifiers(self):
        case, app = self.accept()
        p = app.professional
        self.assertEqual(app.status, 'pending')
        self.assertIsNone(app.approved_date)
        self.assertFalse(p.is_active)
        self.assertIsNone(p.registration_no)
        self.assertIsNone(p.registration_number)
        self.assertEqual(app.payload['provisional_licence_number'], '7001')
        self.assertEqual(case.review_status, 'accepted')
        self.assertEqual(accept_case(case.pk, actor=self.staff, notes='repeat', confirm=True).pk, app.pk)
        self.assertEqual(NursingProfessional.objects.count(), 1)
        self.assertEqual(Application.objects.count(), 1)
        self.assertEqual(PracticingLicenseRecord.objects.count(), 0)

    def test_accept_requires_ready_confirmation_and_core_data(self):
        self.stage()
        case = NursingScreeningCase.objects.first()
        with self.assertRaisesMessage(ValueError, 'Ready'):
            accept_case(case.pk, actor=self.staff, notes='review', confirm=True)
        case.review_status='ready';case.date_of_birth=None;case.save()
        with self.assertRaises(ValueError):
            accept_case(case.pk, actor=self.staff, notes='review', confirm=True)
        self.assertEqual(Application.objects.count(), 0)

    def test_identity_candidates_prevent_silent_duplicates_and_dob_conflicts(self):
        case = self.ready()
        p = NursingProfessional.objects.create(first_name='Example',last_name='Nurse',date_of_birth=date(2000,2,1),is_active=True)
        self.assertEqual(len(matching_candidates(case)), 1)
        with self.assertRaisesMessage(ValueError, 'Possible existing profiles'):
            accept_case(case.pk, actor=self.staff, notes='check', confirm=True)
        p.date_of_birth=date(1999,1,1);p.save()
        with self.assertRaisesMessage(ValueError, 'DOB conflicts'):
            accept_case(case.pk, actor=self.staff, professional=p, notes='check', confirm=True)
        self.assertEqual(Application.objects.count(), 0)

    def test_existing_application_must_be_selected_and_is_not_overwritten(self):
        case = self.ready()
        p = NursingProfessional.objects.create(first_name='Example',last_name='Nurse',date_of_birth=date(2000,2,1))
        from django.contrib.contenttypes.models import ContentType
        app = Application.objects.create(content_type=ContentType.objects.get_for_model(p), object_id=p.pk, form_code='NC2', status='pending', payload={'original':'retain'})
        with self.assertRaisesMessage(ValueError, 'Select the existing application'):
            accept_case(case.pk, actor=self.staff, professional=p, notes='check', confirm=True)
        linked = accept_case(case.pk, actor=self.staff, existing_application=app, notes='match confirmed', confirm=True)
        linked.refresh_from_db()
        self.assertEqual(linked.payload, {'original':'retain'})
        self.assertEqual(Application.objects.count(), 1)

    def test_receipt_placeholder_and_duplicates_cannot_be_verified(self):
        case, app = self.accept()
        p = case.payments.first()
        self.assertTrue(any('repeated' in v for v in payment_issues(p)))
        self.assertEqual(receipt_key('BSP Deposit'), '')
        with self.assertRaises(ValueError):verify_payment(p.pk, actor=self.staff, confirm=True)
        self.assertEqual(Receipt.objects.count(), 0)

    def test_merge_then_verify_creates_one_linked_receipt_and_audit(self):
        case, app = self.accept()
        first, second = list(case.payments.all())
        merge_payment(second.pk, first.pk, actor=self.staff, notes='Same physical receipt includes registration and ATP.')
        first.refresh_from_db()
        self.assertEqual(first.kind, 'combined')
        first.amount=Decimal('120');first.evidence=self.evidence(case);first.save()
        receipt = verify_payment(first.pk, actor=self.staff, confirm=True)
        self.assertEqual(receipt.status, 'completed')
        self.assertEqual(receipt.application_id, app.pk)
        self.assertEqual(receipt.amount, Decimal('120'))
        self.assertEqual(receipt.payer_object_id, app.object_id)
        self.assertEqual(verify_payment(first.pk, actor=self.staff, confirm=True).pk, receipt.pk)
        self.assertEqual(Receipt.objects.count(), 1)
        self.assertTrue(AuditLog.objects.filter(action='SCREENING_RECEIPT_VERIFIED').exists())

    def test_cross_case_merges_and_other_case_evidence_are_rejected(self):
        case, app = self.accept()
        other = NursingScreeningCase.objects.get(provisional_number='7002')
        first, second = list(case.payments.all())
        with self.assertRaises(ValueError):merge_payment(first.pk, other.payments.first().pk, actor=self.staff, notes='wrong case')
        merge_payment(second.pk, first.pk, actor=self.staff, notes='same receipt')
        first.refresh_from_db();first.amount=120;first.evidence=self.evidence(other);first.save()
        with self.assertRaisesMessage(ValueError,'belonging to this application'):verify_payment(first.pk,actor=self.staff,confirm=True)

    def test_register_filters_totals_drilldown_and_export(self):
        batch = self.stage()
        url = reverse('nursing_screening_register')
        response=self.client.get(url)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['stats']['total'],2)
        self.assertEqual(response.context['stats']['recorded'],Decimal('170'))
        self.assertEqual(self.client.get(url,{'approved':'yes'}).context['stats']['total'],1)
        self.assertEqual(self.client.get(url,{'province':'Central'}).context['stats']['follow_up'],1)
        self.assertEqual(self.client.get(url,{'q':'no match'}).context['stats']['recorded'],0)
        case=NursingScreeningCase.objects.first()
        self.assertContains(self.client.get(reverse('nursing_screening_detail',args=[case.pk])),case.full_name)
        self.assertEqual(self.client.get(reverse('nursing_screening_batch',args=[batch.pk])).status_code,200)
        export=self.client.get(url,{'export':'xlsx','approved':'yes'})
        self.assertEqual(load_workbook(BytesIO(export.content)).active.max_row,2)

    def test_upload_view_and_source_download(self):
        response=self.client.post(reverse('nursing_screening_upload'), {'cycle_date':'2026-09-30','workbook':SimpleUploadedFile('source.xlsx',self.content)})
        self.assertEqual(response.status_code,302)
        batch=DataImportBatch.objects.get(source_kind='nursing_full_screening')
        response=self.client.get(reverse('nursing_screening_source',args=[batch.pk]))
        self.assertEqual(b''.join(response.streaming_content),self.content)
        response.close()

    def test_medical_users_applicants_and_read_only_reviewers_cannot_mutate(self):
        batch=self.stage();case=NursingScreeningCase.objects.first();doc=self.evidence(case)
        urls=[reverse('nursing_screening_register'),reverse('nursing_screening_detail',args=[case.pk]),
              reverse('nursing_screening_batch',args=[batch.pk]),reverse('nursing_screening_source',args=[batch.pk]),
              reverse('nursing_screening_evidence',args=[doc.pk])]
        for role,department in [('registrar','Medical Board'),('nurse','Nursing Council')]:
            user=get_user_model().objects.create_user(username=role,role=role,department=department,role_approved=True,system_admin_approved=True)
            self.client.force_login(user)
            for url in urls:self.assertEqual(self.client.get(url).status_code,403)
            self.assertEqual(self.client.post(reverse('nursing_screening_upload'),{}).status_code,403)
        user=get_user_model().objects.create_user(username='viewer',role='reviewer',department='Nursing Council',role_approved=True,system_admin_approved=True,operations_approved=False)
        self.client.force_login(user)
        self.assertContains(self.client.get(urls[0]),'view-only access')
        self.assertEqual(self.client.post(urls[1],{'action':'accept'}).status_code,403)
        self.client.logout()
        self.assertEqual(self.client.get(urls[0]).status_code,302)

    def test_case_entry_update_and_optimistic_edit_protection(self):
        self.stage();case=NursingScreeningCase.objects.get(provisional_number='7001')
        url=reverse('nursing_screening_edit',args=[case.pk])
        data={'cycle_date':'2026-09-30','full_name':case.full_name,'provisional_number':'7001','country':'PNG','date_of_birth':'2000-02-01',
              'sex':'Female','institution':'Example School','qualification':'Diploma','graduation_year':2024,'review_status':'ready',
              'review_notes':'Identity and documents checked','version':case.updated_at.isoformat()}
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.assertContains(self.client.post(url,data),'changed while you were editing')
        case.refresh_from_db();self.assertEqual(case.review_status,'ready')

    def test_export_does_not_execute_source_formulas(self):
        self.stage();case=NursingScreeningCase.objects.first();case.screening_comment='=HYPERLINK("https://example.com")';case.save()
        response=self.client.get(reverse('nursing_screening_register'),{'export':'xlsx'})
        sheet=load_workbook(BytesIO(response.content)).active
        self.assertTrue(all(c.data_type!='f' for row in sheet for c in row))

    def test_officer_accepts_uploads_evidence_and_verifies_through_views(self):
        case=self.ready()
        detail=reverse('nursing_screening_detail',args=[case.pk])
        response=self.client.post(detail,{'action':'accept','notes':'Identity checked with original NC2','confirm':'on'})
        self.assertEqual(response.status_code,302)
        case.refresh_from_db();self.assertIsNotNone(case.application_id)
        response=self.client.post(detail,{'action':'evidence','kind':'receipt','file':SimpleUploadedFile('proof.pdf',b'%PDF-1.4 source'),'notes':'Original treasury receipt'})
        self.assertEqual(response.status_code,302)
        document=case.documents.get(kind='receipt')
        first,second=list(case.payments.all())
        response=self.client.post(reverse('nursing_screening_payment',args=[case.pk,second.pk]),{'action':'merge','target':first.pk,'merge_notes':'Same physical receipt'})
        self.assertEqual(response.status_code,302)
        response=self.client.post(reverse('nursing_screening_payment',args=[case.pk,first.pk]),{
            'action':'verify','kind':'combined','reference':'R100','payment_date':'2026-08-01','amount':'120.00',
            'evidence':document.pk,'notes':'Original amount verified','confirm':'on'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(Receipt.objects.get().amount,Decimal('120'))
        self.assertEqual(Receipt.objects.get().application_id,case.application_id)
        self.assertTrue(AuditLog.objects.filter(action='SCREENING_RECEIPT_VERIFIED').exists())

    def test_revision_review_blocks_acceptance_until_officer_resolves_it(self):
        case=self.ready()
        self.stage(workbook_bytes(comment='Revised comment'))
        with self.assertRaisesMessage(ValueError,'revised-source review'):
            accept_case(case.pk,actor=self.staff,notes='Reviewed',confirm=True)
        row=case.import_rows.filter(review_reason__startswith='Revised source').get()
        response=self.client.post(reverse('nursing_screening_detail',args=[case.pk]),{
            'action':'resolve_source','row_id':row.pk,'notes':'Compared original signed papers; retain original comment.'})
        self.assertEqual(response.status_code,302)
        row.refresh_from_db();self.assertEqual(row.status,'cleared')
        app=accept_case(case.pk,actor=self.staff,notes='Identity confirmed',confirm=True)
        self.assertEqual(app.status,'pending')
