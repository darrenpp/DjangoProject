"""Produce a two-page reporting note and unsent reply from checked captures."""
import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle, NextPageTemplate, PageBreak, Image

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / 'docs/prof_rumsey_dashboard_update_20261130'
D = json.loads((OUT / 'aggregate_evidence.json').read_text(encoding='utf-8'))
assert len(D['screenshots']) == 3 and not D['browser_errors']
STAMP = datetime.fromisoformat(D['captured_at_png']).strftime('%d %B %Y, %H:%M PNG time')
cards = {r['label']: int(r['value'].replace(',', '')) for r in D['dashboard_display_cards']}
old = {'Medical Doctors': 588, 'Nursing Professionals': 1, 'Midwives': 0, 'Allied Health Professionals': 0,
       'Community Health Workers': 11893, 'Nurse Aides': 0, 'Graduands / Provisional Applicants': 1,
       'Verified Facilities': 0, 'PNG Nursing Schools': 20, 'National Institution Refs': 346, 'Overseas Institution Refs': 303}
N = D['office_metrics']['nursing']; M = D['office_metrics']['medical']

def count(scope, dataset):
    rows = D['office_metrics'][scope]['recorded_data']['catalog']
    return next(r['value'] for r in rows if r['dataset'] == dataset)

assert N['metrics']['source_rows'] == N['metrics']['review_pending'] + N['metrics']['duplicates']
assert M['metrics']['source_rows'] == M['metrics']['review_pending'] + M['metrics']['duplicates']
assert sum(r['value'] for r in M['registry']) == M['metrics']['registry_entries']
assert cards['Medical Doctors'] + cards['Community Health Workers'] == M['metrics']['registry_entries']

styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name='Brief', fontName='Helvetica', fontSize=9, leading=12, spaceAfter=7, textColor=colors.HexColor('#14344c')))
styles.add(ParagraphStyle(name='BriefHeading', fontName='Helvetica-Bold', fontSize=11, leading=14, spaceBefore=8, spaceAfter=6, textColor=colors.HexColor('#075c65')))
P = lambda s: Paragraph(escape(s), styles['Brief'])

def table(rows, widths):
    result = Table([[P(str(value)) for value in row] for row in rows], colWidths=widths, repeatRows=1, hAlign='LEFT')
    result.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e5f1f1')),
        ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#c7d5dd')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
    ]))
    return result

def footer(canvas, doc):
    width, _ = canvas._pagesize
    canvas.saveState(); canvas.setFont('Helvetica', 8); canvas.setFillColor(colors.HexColor('#526578'))
    canvas.drawString(32, 19, 'Prepared for Professor Michele Rumsey | current local platform | ' + STAMP)
    canvas.drawRightString(width - 32, 19, str(doc.page)); canvas.restoreState()

portrait = A4; wide = landscape(A4)
doc = BaseDocTemplate(str(OUT / 'Professor_Rumsey_Dashboard_Update_30_Nov_2026.pdf'), pagesize=portrait,
                      title='Current regulatory platform dashboard - 30 November 2026', author='PNG Regulatory Platform')
doc.addPageTemplates([
    PageTemplate(id='summary', pagesize=portrait, frames=[Frame(32, 34, portrait[0]-64, portrait[1]-64, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=footer),
    PageTemplate(id='screenshot', pagesize=wide, frames=[Frame(28, 34, wide[0]-56, wide[1]-60, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=footer),
])
story = [Paragraph('Updated platform dashboard', styles['Title']), P('Prepared for Professor Michele Rumsey. Capture: ' + STAMP + '.'),
         P('The requested general dashboard is attached at full resolution. The comparison below transcribes the earlier image supplied in the email and the current displayed dashboard cards. These are system records and reference counts, not a verified national practising workforce.'),
         table([['Dashboard card', 'Earlier image', 'Current']] + [[label, f'{old[label]:,}', f'{cards[label]:,}'] for label in old], [331, 100, 100]),
         Paragraph('Additional data now visible separately', styles['BriefHeading']),
         table([['Recorded dataset', 'Nursing Council', 'Medical Board'],
                ['Operational / historical import rows', f"{count('nursing','activity'):,}", f"{count('medical','activity'):,}"],
                ['Latest Nursing lifecycle workbook observations', f"{count('nursing','lifecycle'):,}", 'Not applicable'],
                ['Source-review observations', f"{count('nursing','sources'):,}", f"{count('medical','sources'):,}"],
                ['Awaiting source review', f"{N['metrics']['review_pending']:,}", f"{M['metrics']['review_pending']:,}"],
                ['Retained duplicate source rows', f"{N['metrics']['duplicates']:,}", f"{M['metrics']['duplicates']:,}"]], [291, 120, 120]),
         Spacer(1, 7),
         P('Interpretation: the datasets overlap and must not be added together. The small Nursing Professionals card counts its operational registry table; it does not mean that only three nurses are recorded across all imported sources. Zero midwife or facility cards describe those particular master tables, not the absence of midwives or facilities in PNG.'),
         P('The general dashboard currently shows Allied Health twice; both tiles repeat the same measure. Changes from the earlier image are observed display differences, not demonstrated workforce gains or losses. No comparable cleansing-completion percentage is established by these counts.'),
         P('Capture method: current Django views and current local database, rendered in a browser with local assets under an existing authorised administrator. Database extraction used read-only transactions. Analytics reference date: 30 November 2026, PNG time. These images are local platform views, not screenshots from a public production session. No personal records are included and no message has been sent.'),
         NextPageTemplate('screenshot'), PageBreak(), Paragraph('Current general dashboard', styles['Heading1']),
         P('Captured ' + STAMP + '. Full-resolution PNG files are supplied separately for slides and reports.')]
image_path = OUT / '01_Current_General_Dashboard.png'
with PILImage.open(image_path) as im:
    width, height = im.size
scale = min((wide[0]-56)/width, (wide[1]-145)/height)
story.append(Image(str(image_path), width*scale, height*scale))
doc.build(story)

reply = f'''UNSENT REPLY DRAFT
Subject: Updated PNG Regulatory Platform dashboard - 30 November 2026

Dear Professor Rumsey,

Thank you. Please find attached an updated screenshot of the general platform dashboard, captured on {STAMP}, together with a short comparison note. I have also included the separate Nursing Council and Medical Board data-visualisation screenshots for context.

The current general dashboard shows {cards['Medical Doctors']:,} medical doctor records, {cards['Community Health Workers']:,} community health worker records and {cards['PNG Nursing Schools']:,} PNG nursing schools. The Nursing Professionals card shows {cards['Nursing Professionals']:,} entries in that particular operational registry table; it is not the full imported nursing dataset.

The Nursing Council data-visualisation view separately shows {count('nursing','activity'):,} operational/historical import rows and {count('nursing','lifecycle'):,} observations in the selected lifecycle workbook. Medical Board shows {count('medical','activity'):,} operational/historical import rows and {count('medical','sources'):,} source-review observations, including {M['metrics']['review_pending']:,} awaiting review and {M['metrics']['duplicates']:,} retained duplicate rows.

These datasets overlap and should not be added together as a workforce headcount. The images show the current local platform and its recorded data; they do not establish current national practising totals or a new cleansing-completion percentage.

Kind regards,
Darren
'''
(OUT / 'Reply_to_Professor_Rumsey.txt').write_text(reply, encoding='utf-8')
files = ['Professor_Rumsey_Dashboard_Update_30_Nov_2026.pdf', '01_Current_General_Dashboard.png',
         '02_Nursing_All_Recorded_Data.png', '03_Medical_All_Recorded_Data.png', 'Reply_to_Professor_Rumsey.txt']
with zipfile.ZipFile(OUT / 'Professor_Rumsey_Updated_Screenshots_30_Nov_2026.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for filename in files:
        archive.write(OUT / filename, arcname=filename)
(OUT / 'checksums.json').write_text(json.dumps({name:hashlib.sha256((OUT/name).read_bytes()).hexdigest() for name in files}, indent=2), encoding='utf-8')
print(json.dumps({'captured': STAMP, 'files': files, 'checks': 'Source-review totals and Medical Board dashboard counts reconcile; three browser screenshots; no browser script errors.'}, indent=2))
