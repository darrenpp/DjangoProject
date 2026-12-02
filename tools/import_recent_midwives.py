"""Import the supplied six-column 2026 midwifery cohort as source evidence.

Preview by default; --apply records institution lists and identity-review evidence.
Source numbers are midwife registration numbers (PG prefix), confirmed by the user.
Source dates remain unclassified and are not treated as licence dates.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from difflib import get_close_matches
import hashlib
import json
from pathlib import Path
import re
import sys
import os

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'NDOH_regulatory_bodies.settings')
import django
django.setup()
from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook
from apps.workforce.collection_storage import CollectionEvidenceStorage
from apps.workforce.models import (
    AuditLog, DataImportBatch, ImportedWorkbookSheet, NursingImportReviewRow,
    PracticingLicenseRecord, NursingProfessional, Midwife, NurseAide, HealthStudent,
)
from apps.dashboard.reports import NURSING_TARGETS
from apps.workforce.services.reference_normalization import canonical_institution_label


def key(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


def read_rows(path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    result = []
    try:
        for sheet in workbook:
            for number, values in enumerate(sheet.iter_rows(values_only=True), 1):
                values = list(values) + [None] * max(0, 6 - len(values))
                if not isinstance(values[0], int):
                    if values[0] is not None:
                        raise ValueError(f'Unexpected source row: {sheet.title}:{number}')
                    continue
                sequence, name, qualification, reference, source_date, institution = values[:6]
                if key(institution) not in {'pau', 'stmarysson'}:
                    raise ValueError(f'Unexpected institution at row {number}: {institution}')
                if key(qualification) != 'bachelorinmidwifery' or not str(name or '').strip():
                    raise ValueError(f'Invalid midwifery cohort row {number}')
                parsed_date = datetime.strptime(str(source_date), '%d.%m.%Y').date()
                if parsed_date.year != 2026 or not isinstance(reference, int):
                    raise ValueError(f'Unexpected reference/date at row {number}')
                result.append(dict(sheet=sheet.title, row=number, name=str(name).strip(),
                    institution=canonical_institution_label(institution, scope='nursing'),
                    source_institution=institution, qualification=qualification,
                    source_reference=str(reference), midwife_registration_no=f'PG {reference}', source_date=parsed_date.isoformat(),
                    source_date_original=source_date, sequence=sequence))
    finally:
        workbook.close()
    if not result or len({key(r['name']) for r in result}) != len(result):
        raise ValueError('Empty workbook or duplicate source names; reconcile before import.')
    return result


def inspect_matches(rows):
    names, identifiers = defaultdict(list), defaultdict(list)
    for model in [NursingProfessional, Midwife, NurseAide, HealthStudent]:
        for person in model.objects.all():
            item = dict(model=model._meta.model_name, id=person.pk,
                name=' '.join(filter(None, [person.first_name, person.middle_name, person.last_name])),
                registration_no=person.registration_no, registration_number=person.registration_number)
            names[key(item['name'])].append(item)
            for field in ['registration_no', 'registration_number']:
                if item[field]:
                    identifiers[key(item[field])].append(item)
    for record in PracticingLicenseRecord.objects.filter(target_model__in=NURSING_TARGETS).exclude(
        batch__source_kind='nursing_midwifery_cohort'
    ).values('id', 'full_name', 'registration_no', 'practitioner_number', 'target_model'):
        item = {'model': 'practicinglicenserecord', **record}
        names[key(record['full_name'])].append(item)
        for field in ['registration_no', 'practitioner_number']:
            if record[field]:
                identifiers[key(record[field])].append(item)
    for row in rows:
        exact = names.get(key(row['name']), [])
        similar_keys = get_close_matches(key(row['name']), names.keys(), n=3, cutoff=0.88) if not exact else []
        candidates = [{'basis': 'exact_name_only', **item} for item in exact]
        candidates += [{'basis': 'similar_name_only', **item} for name in similar_keys for item in names[name]]
        collisions = [item for item in identifiers.get(key(row['midwife_registration_no']), [])
                      if key(item.get('name') or item.get('full_name')) != key(row['name'])]
        row['matches'] = candidates
        row['number_collisions'] = collisions
        row['match_status'] = 'exact_name_candidates' if exact else 'similar_name_candidates' if candidates else 'no_match'
    return rows


@transaction.atomic
def save_rows(path, rows, digest):
    existing = DataImportBatch.objects.filter(source_sha256=digest).first()
    if existing:
        if existing.status != 'completed' or existing.source_kind != 'nursing_midwifery_cohort':
            raise ValueError('Source hash already belongs to another or incomplete import.')
        return existing, False
    storage = CollectionEvidenceStorage()
    destination = Path(storage.location) / 'nursing_cohorts' / digest / path.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_bytes = path.read_bytes()
    if hashlib.sha256(source_bytes).hexdigest() != digest:
        raise ValueError('Source changed after preview.')
    destination.write_bytes(source_bytes)
    summary = dict(institutions=dict(Counter(r['institution'] for r in rows)),
        matches=dict(Counter(r['match_status'] for r in rows)),
        identifier_collision_rows=sum(bool(r['number_collisions']) for r in rows),
        identity_links_confirmed=0, source_number_meaning='Midwife registration number; PG prefix confirmed by user', source_date_meaning='unconfirmed',
        note='Cohort evidence only; identity candidate references are not confirmed person links. No licence issuance or approval inferred.')
    batch = DataImportBatch.objects.create(source_file_name=path.name,
        source_file_path=str(destination), source_sha256=digest,
        source_kind='nursing_midwifery_cohort', status='running',
        total_sheets=len({r['sheet'] for r in rows}), total_rows=len(rows), summary=summary)
    for sheet_name in sorted({r['sheet'] for r in rows}):
        sheet_rows = [r for r in rows if r['sheet'] == sheet_name]
        sheet = ImportedWorkbookSheet.objects.create(batch=batch, sheet_name=sheet_name,
            sheet_type='midwifery_cohort', status='processed', raw_rows=len(sheet_rows),
            imported_rows=len(sheet_rows), metadata={'institutions': dict(Counter(r['institution'] for r in sheet_rows))})
        for row in sheet_rows:
            source = {k: v for k, v in row.items() if k not in {'matches', 'number_collisions'}}
            source['_data_quality_review'] = {'status': 'under_review', 'review_batch_id': batch.pk}
            source['identity_candidates'] = row['matches']
            source['source_number_collisions'] = row['number_collisions']
            first, _, last = row['name'].partition(' ')
            record = PracticingLicenseRecord.objects.create(batch=batch, sheet=sheet,
                record_type='workforce_listing', target_model='midwife', record_year=2026,
                source_sheet_name=sheet_name, source_row=row['row'], full_name=row['name'],
                first_name=first, last_name=last, qualification_name=row['qualification'],
                category='Midwifery cohort - source evidence', institution_name=row['institution'],
                reference_number=row['source_reference'], registration_no=row['midwife_registration_no'], raw_payload=source,
                import_identity_key=hashlib.sha256(f'{digest}:{sheet_name}:{row["row"]}'.encode()).hexdigest())
            reason = (f"{row['institution']}; 2026 midwifery cohort. "
                f"{len(row['matches'])} candidate history/profile references ({row['match_status']}); "
                'identity not confirmed. PG midwife number confirmed by user; source date meaning requires confirmation. '
                'Do not infer licence issue, current practice status or verified qualification.')
            if row['number_collisions']:
                reason += ' Midwife registration number matches identifiers belonging to a different name; do not use for automatic linking.'
            NursingImportReviewRow.objects.create(batch=batch, source_sheet=sheet_name,
                source_row=row['row'], full_name=row['name'], registration_no=row['midwife_registration_no'], cadre='Midwife', cycle_year=2026,
                status='under_review', review_reason=reason, raw_payload=source,
                match_evidence=row['matches'] + [{'basis': 'midwife_number_collision', **m} for m in row['number_collisions']],
                imported_record=record)
    batch.status = 'completed'
    batch.processed_rows = len(rows)
    batch.processed_sheets = batch.total_sheets
    batch.completed_at = timezone.now()
    batch.save()
    AuditLog.objects.create(action='import_midwifery_cohort', entity_type='DataImportBatch',
        entity_id=str(batch.pk), new_values_json={'source_sha256': digest, 'rows': len(rows), **summary})
    return batch, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    digest = hashlib.sha256(args.file.read_bytes()).hexdigest()
    rows = inspect_matches(read_rows(args.file))
    print(json.dumps({'rows': len(rows), 'institutions': dict(Counter(r['institution'] for r in rows)),
        'match_status': dict(Counter(r['match_status'] for r in rows)),
        'number_collision_rows': [r['row'] for r in rows if r['number_collisions']]}, indent=2))
    if args.apply:
        batch, created = save_rows(args.file, rows, digest)
        assert batch.records.count() == len(rows)
        assert batch.nursing_review_rows.count() == len(rows)
        print(f'Batch #{batch.pk}: {"imported" if created else "already imported; no changes"}')


if __name__ == '__main__':
    main()
