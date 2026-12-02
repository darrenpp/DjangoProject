"""Nursing Council source evidence; never combine with Medical Board totals."""
from collections import defaultdict
from django.db.models import Count, Q
from apps.workforce.models import NursingImportReviewRow

HEADERS = ['Nursing source category', 'Source rows', 'Under review', 'Cleared', 'Duplicate', 'Linked activity rows']
NOTE = ('Nursing Council only: registered nurses, midwives, nurse aides, graduands and nursing screening evidence. '
        'Source and screening rows are not active practitioners or issued licences. Linked activity rows may already '
        'appear in historical analytics; do not add these totals together. Duplicate rows are retained separately. '
        'A cleared review is not licence approval. Medical Board records are excluded. '
        'No PHA is inferred from school or employer names; verified location evidence is required.')


def build_nursing_source_coverage():
    rows = NursingImportReviewRow.objects.filter(batch__status='completed', batch__source_kind__startswith='nursing_').exclude(
        imported_record__batch__source_kind='medical_board_workbook').exclude(
        imported_record__target_model__in=['medicaldoctor', 'communityhealthworker', 'other'])
    groups = defaultdict(lambda: {'category': '', 'total': 0, 'under_review': 0, 'cleared': 0, 'duplicate_skipped': 0, 'linked': 0})
    for item in rows.values('cadre', 'status').annotate(count=Count('pk'), linked=Count('imported_record', filter=~Q(status='duplicate_skipped'))):
        label = ' '.join((item['cadre'] or 'Screening / cadre not recorded').split())
        group = groups[label.casefold()]
        group['category'] = label
        group['total'] += item['count']
        group[item['status']] += item['count']
        group['linked'] += item['linked']
    sources = list(rows.values('batch_id', 'batch__source_file_name', 'batch__completed_at').annotate(rows=Count('pk')).order_by('-batch__completed_at'))
    institutions = defaultdict(int)
    for row in rows.filter(batch__source_kind='nursing_midwifery_cohort').select_related('imported_record'):
        label = (row.imported_record.institution_name if row.imported_record else '') or row.raw_payload.get('institution') or 'Not captured'
        institutions[label] += 1
    return {'rows': sorted(groups.values(), key=lambda g: g['category']), 'sources': sources, 'note': NOTE,
            'institutions': sorted(institutions.items()), 'total': rows.count(),
            'under_review': rows.filter(status='under_review').count(), 'duplicates': rows.filter(status='duplicate_skipped').count()}


def nursing_table_rows(coverage):
    rows = [[r['category'], r['total'], r['under_review'], r['cleared'], r['duplicate_skipped'], r['linked']] for r in coverage['rows']]
    rows.append(['TOTAL nursing source rows'] + [sum(r[i] for r in rows) for i in range(1, 6)])
    return rows


def append_nursing_coverage_docx(doc, coverage=None):
    coverage = coverage if coverage is not None else build_nursing_source_coverage()
    doc.add_heading('Nursing Council - source coverage and review status', level=2)
    doc.add_paragraph(NOTE)
    table = doc.add_table(rows=1, cols=len(HEADERS)); table.style = 'Table Grid'
    for cell, value in zip(table.rows[0].cells, HEADERS): cell.text = value
    for row in nursing_table_rows(coverage):
        for cell, value in zip(table.add_row().cells, row): cell.text = str(value)
    for name, count in coverage['institutions']:
        doc.add_paragraph(f'Recent midwifery cohort: {name}: {count} source entries. PG midwife numbers retained; identity verification remains separate.')
