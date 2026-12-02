"""Medical Board source coverage kept separate from the practitioner registry."""
from collections import defaultdict
from django.db.models import Count
from apps.workforce.medical_models import MedicalImportReviewRow

COVERAGE_NOTE = (
    'Includes all supplied Medical Board source cadres, including Health Extension Officers, '
    'Environmental Health Officers, laboratory, dental, anaesthetic, eye-care and other categories. '
    'Source rows are not registered or active practitioner counts. Duplicate and rejected rows '
    'are shown separately; accepted rows may already appear in imported activity and must not be added to it. '
    'PHA is unassigned for these review rows because no verified province/PHA field is captured. '
    'Employer text alone is not used to infer a PHA. Source category labels are provisional.'
)
HEADERS = ['Source cadre', 'Source rows', 'Under review', 'Accepted', 'Duplicate', 'Rejected', 'PHA unassigned*']


def build_medical_source_coverage():
    groups = defaultdict(lambda: {'category': '', 'total': 0, 'under_review': 0,
                                  'accepted': 0, 'duplicate': 0, 'rejected': 0})
    queryset = MedicalImportReviewRow.objects.filter(batch__status='completed')
    for item in queryset.values('category', 'status').annotate(count=Count('pk')):
        label = ' '.join((item['category'] or 'Not classified').split())
        group = groups[label.casefold()]
        if not group['category'] or (group['category'].isupper() and not label.isupper()):
            group['category'] = label
        group['total'] += item['count']
        group[item['status']] += item['count']
    rows = []
    for group in sorted(groups.values(), key=lambda g: g['category'].casefold()):
        group['pha_unassigned'] = group['under_review'] + group['accepted']
        rows.append(group)
    sources = list(queryset.values('batch_id', 'batch__source_file_name', 'batch__completed_at')
                   .annotate(rows=Count('pk')).order_by('-batch__completed_at', '-batch_id'))
    return {'rows': rows, 'sources': sources, 'note': COVERAGE_NOTE,
            'total': sum(r['total'] for r in rows),
            'under_review': sum(r['under_review'] for r in rows),
            'duplicates': sum(r['duplicate'] for r in rows)}


def coverage_table_rows(coverage):
    rows = [[r['category'], r['total'], r['under_review'], r['accepted'], r['duplicate'],
             r['rejected'], r['pha_unassigned']] for r in coverage['rows']]
    rows.append(['TOTAL source rows'] + [sum(row[index] for row in rows) for index in range(1, 7)])
    return rows


def append_medical_coverage_docx(doc, coverage=None):
    coverage = coverage if coverage is not None else build_medical_source_coverage()
    doc.add_heading('Medical Board - all supplied cadre source coverage', level=2)
    doc.add_paragraph(COVERAGE_NOTE)
    doc.add_paragraph(f"Source rows: {coverage['total']:,}; awaiting review: {coverage['under_review']:,}; "
                      f"duplicates retained separately: {coverage['duplicates']:,}.")
    table = doc.add_table(rows=1, cols=len(HEADERS))
    table.style = 'Table Grid'
    for cell, value in zip(table.rows[0].cells, HEADERS):
        cell.text = value
    for row in coverage_table_rows(coverage):
        for cell, value in zip(table.add_row().cells, row):
            cell.text = str(value)
    doc.add_paragraph('* PHA unassigned excludes duplicate and rejected source rows. Source categories '
                      'are retained, with whitespace and case variants grouped; no professional eligibility is inferred.')
