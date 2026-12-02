"""Stage a previously audited workbook without creating more live licence rows."""

import hashlib
import json
from datetime import date, datetime
from pathlib import Path

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from apps.workforce.models import (
    DataImportBatch, ImportedWorkbookSheet, MissingDataReview,
    NursingImportReviewRow, PracticingLicenseRecord,
)


@transaction.atomic
def stage_nursing_import_review(*, original_batch_id, audit_path):
    original = DataImportBatch.objects.select_for_update().get(pk=original_batch_id)
    if original.source_kind != 'nursing_data_entry_template':
        raise ValueError('Only an audited Nursing Council data-entry batch may be staged.')
    prior_id = original.summary.get('data_quality_review_batch_id')
    if prior_id:
        return DataImportBatch.objects.get(pk=prior_id), False
    source = Path(original.source_file_path)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if not original.source_sha256 or digest != original.source_sha256:
        raise ValueError('Source workbook differs from the original import.')
    audit = json.loads(Path(audit_path).read_text(encoding='utf-8'))
    source_sheet = 'Data_Entry_Template'
    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        values = workbook[source_sheet].iter_rows(values_only=True)
        headers = next(values)
        source_rows = {
            number: {header: value.isoformat() if isinstance(value, (date, datetime)) else value
                     for header, value in zip(headers, row) if header}
            for number, row in enumerate(values, 2) if any(value not in (None, '') for value in row)
        }
    finally:
        workbook.close()
    audited = audit['rows']
    if len(audited) != len(source_rows) or {r['row'] for r in audited} != set(source_rows):
        raise ValueError('Audit does not cover exactly the populated source rows.')
    linked = {r.source_row: r for r in original.records.select_for_update().all()}
    if set(linked) != {r['row'] for r in audited if r['status'] == 'ready'}:
        raise ValueError('Previously imported records no longer match the audited ready rows.')
    for row in audited:
        if row['data'] != source_rows[row['row']]:
            raise ValueError(f"Source data differs from audit at row {row['row']}.")
        if row['status'] not in {'ready', 'review', 'duplicate'}:
            raise ValueError('Unexpected audit classification.')

    batch = DataImportBatch.objects.create(
        source_file_name=original.source_file_name, source_file_path=original.source_file_path,
        source_kind='nursing_data_entry_review', status='running', total_sheets=1,
        total_rows=len(audited),
    )
    content_type = ContentType.objects.get_for_model(PracticingLicenseRecord)
    counts = {'staged': 0, 'linked': 0, 'duplicates': 0}
    for row in audited:
        data = row['data']
        record = linked.get(row['row'])
        duplicate = row['status'] == 'duplicate'
        reason = ('Recently imported; source details require data quality review.'
                  if record else row['reason'])
        NursingImportReviewRow.objects.create(
            batch=batch, source_sheet=source_sheet, source_row=row['row'],
            full_name=str(data.get('Full Name') or '').strip(),
            registration_no=str(data.get('Registration No') or '').strip(),
            cadre=str(data.get('Cadre Mapping') or '').strip(),
            cycle_year=data.get('ATP Cycle Year'),
            status='duplicate_skipped' if duplicate else 'under_review',
            review_reason=reason, raw_payload=data, match_evidence=row.get('matches', []),
            imported_record=record,
        )
        counts['duplicates' if duplicate else 'linked' if record else 'staged'] += 1
        if record:
            record.raw_payload = {**record.raw_payload, '_data_quality_review': {
                'status': 'under_review', 'review_batch_id': batch.pk, 'reason': reason,
            }}
            record.save(update_fields=['raw_payload', 'updated_at'])
            review, _ = MissingDataReview.objects.get_or_create(
                content_type=content_type, object_id=record.pk,
            )
            review.full_name = record.full_name
            review.registration_no = record.registration_no
            review.professional_type = 'Practicing License Record'
            review.missing_fields = list(dict.fromkeys([
                *review.missing_fields, 'Recent import: data quality review required',
            ]))
            review.missing_count = len(review.missing_fields)
            review.source_label = original.source_file_name
            review.source_row = record.source_row
            review.status = 'under_review'
            review.severity = 'high'
            review.resolved_at = None
            review.save()
    ImportedWorkbookSheet.objects.create(
        batch=batch, sheet_name=source_sheet, sheet_type='nursing_quality_review', status='processed',
        raw_rows=len(audited), imported_rows=counts['staged'] + counts['linked'],
        skipped_rows=counts['duplicates'], metadata=counts,
        notes='Source rows retained in the separate review area; no additional live licence records created.',
    )
    batch.status = 'completed'
    batch.processed_rows = len(audited)
    batch.processed_sheets = 1
    batch.completed_at = timezone.now()
    batch.summary = {**counts, 'under_review': counts['staged'] + counts['linked'],
                     'original_batch_id': original.pk, 'source_sha256': digest,
                     'storage': 'separate_nursing_import_review_rows'}
    batch.save()
    original.summary = {**original.summary, 'data_quality_review_batch_id': batch.pk,
                        'data_quality_status': 'under_review'}
    original.save(update_fields=['summary'])
    return batch, True
