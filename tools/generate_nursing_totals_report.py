"""Read-only database extraction and aggregate management report."""
import os
import sys
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'NDOH_regulatory_bodies.settings')
import django
django.setup()
from django.db import connection, transaction
from apps.dashboard.models import NursingAnalyticsSnapshot, NursingLifecycleFact
from apps.workforce.models import NursingProfessional, Midwife
from apps.dashboard.nursing_catherine_breakdown import catherine_breakdown_overlay_payload
from docx import Document
from docx.shared import Inches, Pt
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer

now = datetime.now(ZoneInfo('Pacific/Port_Moresby'))
out = ROOT / 'generated_reports' / ('nursing_totals_' + now.strftime('%Y%m%d'))
out.mkdir(parents=True, exist_ok=True)
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    snapshot = NursingAnalyticsSnapshot.objects.filter(is_active=True).order_by('-activated_at', '-created_at').first()
    if snapshot is None:
        raise RuntimeError('No active Nursing Council snapshot')
    facts = list(NursingLifecycleFact.objects.filter(snapshot=snapshot).values(
        'cadre', 'lifecycle_stage', 'cycle_year', 'province', 'include_in_official_totals',
        'record_quality', 'person_group_key'))
    overlay = catherine_breakdown_overlay_payload(snapshot)
    operational = {'NursingProfessional': NursingProfessional.objects.count(), 'Midwife': Midwife.objects.count()}

stages = ['Provisional Licence', 'Full Licence', 'Authority to Practice']
eligible = [r for r in facts if r['include_in_official_totals']]
counts = Counter((r['cadre'], r['lifecycle_stage']) for r in eligible)
stage_counts = Counter(r['lifecycle_stage'] for r in eligible)
nurse_labels = {'Registered Nurse', 'Maternal & Child Health Nurse', 'Mental Health Nurse', 'Paediatric Nurse', 'Enrolled Nurse'}
mid_labels = {'Midwife', 'Midwifery'}
full = [r for r in eligible if r['lifecycle_stage'] == 'Full Licence']
rn = counts['Registered Nurse', 'Full Licence']
mw = sum(counts[c, 'Full Licence'] for c in mid_labels)
nurses = sum(counts[c, 'Full Licence'] for c in nurse_labels)
latest_atp_year = max(r['cycle_year'] for r in eligible if r['lifecycle_stage'] == stages[2] and r['cycle_year'])
latest = [r for r in eligible if r['lifecycle_stage'] == stages[2] and r['cycle_year'] == latest_atp_year]

tables = []
def table(title, headers, rows):
    tables.append((title, headers, rows))

table('Full-licence summary', ['Classification', 'Records'], [
    ['Registered Nurse (exact category)', rn],
    ['Other named nursing specialties', nurses-rn],
    ['All explicitly classified nurses', nurses],
    ['Midwifery', mw],
    ['Registered Nurse + Midwifery (exact categories)', rn+mw],
    ['All explicitly classified nurses + Midwifery', nurses+mw],
    ['Other / unclassified full-licence records', len(full)-nurses-mw],
    ['All full-licence records', len(full)],
])
table('Lifecycle totals', ['Stage', 'Records', 'Earliest year', 'Latest year'], [
    [s, stage_counts[s], min(r['cycle_year'] for r in eligible if r['lifecycle_stage']==s and r['cycle_year']),
     max(r['cycle_year'] for r in eligible if r['lifecycle_stage']==s and r['cycle_year'])] for s in stages
] + [['All stages: records, not people', len(eligible), '', '']])
cadres = sorted({r['cadre'] for r in eligible})
table('All cadre totals', ['Source cadre', 'Provisional', 'Full licence', 'ATP', 'All records'],
      [[c, *[counts[c,s] for s in stages], sum(counts[c,s] for s in stages)] for c in cadres] +
      [['TOTAL', *[stage_counts[s] for s in stages], len(eligible)]])
latest_counts = Counter(r['cadre'] for r in latest)
table(f'{latest_atp_year} ATP records by cadre', ['Source cadre', 'Records'],
      [[c,n] for c,n in sorted(latest_counts.items())] + [['TOTAL', len(latest)]])
years = sorted({r['cycle_year'] for r in eligible if r['cycle_year'] is not None})
yc = Counter((r['cycle_year'], r['lifecycle_stage']) for r in eligible)
year_rows = [[y, *[yc[y,s] for s in stages], sum(yc[y,s] for s in stages)] for y in years]
year_rows += [['Unknown year', *[yc[None,s] for s in stages], sum(yc[None,s] for s in stages)],
              ['TOTAL', *[stage_counts[s] for s in stages], len(eligible)]]
table('All recorded years', ['Cycle year', 'Provisional', 'Full licence', 'ATP', 'All records'], year_rows)
pc = Counter((r['province'] or 'Unknown / blank', r['lifecycle_stage']) for r in eligible)
table('All recorded provinces', ['Source province', 'Provisional', 'Full licence', 'ATP', 'All records'],
      [[p, *[pc[p,s] for s in stages], sum(pc[p,s] for s in stages)] for p in sorted({p for p,s in pc})] +
      [['TOTAL', *[stage_counts[s] for s in stages], len(eligible)]])
qc = Counter(r['record_quality'] or 'Unspecified' for r in eligible)
table('Data-quality totals', ['Quality category', 'Lifecycle records'], [[q,n] for q,n in sorted(qc.items())] + [['TOTAL', len(eligible)]])

groups = {r['person_group_key'] for r in eligible if r['person_group_key']}
blank_group = sum(not r['person_group_key'] for r in eligible)
future = sum(r['cycle_year'] is not None and r['cycle_year'] > now.year for r in eligible)
full_groups = {r['person_group_key'] for r in full if r['person_group_key']}
full_blank = sum(not r['person_group_key'] for r in full)
table('Identity and reconciliation checks', ['Measure', 'Result'], [
    ['All extracted lifecycle rows', len(facts)],
    ['Included in totals', len(eligible)],
    ['Excluded by official-totals flag', len(facts)-len(eligible)],
    ['Distinct nonblank analytics person groups, all stages', len(groups)],
    ['Rows without an analytics person group, all stages', blank_group],
    ['Distinct nonblank analytics person groups, full licence', len(full_groups)],
    ['Full-licence rows without an analytics person group', full_blank],
    ['Rows with cycle year later than extraction year', future],
    ['Operational NursingProfessional rows (separate table)', operational['NursingProfessional']],
    ['Operational Midwife rows (separate table)', operational['Midwife']],
])

for stage, key in zip(stages, ['clean_provisional_records','clean_full_licence_records','clean_atp_records']):
    assert stage_counts[stage] == snapshot.kpi_summary[key], (stage, 'snapshot mismatch')
assert sum(stage_counts.values()) == len(eligible)
for row in overlay.get('cadre_rows', []):
    assert counts[row['cadre'], stages[0]] == row['provisional_clean']
    assert counts[row['cadre'], stages[1]] == row['full_professional_clean']

source = {
    'extracted_at_png': now.isoformat(), 'source': 'Configured project PostgreSQL database; active Nursing Council analytics snapshot',
    'snapshot_pk': snapshot.pk, 'snapshot_uuid': str(snapshot.snapshot_id),
    'source_file': snapshot.source_file_name, 'source_sha256': snapshot.source_file_hash,
    'workbook_generated_on': str(snapshot.workbook_generated_on), 'snapshot_imported_at': str(snapshot.created_at),
    'snapshot_activated_at': str(snapshot.activated_at), 'verification_overlay_refreshed_at': overlay.get('refreshed_at'),
    'verification_files': {k: {'file_name': v['file_name'], 'sha256': v['sha256']} for k,v in overlay.get('source_files',{}).items()},
    'reconciliation': 'All three stage totals match stored snapshot KPIs; provisional and full licence cadre totals match stored workbook verification overlay.',
}
intro = [
    f"Prepared {now.strftime('%d %B %Y, %I:%M %p')} PNG time. Aggregate management report from the available project database.",
    f"The imported full-licence dataset contains {rn:,} Registered Nurse records and {mw:,} Midwifery records: {rn+mw:,} records in these two categories. Including {nurses-rn:,} additional records classified under nursing specialties gives {nurses+mw:,} nurse and midwifery full-licence records.",
    "These figures are historical record totals, not a verified headcount of unique, currently registered or currently practising people. The available data does not establish that headcount. The report therefore presents the requested totals by their actual record type.",
    f"Source workbook generated {snapshot.workbook_generated_on}; active snapshot imported {snapshot.created_at.strftime('%d %B %Y')}. Extraction today does not make the historical source current to today.",
]
notes = [
    'Full licence is the closest available record category to the requested registered totals. Provisional registrations and ATP renewals are shown separately. Do not add them to full licences to calculate people.',
    'Summary rows overlap: the exact Registered Nurse category is included within all explicitly classified nurses. The two combined subtotals are alternative definitions, not additional categories.',
    'Nursing specialties included are Maternal & Child Health Nurse, Mental Health Nurse, Paediatric Nurse and Enrolled Nurse. Generic Nursing, Nursing Graduand, Nurse Aide and Community Health Worker are not silently reclassified as Registered Nurse. Source categories are retained in the detailed table.',
    'Midwifery classification in the verification workbook includes midwifery, midwife or nurse-midwife qualification text. A person may hold nursing and midwifery qualifications; these category record totals do not prove mutually exclusive people.',
    f'The latest recorded ATP cycle is {latest_atp_year}. Its {len(latest):,} records are year-specific entries, not proof of valid authority on the extraction date; expiry, suspension, death and current registration status have not been verified.',
    f'There are {future:,} records with cycle years after {now.year}. They remain in the historical source totals and need review. Missing and source-labelled province values are retained; province tables are not verified current workforce location counts.',
    f'Across all stages there are {len(groups):,} distinct nonblank analytics person-group keys and {blank_group:,} ungrouped rows. These keys are matching aids, not legal practitioner identifiers; their counts must not be reported as verified registered persons.',
    'The stored cleansing overlay reports 75 potential duplicate full-licence ID groups and 50 provisional ID groups. These are groups flagged for review, not numbers of people to subtract. Exact-row deduplication does not establish unique persons.',
    f'The operational person tables contain {operational["NursingProfessional"]:,} NursingProfessional rows and {operational["Midwife"]:,} Midwife rows. These separate, sparsely populated tables cannot establish the national register total and are not added to the imported totals.',
    'A certified current headcount requires identity reconciliation against legal registration/practitioner identifiers, nurse-midwife overlap handling, and current registration and practising-status verification by the Nursing Council.',
]

doc = Document()
doc.styles['Normal'].font.size = Pt(10)
for sec in doc.sections:
    sec.left_margin = sec.right_margin = Inches(.65)
    sec.footer.paragraphs[0].text = 'Nursing Council | Historical record totals | Not a certified current headcount'
styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name='SmallCell', fontSize=8, leading=10))
story = []
md = []
def paragraph(text):
    doc.add_paragraph(text)
    story.append(Paragraph(escape(text), styles['BodyText']))
    story.append(Spacer(1,5))
    md.extend([text,''])
def heading(text):
    doc.add_heading(text, level=1)
    story.append(Paragraph(escape(text), styles['Heading1']))
    md.extend(['## '+text,''])

heading('PNG Nursing Council — Nurses and Midwives Totals')
for p in intro: paragraph(p)
wb = Workbook()
ws = wb.active
ws.title = 'Read me'
for p in intro + notes: ws.append([p])
ws.column_dimensions['A'].width = 125
for row in ws:
    row[0].alignment = Alignment(wrap_text=True, vertical='top')
    ws.row_dimensions[row[0].row].height = 55

for ix,(title,headers,rows) in enumerate(tables,1):
    heading(title)
    if title == 'All cadre totals': paragraph('All records columns sum lifecycle events, not unique people. Zero means no matching row in this snapshot, not absence of the profession nationally.')
    if title == 'All recorded years': paragraph('Cycle years are source event years. They are not annual counts of the entire registered workforce.')
    dt = doc.add_table(rows=1, cols=len(headers)); dt.style = 'Light Shading Accent 1'
    for c,v in zip(dt.rows[0].cells,headers): c.text=str(v)
    for row in rows:
        for c,v in zip(dt.add_row().cells,row): c.text=f'{v:,}' if isinstance(v,int) else str(v)
    n=len(headers); widths = ([275,224] if n==2 else [179]+[320/(n-1)]*(n-1))
    pr = [[Paragraph(escape(f'{v:,}' if isinstance(v,int) else str(v)),styles['SmallCell']) for v in row] for row in [headers]+rows]
    t=Table(pr,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dce9f2')),('GRID',(0,0),(-1,-1),.35,colors.lightgrey),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]))
    story.extend([t,Spacer(1,10)])
    md += ['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*n)+' |']
    md += ['| '+' | '.join(str(v) for v in row)+' |' for row in rows]+['']
    sheet=wb.create_sheet(f'{ix} {title}'[:31]); sheet.append(headers)
    for row in rows: sheet.append(row)
    sheet.freeze_panes='B2'; sheet.auto_filter.ref=sheet.dimensions
    for cell in sheet[1]: cell.font=Font(bold=True); cell.fill=PatternFill('solid',fgColor='DCE9F2')
    for col in sheet.columns:
        sheet.column_dimensions[col[0].column_letter].width=min(75,max(18,max(len(str(c.value or '')) for c in col)+2))
    for row in sheet.iter_rows(min_row=2):
        for cell in row[1:]:
            if isinstance(cell.value,int): cell.number_format='#,##0'
heading('Definitions and limitations')
for p in notes: paragraph(p)
heading('Source and verification')
for k,v in source.items(): paragraph(k.replace('_',' ').capitalize()+': '+(json.dumps(v) if isinstance(v,dict) else str(v)))
sources=wb.create_sheet('Sources')
for k,v in source.items(): sources.append([k,json.dumps(v) if isinstance(v,dict) else str(v)])
sources.column_dimensions['A'].width=35; sources.column_dimensions['B'].width=100
base=out/'PNG_Nursing_Council_Nurses_and_Midwives_Totals'
doc.save(base.with_suffix('.docx')); wb.save(base.with_suffix('.xlsx'))
base.with_suffix('.md').write_text('\n'.join(md),encoding='utf-8')
base.with_suffix('.json').write_text(json.dumps({'source':source,'tables':[{'title':t,'headers':h,'rows':r} for t,h,r in tables]},indent=2),encoding='utf-8')
def footer(canvas, document):
    canvas.setFont('Helvetica',8)
    canvas.drawString(48,24,'Nursing Council | Historical record totals | '+now.strftime('%d %b %Y'))
    canvas.drawRightString(A4[0]-48,24,str(document.page))
SimpleDocTemplate(str(base.with_suffix('.pdf')),pagesize=A4,leftMargin=48,rightMargin=48,topMargin=38,bottomMargin=40,title='PNG Nursing Council Nurses and Midwives Totals').build(story,onFirstPage=footer,onLaterPages=footer)
print(json.dumps({'output':str(base),'registered_nurse_full_licence_records':rn,'midwifery_full_licence_records':mw,'all_named_nurses_and_midwives':nurses+mw,'latest_atp_year':latest_atp_year,'latest_atp_records':len(latest),'future_year_records':future,'checks':'Stage and cadre reconciliation passed'},indent=2))
