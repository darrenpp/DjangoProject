"""Review-first screening imports. No licence approval, issuance or notifications."""
import hashlib
import io
import json
import re
import uuid
from collections import Counter
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from openpyxl import load_workbook

from apps.dashboard.models import Receipt
from apps.workforce.collection_storage import CollectionEvidenceStorage
from apps.workforce.models import (
    Application, ApplicationStatusHistory, AuditLog, DataImportBatch, EmploymentRecord, NursingImportReviewRow,
    NursingProfessional, NursingScreeningCase, NursingScreeningPayment, PracticingLicenseRecord,
    Qualification,
)

SOURCE_KIND = 'nursing_full_screening'
MAX_BYTES = 15 * 1024 * 1024
PROVINCES = {'Port Moresby': 'National Capital District', 'Taurama Beach NCD': 'National Capital District',
             'NCD': 'National Capital District', 'PMGH': 'National Capital District', 'Central': 'Central',
             'Oro Province': 'Oro', 'Milne Bay Province': 'Milne Bay', 'Morobe': 'Morobe',
             'WSP': 'West Sepik', 'EHP': 'Eastern Highlands', 'WHP': 'Western Highlands',
             'Enga': 'Enga', 'SHP': 'Southern Highlands', 'Jiwaka': 'Jiwaka',
             'AROB': 'Autonomous Region of Bougainville', 'ENBP': 'East New Britain', 'NIP': 'New Ireland'}
FIELDS = ['full_name', 'country', 'employer_address', 'recorded_total', 'screening_comment', 'institution',
          'graduation_year', 'qualification', 'provisional_number', 'residential_address', 'sex',
          'date_of_birth', 'mobile', 'email', 'province', 'on_approved_list', 'checklist']


def text(value):
    return re.sub(r'\s+', ' ', str(value)).strip() if value is not None else ''


def compact(value):
    return re.sub(r'[^A-Z0-9]', '', text(value).upper())


def provisional_key(value):
    return re.sub(r'^(PROVISIONAL|PROV|PRO)', '', compact(value))


def receipt_key(value):
    value = compact(value)
    return value if re.search(r'\d', value) and value not in {'NA', 'NIL', 'NONE'} else ''


def json_safe(value):
    return json.loads(json.dumps(value, default=lambda v: v.isoformat() if isinstance(v, (date, datetime)) else str(v)))


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?', text(value)):
        try:
            return datetime.fromisoformat(text(value)).date()
        except ValueError:
            return None
    for fmt in ('%d.%m.%Y', '%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d'):
        if not re.fullmatch(r'(\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{4}-\d{2}-\d{2})', text(value)):
            break
        try:
            return datetime.strptime(text(value), fmt).date()
        except ValueError:
            continue
    return None


def money(value):
    if value in (None, ''):
        return None
    try:
        result = Decimal(str(value).replace(',', '').strip())
        if not result.is_finite() or result < 0 or result >= Decimal('100000000') or result.as_tuple().exponent < -2:
            raise InvalidOperation
        return result
    except (InvalidOperation, ValueError):
        raise ValueError('A recorded payment is not a valid non-negative PGK amount.')


def case_key(data, cycle_date):
    identity = [cycle_date.strftime('%Y-%m'), provisional_key(data.get('provisional_number')), compact(data.get('full_name'))]
    return hashlib.sha256('|'.join(identity).encode()).hexdigest()


def audit(action, entity, actor=None, old=None, new=None):
    return AuditLog.objects.create(actor=actor, action=action, entity_type=type(entity).__name__, entity_id=str(entity.pk),
                                   old_values_json=json_safe(old or {}), new_values_json=json_safe(new or {}))


def core_issues(case):
    issues = []
    for field, label in [('full_name', 'Full name'), ('provisional_number', 'Provisional number'),
                         ('date_of_birth', 'DOB'), ('institution', 'Institution'), ('qualification', 'Qualification'),
                         ('graduation_year', 'Graduation year'), ('country', 'Country'), ('sex', 'Sex')]:
        if not getattr(case, field, None):
            issues.append(f'{label} is missing or invalid.')
    if case.date_of_birth:
        age = (case.cycle_date - case.date_of_birth).days / 365.2425
        if not 16 <= age <= 90:
            issues.append('DOB is outside the expected 16–90 year age range; verify the original document.')
    if case.graduation_year and not 1950 <= case.graduation_year <= case.cycle_date.year:
        issues.append('Graduation year is outside the reporting range.')
    return issues


def parse_workbook(content, *, cycle_date):
    if not content or len(content) > MAX_BYTES:
        raise ValueError('Select an Excel workbook of 15 MB or smaller.')
    try:
        with ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > 150 * 1024 * 1024:
                raise ValueError('Expanded workbook exceeds the 150 MB import limit.')
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, KeyError, OSError) as exc:
        raise ValueError('The file is not a readable .xlsx workbook.') from exc
    try:
        if 'Data_Entry' in wb.sheetnames:
            sheet = wb['Data_Entry']
            headers = [text(v) for v in next(sheet.iter_rows(min_row=6, max_row=6, values_only=True))]
            required = {'Record ID', 'Full Name', 'Provisional Number', 'Committee List'}
            if not required.issubset(headers):
                raise ValueError('Data_Entry does not match the Full Licence Dashboard format.')
            rows = []
            mapping = {'Full Name': 'full_name', 'Country': 'country', 'Employer Address': 'employer_address',
                       'Recorded Total PGK': 'recorded_total', 'Screening Comment': 'screening_comment',
                       'Institution': 'institution', 'Graduation Year': 'graduation_year', 'Qualification': 'qualification',
                       'Provisional Number': 'provisional_number', 'Residential Address': 'residential_address',
                       'Sex': 'sex', 'Date of Birth': 'date_of_birth', 'Mobile': 'mobile', 'Email': 'email', 'Province': 'province'}
            seen_ids = set()
            for number, values in enumerate(sheet.iter_rows(min_row=7, values_only=True), 7):
                raw = dict(zip(headers, values))
                if not text(raw.get('Full Name')):
                    if any(text(raw.get(k)) for k in ('Record ID', 'Provisional Number', 'Registration Receipt', 'ATP Receipt', 'Recorded Total PGK')):
                        raise ValueError(f'Data_Entry row {number} has data but no Full Name.')
                    continue
                rid = text(raw.get('Record ID'))
                if not rid or rid in seen_ids:
                    raise ValueError(f'Data_Entry row {number}: Record ID is missing or duplicated.')
                seen_ids.add(rid)
                data = {v: raw.get(k) for k, v in mapping.items()}
                data['on_approved_list'] = True if raw.get('Committee List') == 'On approved list' else False if raw.get('Committee List') == 'Not on approved list' else None
                data['checklist'] = {k: text(raw.get(h)) for k, h in [('nc2', 'NC2 Form'), ('nc6', 'NC6 Report'), ('provisional', 'Provisional Copy'), ('supervisor', 'Supervisor Letter')]}
                data['payments'] = [{'kind': kind, 'reference': text(raw.get(ref)), 'date_raw': raw.get(dt), 'amount': None}
                                    for kind, ref, dt in [('registration', 'Registration Receipt', 'Registration Receipt Date'), ('atp', 'ATP Receipt', 'ATP Receipt Date')]
                                    if text(raw.get(ref)) or raw.get(dt)]
                rows.append(normalize_row(data, raw, sheet.title, number, cycle_date, rid))
            if 'Receipt_Capture' in wb.sheetnames:
                receipt_sheet = wb['Receipt_Capture']
                rh = [text(v) for v in next(receipt_sheet.iter_rows(min_row=6, max_row=6, values_only=True))]
                if not {'Record ID', 'Receipt Number', 'Amount PGK'}.issubset(rh):
                    raise ValueError('Receipt_Capture headers do not match this dashboard format.')
                indexed = {r['external_id']: r for r in rows}
                captured = {}
                kinds = {'Full registration': 'registration', 'ATP': 'atp', 'Combined registration and ATP': 'combined', 'Other': 'other'}
                for number, values in enumerate(receipt_sheet.iter_rows(min_row=7, values_only=True), 7):
                    raw = dict(zip(rh, values))
                    if not any(raw.get(k) not in (None, '') for k in ('Record ID', 'Receipt Number', 'Amount PGK', 'Receipt Date', 'Payment Type')):
                        continue
                    rid = text(raw.get('Record ID'))
                    if rid not in indexed:
                        raise ValueError(f'Receipt_Capture row {number} has no matching application Record ID.')
                    if raw.get('Payment Type') not in kinds:
                        raise ValueError(f'Receipt_Capture row {number} has an unknown payment type.')
                    captured.setdefault(rid, []).append({'kind': kinds[raw['Payment Type']], 'reference': text(raw.get('Receipt Number')),
                         'date_raw': json_safe(raw.get('Receipt Date')), 'amount': str(money(raw.get('Amount PGK'))) if raw.get('Amount PGK') not in (None, '') else None,
                         'source_sheet': 'Receipt_Capture', 'source_row': number, 'source_verification': text(raw.get('Verification Status'))})
                for rid, payments in captured.items():
                    indexed[rid]['payments'] = payments
        else:
            screening = next((s for s in wb if s.title in ('Raw_Screening', 'September 2026')), None)
            approved = next((s for s in wb if s.title == 'Raw_Approved' or s.title.strip() == 'Approved list Sept 2026'), None)
            if screening is None:
                raise ValueError('Supported sheets: Data_Entry / Receipt_Capture or September 2026 / Approved list Sept 2026.')
            def source_rows(sheet):
                if sheet is None:
                    return []
                return [(n, list(v[:23])) for n, v in enumerate(sheet.iter_rows(max_col=23, values_only=True), 1)
                        if isinstance(v[0], (int, float)) and not isinstance(v[0], bool) and text(v[1])]
            ar = {}
            for n, v in source_rows(approved):
                k = (compact(v[1]), provisional_key(v[13]))
                if k in ar:
                    raise ValueError('Approved list contains duplicate applicant identities; reconcile before import.')
                ar[k] = (n, v)
            original = source_rows(screening)
            source_keys = {(compact(v[1]), provisional_key(v[13])) for _, v in original}
            if set(ar) - source_keys:
                raise ValueError('Approved list contains applicants missing from the screening list; reconcile before import.')
            rows = []
            for n, v in original:
                matched = ar.get((compact(v[1]), provisional_key(v[13])))
                data = dict(zip(['full_name', 'country', 'employer_address'], v[1:4]))
                data.update(dict(zip(['recorded_total', 'screening_comment', 'institution', 'graduation_year', 'qualification',
                                      'provisional_number', 'residential_address', 'sex', 'date_of_birth', 'mobile', 'email'], v[8:19])))
                data['checklist'] = dict(zip(['nc2', 'nc6', 'provisional', 'supervisor'], map(text, v[4:8])))
                data['on_approved_list'] = bool(matched) if approved is not None else None
                data['province'] = PROVINCES.get(text(v[14]), '')
                data['payments'] = [{'kind': kind, 'reference': text(v[i]), 'date_raw': v[i+1], 'amount': None}
                                    for kind, i in [('registration', 19), ('atp', 21)] if text(v[i]) or v[i+1]]
                raw = {'source_values': json_safe(v), 'approved_source_row': matched[0] if matched else None}
                if matched and any(text(v[i]) != text(matched[1][i]) for i in range(1, 23)):
                    raw['approved_values'] = json_safe(matched[1])
                    raw['source_conflict'] = 'Approved and screening worksheets disagree; inspect both source rows.'
                rows.append(normalize_row(data, raw, screening.title, n, cycle_date))
        if not rows:
            raise ValueError('No applicant rows found.')
        if len(rows) > 5000:
            raise ValueError('Import at most 5,000 applications per batch.')
        return rows
    finally:
        wb.close()


def normalize_row(data, raw, sheet, number, cycle_date, external_id=''):
    data = data.copy()
    for field in FIELDS:
        if field not in {'recorded_total', 'graduation_year', 'date_of_birth', 'on_approved_list', 'checklist'}:
            data[field] = text(data.get(field))
    data['recorded_total'] = money(data.get('recorded_total'))
    data['date_of_birth'] = parse_date(data.get('date_of_birth'))
    try:
        value = Decimal(str(data.get('graduation_year')))
        data['graduation_year'] = int(value) if value == value.to_integral() and 0 < value < 10000 else None
    except (InvalidOperation, TypeError, ValueError):
        data['graduation_year'] = None
    return {'data': {k: data.get(k) for k in FIELDS}, 'payments': json_safe(data['payments']), 'raw': json_safe(raw),
            'sheet': sheet, 'row': number, 'case_key': case_key(data, cycle_date), 'external_id': external_id}


def canonical_payload(row):
    return json_safe({'data': row['data'], 'payments': [{k: p.get(k) for k in ('kind', 'reference', 'date_raw', 'amount')} for p in row['payments']]})


@transaction.atomic
def stage_workbook(content, filename, *, cycle_date, actor=None):
    rows = parse_workbook(content, cycle_date=cycle_date)
    digest = hashlib.sha256(content).hexdigest()
    batch = DataImportBatch.objects.filter(source_sha256=digest).first()
    if batch:
        if batch.source_kind != SOURCE_KIND:
            raise ValueError('This file was already imported by a different workflow; review the existing batch.')
        if batch.summary.get('cycle_date') != cycle_date.isoformat():
            raise ValueError('This file already belongs to another screening date; use its existing batch.')
        return batch, False
    batch = DataImportBatch.objects.create(source_file_name=Path(filename).name[:255], source_sha256=digest,
        source_kind=SOURCE_KIND, initiated_by=actor, total_rows=len(rows), status='running')
    counts = Counter()
    for row in rows:
        payload = canonical_payload(row)
        case = NursingScreeningCase.objects.select_for_update().filter(case_key=row['case_key']).first()
        if not case:
            case = NursingScreeningCase.objects.create(case_key=row['case_key'], cycle_date=cycle_date,
                source_batch=batch, source_sheet=row['sheet'], source_row=row['row'], created_by=actor,
                source_payload={**payload, 'raw': row['raw']}, provisional_key=provisional_key(row['data']['provisional_number']), **row['data'])
            case.issues = core_issues(case)
            if row['raw'].get('source_conflict'):
                case.issues.append(row['raw']['source_conflict'])
            if text(case.residential_address) in {'WSP', 'PMGH'}:
                case.issues.append('Residential province inferred from WSP or PMGH; confirm.')
            case.save(update_fields=['issues'])
            for payment in row['payments']:
                NursingScreeningPayment.objects.create(case=case, kind=payment['kind'], reference=payment['reference'],
                    reference_key=receipt_key(payment['reference']), payment_date=parse_date(payment['date_raw']),
                    amount=money(payment.get('amount')), raw_payload=payment)
            status, reason = 'under_review', 'New screening application. Confirm identity and review source evidence before acceptance.'
            counts['created'] += 1
        elif {k: case.source_payload.get(k) for k in ('data', 'payments')} == payload:
            status, reason = 'duplicate_skipped', 'Same applicant and source values already held in screening; no duplicate application created.'
            counts['unchanged'] += 1
        else:
            status, reason = 'under_review', 'Revised source differs from the existing case. Compare source fields and record corrections explicitly; existing data was not overwritten.'
            counts['conflicts'] += 1
        NursingImportReviewRow.objects.create(batch=batch, source_sheet=row['sheet'], source_row=row['row'],
            screening_case=case, full_name=row['data']['full_name'], registration_no=row['data']['provisional_number'],
            cycle_year=cycle_date.year, status=status, review_reason=reason,
            raw_payload={**payload, 'raw_source': row['raw'], 'reporting_date': cycle_date.isoformat()})
    # Keep the uploaded source outside publicly served media, with a generated filename.
    storage = CollectionEvidenceStorage()
    from django.core.files.base import ContentFile
    name = storage.save(f'screening/imports/{digest}.xlsx', ContentFile(content))
    batch.source_file_path = storage.path(name)
    batch.status = 'completed'
    batch.processed_rows = len(rows)
    batch.completed_at = timezone.now()
    batch.summary = {**counts, 'cycle_date': cycle_date.isoformat(), 'source_rows': len(rows),
                     'approved_list_rows': sum(r['data']['on_approved_list'] is True for r in rows),
                     'recorded_total': str(sum((r['data']['recorded_total'] or Decimal('0')) for r in rows)),
                     'storage': 'screening_review_only'}
    batch.save()
    audit('SCREENING_WORKBOOK_STAGED', batch, actor, new=batch.summary)
    return batch, True


def matching_candidates(case):
    tokens = case.full_name.split()
    names = Q(first_name__iexact=tokens[0], last_name__iexact=' '.join(tokens[1:])) if tokens else Q(pk__in=[])
    if tokens and case.date_of_birth:
        names |= Q(last_name__iexact=tokens[-1], date_of_birth=case.date_of_birth)
    ids = {case.provisional_number, case.provisional_key, f'PROV-{case.provisional_key}', f'PROV {case.provisional_key}'} - {''}
    app_ids = Application.objects.filter(form_code='NC2', content_type__model='nursingprofessional').filter(
        Q(payload__provisional_licence_number__in=list(ids)) | Q(payload__provisional_number__in=list(ids))).values_list('object_id', flat=True)
    professionals = NursingProfessional.objects.filter(names | Q(registration_no__in=ids) | Q(pk__in=app_ids)).distinct()[:50]
    result = []
    for p in professionals:
        name_matches = compact(f'{p.first_name} {p.middle_name} {p.last_name}') == compact(case.full_name) or compact(f'{p.first_name} {p.last_name}') == compact(case.full_name)
        dob_matches = bool(case.date_of_birth and p.date_of_birth == case.date_of_birth)
        conflict = bool(case.date_of_birth and p.date_of_birth and not dob_matches)
        result.append({'professional': p, 'name_matches': name_matches, 'dob_matches': dob_matches, 'conflict': conflict,
                       'reason': 'DOB conflict — resolve before linking' if conflict else 'Name and DOB agree' if name_matches and dob_matches else 'Partial match — verify identity'})
    return result


def payment_issues(payment):
    issues = []
    if payment.superseded_by_id:
        return ['Merged into another payment reference.']
    if not receipt_key(payment.reference):
        issues.append('Actual receipt number missing (bank-deposit descriptions are placeholders).')
    else:
        duplicates = NursingScreeningPayment.objects.filter(reference_key=receipt_key(payment.reference), superseded_by__isnull=True).exclude(case__review_status='duplicate').exclude(pk=payment.pk)
        if duplicates.exists():
            issues.append('Receipt number is repeated; reconcile duplicate references before verification.')
    if not payment.payment_date:
        issues.append('Receipt date missing or invalid.')
    elif payment.payment_date > timezone.localdate():
        issues.append('Receipt date is in the future.')
    if payment.amount is None or payment.amount <= 0:
        issues.append('Individual receipt amount is missing or not positive.')
    return issues


@transaction.atomic
def accept_case(case_id, *, actor, professional=None, existing_application=None, notes='', confirm=False):
    case = NursingScreeningCase.objects.select_for_update().get(pk=case_id)
    if case.application_id:
        return case.application
    if not confirm or not notes.strip():
        raise ValueError('Confirm identity and enter review notes before accepting this case.')
    if case.review_status != 'ready' or core_issues(case):
        raise ValueError('Complete core fields and mark the case Ready to accept first.')
    if case.import_rows.filter(status='under_review', review_reason__startswith='Revised source').exists():
        raise ValueError('Resolve the revised-source review before accepting this application.')
    ct = ContentType.objects.get_for_model(NursingProfessional)
    candidates = matching_candidates(case)
    if existing_application:
        if existing_application.content_type_id != ct.pk or existing_application.form_code != 'NC2':
            raise ValueError('Select a Nursing Council NC2 application.')
        professional = NursingProfessional.objects.get(pk=existing_application.object_id)
    if professional:
        if professional.pk not in {r['professional'].pk for r in candidates}:
            raise ValueError('The selected profile is not an identity candidate for this case. Correct the identity details first.')
        p = NursingProfessional.objects.select_for_update().get(pk=professional.pk)
        if case.date_of_birth and p.date_of_birth and p.date_of_birth != case.date_of_birth:
            raise ValueError('DOB conflicts with the existing profile. Resolve identity before linking.')
    else:
        if candidates:
            raise ValueError('Possible existing profiles were found. Resolve the match before creating another profile.')
        if NursingScreeningCase.objects.filter(provisional_key=case.provisional_key, application__isnull=False).exclude(pk=case.pk).exists():
            raise ValueError('This provisional number is already linked by another screening case. Review that identity first.')
        first, _, last = case.full_name.partition(' ')
        p = NursingProfessional.objects.create(first_name=first[:100], last_name=last[:100],
            date_of_birth=case.date_of_birth, gender=case.sex if case.sex in ('Male', 'Female') else None,
            nationality=case.country, full_address=case.residential_address, province=case.province,
            primary_phone=case.mobile if len(case.mobile) <= 20 else '', email=case.email,
            qualification_level=case.qualification[:100], is_active=False,
            applicant_type='national' if compact(case.country) in {'PNG', 'PAPUANEWGUINEA'} else 'overseas')
        Qualification.objects.create(content_type=ct, object_id=p.pk, qualification_name=case.qualification[:200],
            institution_name=case.institution, program_completed=case.qualification, completion_year=case.graduation_year,
            qualification_type='Source-reported nursing qualification')
        if case.employer_address:
            EmploymentRecord.objects.create(content_type=ct, object_id=p.pk, employer_address=case.employer_address,
                employer_name=case.employer_address[:255], employment_status='unknown', review_status='pending',
                source_file=case.source_batch.source_file_name if case.source_batch_id else 'Staff screening entry',
                source_sheet=case.source_sheet, source_row=case.source_row, is_current=False)
    if existing_application:
        application = Application.objects.select_for_update().get(pk=existing_application.pk)
    else:
        existing = Application.objects.filter(content_type=ct, object_id=p.pk, form_code='NC2')
        if existing.exists():
            raise ValueError('This profile already has an NC2 application. Select the existing application explicitly.')
        application = Application.objects.create(content_type=ct, object_id=p.pk, form_code='NC2',
            form_title='Full Licence — screening intake', pathway='local_nursing_graduate', profession_track='nursing',
            status='pending', submitted_by=actor, reviewer_notes=notes,
            payload=json_safe({**{f: getattr(case, f) for f in FIELDS}, 'provisional_licence_number': case.provisional_number,
                'screening_case_id': case.pk, 'reporting_date': case.cycle_date,
                'source_batch_id': case.source_batch_id, 'source_sheet': case.source_sheet, 'source_row': case.source_row,
                'intake_origin': 'Staff screening transcription; applicant declaration and signature not collected here'}))
        ApplicationStatusHistory.objects.create(application=application, new_status='pending', changed_by=actor,
            reason='Screening data accepted into application workflow; no licence approval or issuance.', comment=notes)
    case.application = application
    case.review_status = 'accepted'
    case.reviewed_by = actor
    case.reviewed_at = timezone.now()
    case.review_notes = notes
    case.save()
    case.import_rows.filter(status='under_review').update(status='cleared')
    audit('SCREENING_CASE_ACCEPTED', case, actor, new={'application_id': application.pk, 'professional_id': p.pk, 'notes': notes})
    return application


@transaction.atomic
def verify_payment(payment_id, *, actor, confirm=False):
    payment = NursingScreeningPayment.objects.select_for_update().select_related('case__application', 'evidence').get(pk=payment_id)
    if payment.receipt_id:
        return payment.receipt
    if not confirm:
        raise ValueError('Confirm that the actual receipt and amount have been checked.')
    problems = payment_issues(payment)
    if problems:
        raise ValueError(' '.join(problems))
    if not payment.case.application_id or payment.case.review_status != 'accepted':
        raise ValueError('Accept and link the application before verifying its receipt.')
    if not payment.evidence_id or payment.evidence.case_id != payment.case_id or payment.evidence.kind != 'receipt':
        raise ValueError('Attach receipt evidence belonging to this application.')
    reference = receipt_key(payment.reference)
    if len(reference) > 50:
        raise ValueError('Receipt number must be 50 characters or fewer.')
    if any(receipt_key(v) == reference for v in Receipt.objects.exclude(official_receipt_no__isnull=True).values_list('official_receipt_no', flat=True)):
        raise ValueError('An official receipt with this number already exists. Review the existing receipt; do not create another.')
    application = payment.case.application
    receipt = Receipt.objects.create(official_receipt_no=reference, amount=payment.amount, status='completed',
        application=application, receipt_date=timezone.make_aware(datetime.combine(payment.payment_date, time.min)),
        payment_method='treasury', officer_receiving=actor.get_full_name() or actor.get_username(),
        description=f'{payment.get_kind_display()} — {payment.case.label}. Private evidence: screening document #{payment.evidence_id}.',
        payer_content_type=application.content_type, payer_object_id=application.object_id,
        payer_match_confidence='application', payer_match_rule='reviewed_screening_application', payer_linked_at=timezone.now())
    payment.receipt = receipt
    payment.verified_by = actor
    payment.verified_at = timezone.now()
    payment.save()
    audit('SCREENING_RECEIPT_VERIFIED', payment, actor, new={'receipt_id': receipt.pk, 'amount': payment.amount, 'official_receipt_no': reference})
    return receipt


@transaction.atomic
def merge_payment(payment_id, target_id, *, actor, notes):
    if not notes.strip():
        raise ValueError('Explain why the references belong to one physical receipt.')
    ids = sorted({payment_id, target_id})
    locked = {p.pk: p for p in NursingScreeningPayment.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
    source, target = locked.get(payment_id), locked.get(target_id)
    if not source or not target or source.pk == target.pk or source.case_id != target.case_id:
        raise ValueError('Select a different payment in the same application.')
    if source.receipt_id or target.receipt_id or source.superseded_by_id or target.superseded_by_id:
        raise ValueError('Only unverified, unmerged references can be reconciled.')
    if source.superseded_payments.exists():
        raise ValueError('This reference is already the retained target of another merge.')
    source.superseded_by = target
    source.notes = notes
    source.save()
    kinds = {source.kind, target.kind}
    target.kind = 'combined' if 'combined' in kinds or {'registration', 'atp'}.issubset(kinds) else target.kind
    target.notes = (target.notes + '\n' + notes).strip()
    target.save()
    audit('SCREENING_PAYMENT_MERGED', source, actor, new={'retained_payment': target.pk, 'notes': notes})
