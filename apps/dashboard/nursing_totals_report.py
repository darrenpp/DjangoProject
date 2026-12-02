"""Nursing Council aggregate totals, with explicit separation of ATP and licences."""
from collections import Counter
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .access import can_manage_regulatory_operations, is_nursing_council_staff
from .nursing_analytics import active_nursing_analytics_snapshot

STAGES = ('Provisional Licence', 'Full Licence', 'Authority to Practice')
TITLE = 'Nurses and Midwives Totals'
MIME = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
}
LIMITATION = ('These are historical record totals, not a verified headcount of unique, currently registered '
              'or currently practising people. Provisional, full-licence and ATP records must not be added '
              'together as people. Repeat renewals and nursing/midwifery overlap require identity and status verification.')


class NoNursingSnapshot(ValueError):
    pass


def build_nursing_totals_payload():
    snapshot = active_nursing_analytics_snapshot()
    if snapshot is None:
        raise NoNursingSnapshot('No active Nursing Council dataset is available. Import and activate a verified snapshot before generating this report.')
    # One query supplies all totals so tables reconcile even while other records change.
    all_rows = list(snapshot.lifecycle_facts.values(
        'cadre', 'lifecycle_stage', 'cycle_year', 'province', 'record_quality',
        'include_in_official_totals', 'person_group_key', 'source_workbook', 'source_sheet'))
    rows = [r for r in all_rows if r['include_in_official_totals']]
    now = timezone.localtime(timezone.now(), ZoneInfo('Pacific/Port_Moresby'))
    counts = Counter((r['cadre'], r['lifecycle_stage']) for r in rows)
    rn = counts['Registered Nurse', 'Full Licence']
    mw = counts['Midwifery', 'Full Licence'] + counts['Midwife', 'Full Licence']
    specialty = sum(counts[c, 'Full Licence'] for c in (
        'Maternal & Child Health Nurse', 'Mental Health Nurse', 'Paediatric Nurse', 'Enrolled Nurse'))
    full = sum(r['lifecycle_stage'] == 'Full Licence' for r in rows)
    atp_midwives = [r for r in rows if r['lifecycle_stage'] == 'Authority to Practice' and r['cadre'] == 'Midwife']
    mid_years = Counter(r['cycle_year'] for r in atp_midwives)
    current_midwives = mid_years[now.year]
    sections = []

    def section(title, headers, data, notes=()):
        sections.append({'title': title, 'headers': headers, 'rows': data, 'notes': list(notes)})

    section('Full-licence summary', ['Classification', 'Records'], [
        ['Registered Nurse (exact category)', rn], ['Other named nursing specialties', specialty],
        ['All explicitly classified nurses', rn + specialty], ['Midwifery', mw],
        ['Registered Nurse + Midwifery (exact categories)', rn + mw],
        ['All explicitly classified nurses + Midwifery', rn + specialty + mw],
        ['Other / unclassified full-licence records', full-rn-specialty-mw], ['All full-licence records', full]],
        ['Summary subtotals overlap and must not be added together.'])
    section('Midwife ATP total — explanation and source', ['ATP year', 'Midwife records'],
            [[str(y) if y is not None else 'Unknown year', mid_years[y]]
             for y in sorted(mid_years, key=lambda y: (y is None, y or 0))] + [['TOTAL', len(atp_midwives)]], [
        f'The {len(atp_midwives):,} Midwife ATP records are accumulated across the listed years, not the full-licence register total. The dashboard labels this measure “Midwife ATP Cadre”.',
        'Only years with matching included records are listed. An omitted year does not prove that no midwives were practising.'])
    source_counts = Counter((r['source_workbook'] or 'Not recorded', r['source_sheet'] or 'Not recorded') for r in atp_midwives)
    section('Midwife ATP source sheets', ['Source workbook', 'Source sheet', 'Records'],
            [[w,s,n] for (w,s),n in sorted(source_counts.items())] + [['TOTAL','',len(atp_midwives)]],
            [f'Source lineage is retained from the active analytics workbook: {snapshot.source_file_name}. Workbook date: {snapshot.workbook_generated_on or "Not recorded"}.'])
    section('How the midwifery figures differ', ['Measure', 'Records', 'Meaning'], [
        ['Historical Midwife ATP', len(atp_midwives), 'May include repeat renewals across years.'],
        ['Midwifery full licence', mw, 'Separate full-licence record category.'],
        [f'{now.year} Midwife ATP', current_midwives, 'Subset of the historical ATP total; do not add again.']], [
        f'Neither {len(atp_midwives):,} ATP records nor {mw:,} full-licence records is a confirmed current headcount of individual midwives. They must not be added together.',
        f'The {current_midwives:,} ATP records for {now.year} are entries in this dataset, not proof of valid authority today.'])
    stage_counts = Counter(r['lifecycle_stage'] for r in rows)
    section('Lifecycle totals', ['Stage', 'Records'], [[s,stage_counts[s]] for s in sorted(stage_counts)] + [['TOTAL — records, not people',len(rows)]])
    # Retain unexpected stages explicitly instead of silently dropping imported rows.
    stages = list(STAGES) + sorted(set(stage_counts)-set(STAGES))
    for title, field, label in [('All cadre totals','cadre','Source cadre'),
                                 ('All recorded years','cycle_year','Cycle year'),
                                 ('All recorded provinces','province','Source province')]:
        grouped = Counter((r[field],r['lifecycle_stage']) for r in rows)
        keys = sorted({r[field] for r in rows}, key=lambda x: (x is None, x if x is not None else ''))
        data = [[str(k) if k not in (None,'') else 'Unknown / blank',
                 *[grouped[k,s] for s in stages], sum(grouped[k,s] for s in stages)] for k in keys]
        data.append(['TOTAL', *[stage_counts[s] for s in stages],len(rows)])
        section(title,[label,*stages,'All records'],data,
                ['Totals are lifecycle records, not unique people. Source years and locations may require review.'])
    current = Counter(r['cadre'] for r in rows if r['lifecycle_stage']=='Authority to Practice' and r['cycle_year']==now.year)
    section(f'{now.year} ATP records by cadre',['Source cadre','Records'],
            [[c,n] for c,n in sorted(current.items())]+[['TOTAL',sum(current.values())]])
    quality = Counter(r['record_quality'] or 'Unspecified' for r in rows)
    section('Data-quality totals',['Quality category','Records'],[[q,n] for q,n in sorted(quality.items())]+[['TOTAL',len(rows)]])
    section('Identity and reconciliation checks',['Measure','Result'],[
        ['All snapshot rows',len(all_rows)],['Included in report',len(rows)],
        ['Excluded by official-totals flag',len(all_rows)-len(rows)],
        ['Distinct nonblank analytics matching groups',len({r['person_group_key'] for r in rows if r['person_group_key']})],
        ['Rows without a matching group',sum(not r['person_group_key'] for r in rows)],
        ['Future-year rows requiring review',sum(r['cycle_year'] is not None and r['cycle_year']>now.year for r in rows)]],
        ['Analytics matching groups are not legal practitioner identifiers or certified headcounts.',
         'Only rows marked for inclusion in official totals are counted. Excluded rows can explain differences from dashboard widgets.'])
    return {'generated_at': now, 'title': TITLE, 'intro':[
        f'Full-licence records: {rn:,} Registered Nurse and {mw:,} Midwifery; combined {rn+mw:,}. Including {specialty:,} additional nursing specialty records gives {rn+mw+specialty:,}.',
        f'Midwife ATP: {len(atp_midwives):,} historical records, including {current_midwives:,} for {now.year}. These are separate from full licences.',
        LIMITATION,
        f'Source workbook date: {snapshot.workbook_generated_on or "Not recorded"}. Generating this report today does not make the historical source current to today.',
    ], 'sections':sections, 'limitations':[
        LIMITATION,
        'Nursing specialties include maternal and child health, mental health, paediatric and enrolled nurses. Generic Nursing, graduands, nurse aides and community health workers remain separate source categories.',
        'Midwifery classification can include nurse-midwife qualifications. A person may appear in both nursing and midwifery records.',
        'A current headcount requires verified legal identifiers, resolved duplicates and current expiry, suspension and deceased status. Future years and unknown locations remain visible for review.',
        'This report covers the active imported Nursing Council analytics snapshot; separate operational person tables are not added to imported totals.',
    ], 'sources':[
        ['Generated (PNG time)',now.isoformat()], ['Source workbook',snapshot.source_file_name],
        ['Workbook date',str(snapshot.workbook_generated_on or 'Not recorded')],
        ['Snapshot ID',str(snapshot.snapshot_id)],['Source SHA256',snapshot.source_file_hash],
        ['Imported at',str(snapshot.created_at)],['Activated at',str(snapshot.activated_at)],
        ['Method','Active snapshot; included rows; ATP stage = Authority to Practice and cadre = Midwife. No headcount inferred.'],
    ]}


def render_nursing_totals(payload, output_format):
    """Render the same tables and notes in every format; return file bytes."""
    buffer = BytesIO()
    sections = payload['sections'] + [
        {'title':'Definitions and limitations','headers':[], 'rows':[], 'notes':payload['limitations']},
        {'title':'Source and verification','headers':['Source item','Value'],'rows':payload['sources'],'notes':[]}]
    from .nursing_report_coverage import build_nursing_source_coverage, nursing_table_rows, HEADERS
    coverage = build_nursing_source_coverage()
    sections.append({'title': 'Nursing source coverage appendix', 'headers': HEADERS, 'rows': nursing_table_rows(coverage), 'notes': [coverage['note']]})
    heading = 'PAPUA NEW GUINEA NURSING COUNCIL'
    logo = Path(settings.BASE_DIR) / 'static/img/nursing_council/Nursing_Council_Logo.jpeg'
    if output_format == 'docx':
        from docx import Document
        from docx.shared import Inches, Pt
        from docx.oxml import OxmlElement
        doc = Document(); doc.styles['Normal'].font.size=Pt(10)
        if logo.exists(): doc.add_picture(str(logo),width=Inches(.65))
        doc.add_paragraph(heading,'Title'); doc.add_paragraph('OFFICE OF THE REGISTRAR')
        doc.add_heading(payload['title'],0)
        for text in payload['intro']: doc.add_paragraph(text)
        for s in sections:
            doc.add_heading(s['title'],1)
            for text in s['notes']: doc.add_paragraph(text)
            if not s['headers']: continue
            t=doc.add_table(rows=1,cols=len(s['headers'])); t.style='Light Shading Accent 1'
            for c,v in zip(t.rows[0].cells,s['headers']): c.text=str(v)
            t.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
            for row in s['rows']:
                for c,v in zip(t.add_row().cells,row): c.text=f'{v:,}' if isinstance(v,int) else str(v)
        doc.sections[0].footer.paragraphs[0].text='Historical record totals — not a certified current headcount'
        doc.save(buffer)
    elif output_format == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font
        wb=Workbook(); ws=wb.active; ws.title='Read me'
        for text in [heading,'OFFICE OF THE REGISTRAR',payload['title'],*payload['intro']]: ws.append([text])
        for i,s in enumerate(sections,1):
            ws=wb.create_sheet(f'{i} {s["title"]}'[:31])
            if s['headers']:
                ws.append(s['headers'])
                for row in s['rows']: ws.append(row)
                ws.freeze_panes='B2'
                ws.auto_filter.ref=ws.dimensions
            for text in s['notes']: ws.append([text])
        for ws in wb:
            for col in ws.columns: ws.column_dimensions[col[0].column_letter].width=60 if col[0].column==1 else 30
            for row in ws:
                for cell in row:
                    # Source workbook metadata is untrusted text, never an Excel formula.
                    if cell.data_type=='f': cell.data_type='s'
                    cell.alignment=Alignment(wrap_text=True,vertical='top')
                ws.row_dimensions[row[0].row].height=45
            for cell in ws[1]: cell.font=Font(bold=True)
        wb.save(buffer)
    elif output_format == 'pdf':
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, Image
        styles=getSampleStyleSheet(); styles.add(ParagraphStyle(name='Cell',fontSize=8,leading=10))
        def p(text,style='BodyText'): return Paragraph(escape(str(text)),styles[style])
        story=[]
        if logo.exists(): story.append(Image(str(logo),width=48,height=48,kind='proportional'))
        story += [p(heading,'Heading1'),p('OFFICE OF THE REGISTRAR'),p(payload['title'],'Title')]
        story += [p(t) for t in payload['intro']]
        for s in sections:
            story.append(p(s['title'],'Heading1')); story += [p(t) for t in s['notes']]
            if not s['headers']: continue
            n=len(s['headers']); widths=[190]+[309/(n-1)]*(n-1)
            data=[[p(f'{v:,}' if isinstance(v,int) else v,'Cell') for v in row] for row in [s['headers'],*s['rows']]]
            t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
            t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dce9f2')),('GRID',(0,0),(-1,-1),.35,colors.lightgrey),('VALIGN',(0,0),(-1,-1),'TOP')]))
            story.extend([t,Spacer(1,8)])
        def footer(canvas,doc):
            canvas.setFont('Helvetica',8); canvas.drawString(48,24,'Nursing Council | Historical record totals'); canvas.drawRightString(A4[0]-48,24,str(doc.page))
        SimpleDocTemplate(buffer,pagesize=A4,leftMargin=48,rightMargin=48,topMargin=38,bottomMargin=40,title=TITLE).build(story,onFirstPage=footer,onLaterPages=footer)
    else:
        raise ValueError('Unsupported report format')
    return buffer.getvalue()


@login_required
@require_GET
def export_nursing_totals(request, output_format):
    if not (is_nursing_council_staff(request.user) and can_manage_regulatory_operations(request.user)):
        raise Http404('Report not available')
    if output_format not in MIME:
        raise Http404('Report format not available')
    try:
        payload=build_nursing_totals_payload()
    except NoNursingSnapshot as exc:
        return HttpResponse(str(exc),status=409,content_type='text/plain')
    content=render_nursing_totals(payload,output_format)
    filename=f'PNG_Nursing_Council_Nurses_and_Midwives_Totals_{payload["generated_at"]:%Y%m%d}.{output_format}'
    # Reuse the governed Nursing Council registered-nurses report family.
    from .views import _store_generated_report
    _store_generated_report(request,report_key='registered_nurses',scope='nursing',title=TITLE,
                            filename=filename,content=content,content_type=MIME[output_format])
    response=HttpResponse(content,content_type=MIME[output_format])
    response['Content-Disposition']=f'attachment; filename="{filename}"'
    response['Cache-Control']='private, no-store'
    return response
