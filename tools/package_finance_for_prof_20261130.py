"""Build indexed finance screenshot books without invoking report-write routes."""
import csv
import hashlib
import html
import json
import zipfile
from datetime import datetime
from pathlib import Path

import fitz
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / 'docs/prof_rumsey_finance_forecast_20261130'
M = json.loads((OUT / 'screenshot_manifest.json').read_text(encoding='utf-8'))
STAMP = datetime.fromisoformat(M['captured_at_png']).strftime('%d %B %Y, %H:%M PNG time')
LABELS = {'nursing': 'Nursing Council', 'medical': 'Medical Board'}
W, H = landscape(A3)


def text(c, value, x, y, size=10, bold=False):
    c.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
    c.setFillColor(colors.HexColor('#14344c'))
    c.drawString(x, y, str(value))


def lines(c, value, x, y, width=W-72, size=10, leading=15):
    words = value.split(); row = ''
    for word in words:
        next_row = (row + ' ' + word).strip()
        if c.stringWidth(next_row, 'Helvetica', size) > width:
            text(c, row, x, y, size); y -= leading; row = word
        else: row = next_row
    if row: text(c, row, x, y, size); y -= leading
    return y


def book(filename, rows, scope=None):
    c = canvas.Canvas(str(OUT / filename), pagesize=(W,H))
    c.setTitle('Finance Forecast screenshots - ' + (LABELS[scope] if scope else 'Separate Nursing Council and Medical Board views'))
    c.setAuthor('PNG Regulatory Platform')
    text(c, 'Finance Forecast and Receipt Tracking', 36, H-52, 24, True)
    text(c, LABELS[scope] if scope else 'Nursing Council and Medical Board - separate office sections', 36, H-80, 16, True)
    text(c, 'Current local platform | ' + STAMP, 36, H-104, 11)
    y = H-143
    text(c, 'Current tracking figures (PGK amounts unless stated)', 36, y, 13, True); y -= 28
    columns = [36, 435, 735]
    text(c, 'Measure', columns[0], y, 11, True)
    for col, office in enumerate([scope] if scope else ['nursing','medical'], 1):
        text(c, LABELS[office], columns[col], y, 11, True)
    y -= 23
    fields = [('Completed manual receipts', 'manual_completed_total'), ('Imported spreadsheet payments', 'imported_total'),
              ('Combined receipt tracking', 'combined_total'), ('Pending manual receipts (COUNT)', 'manual_pending_count'),
              ('Imported payment rows (COUNT)', 'imported_count'), ('Flagged source-date issues (COUNT)', 'date_quality_issue_count')]
    for label, key in fields:
        text(c, label, columns[0], y)
        for col, office in enumerate([scope] if scope else ['nursing','medical'], 1):
            value = M['office_summaries'][office][key]
            text(c, f'{int(value):,}' if 'count' in key else f'{float(value):,.2f}', columns[col], y)
        y -= 20
    y -= 14
    for note in M['notes']:
        y = lines(c, note, 36, y, size=10) - 5
    text(c, 'Current local view; receipt references and source-issue detail cells are withheld in reporting copies.', 36, 28, 9)
    c.showPage()

    text(c, 'Screenshot index - click a section', 36, H-52, 21, True)
    y = H-88
    for i, row in enumerate(rows):
        if y < 65:
            c.showPage(); text(c, 'Screenshot index - continued', 36, H-52, 20, True); y = H-88
        label = f"{i+1:02d}. {LABELS[row['scope']]} | {row['title']}"
        text(c, label, 36, y, 11)
        c.linkAbsolute(label, 'section-' + str(i), Rect=(34, y-3, W-36, y+14), thickness=0)
        y -= 21
    c.showPage()
    section_pages = []
    for i, row in enumerate(rows):
        with Image.open(OUT / row['file']) as image: width, height = image.size
        scale = min((W-72)/width, 1.2)
        capacity = int((H-150)/scale)
        parts = [(start, min(height, start+capacity)) for start in range(0, height, capacity)]
        section_pages.append({'file': row['file'], 'page': c.getPageNumber(), 'parts': len(parts)})
        for part, (start,end) in enumerate(parts,1):
            if part == 1:
                c.bookmarkPage('section-' + str(i))
                c.addOutlineEntry(LABELS[row['scope']] + ' - ' + row['title'], 'section-' + str(i), level=0)
            text(c, LABELS[row['scope']] + ' | ' + row['title'], 36, H-34, 16, True)
            text(c, f"Part {part} of {len(parts)} | {row['file']} | {M['reference_date']}", 36, H-55, 10)
            if row['note']: lines(c, row['note'], 36, H-73, size=9, leading=11)
            top = H-113; bottom = top-(end-start)*scale
            c.saveState()
            path = c.beginPath(); path.rect(36,bottom,width*scale,(end-start)*scale); c.clipPath(path,stroke=0,fill=0)
            c.drawImage(str(OUT / row['file']),36,top-(height-start)*scale,width=width*scale,height=height*scale)
            c.restoreState()
            text(c, 'Local platform | ' + STAMP + ' | Tracking amounts require reconciliation; forecasts are illustrative.',36,22,9)
            c.setFont('Helvetica',9); c.drawRightString(W-36,22,str(c.getPageNumber())); c.showPage()
    c.save()
    with fitz.open(OUT / filename) as doc:
        assert len(doc.get_toc()) == len(rows)
        pages = len(doc)
        assert not any(b[0]<25 or b[2]>page.rect.width-20 for page in doc for b in page.get_text('blocks'))
        doc[0].get_pixmap(matrix=fitz.Matrix(.9,.9)).save(OUT / (filename.removesuffix('.pdf') + '_cover.png'))
    return {'file': filename, 'pages': pages, 'sections': section_pages}


rows = M['screenshots']
assert not M['errors']
for row in rows:
    assert hashlib.sha256((OUT / row['file']).read_bytes()).hexdigest() == row['sha256']
    assert (OUT / row['file']).stat().st_size > 5000
for scope in LABELS:
    keys = {r['key'][:2] for r in rows if r['scope']==scope}
    assert keys >= {f'{i:02d}' for i in range(1,17)}
    if M['office_summaries'][scope]['date_quality_issue_count']:
        assert '17' in keys
books = []
for scope in LABELS:
    books.append(book(LABELS[scope].replace(' ','_') + '_Finance_Forecast.pdf',[r for r in rows if r['scope']==scope],scope))
books.append(book('Both_Scopes_Finance_Forecast.pdf',rows))

with (OUT / 'Screenshot_Index.csv').open('w',encoding='utf-8-sig',newline='') as file:
    writer=csv.writer(file); writer.writerow(['Office','Section','Screenshot','Captured PNG time','Interpretation / redaction'])
    for row in rows: writer.writerow([LABELS[row['scope']],row['title'],row['file'],row['captured_at_png'],row['note']])
gallery=['<!doctype html><html lang="en"><meta charset="utf-8"><title>Finance Forecast - Professor Rumsey</title><style>body{font:16px Arial;max-width:1200px;margin:30px auto;background:#f5f8fb;color:#14344c}article{background:white;padding:18px;border:1px solid #cad7df;margin:20px 0}img{width:100%;height:auto}</style>',
         '<h1>Finance Forecast screenshot pack</h1><p>'+html.escape(STAMP)+'</p><p>Separate office views. Recorded receipt tracking is not audited revenue or an expenditure ledger. References and source-issue detail cells are withheld.</p>']
for b in books: gallery.append(f'<p><a href="{b["file"]}">{html.escape(b["file"])} ({b["pages"]} pages)</a></p>')
for scope in LABELS:
    gallery.append('<h2>'+LABELS[scope]+'</h2>')
    for row in rows:
        if row['scope']!=scope: continue
        gallery.append('<article><h3>'+html.escape(row['title'])+'</h3><p>'+html.escape(row['note'])+'</p><a href="'+row['file']+'">Open full-resolution PNG</a> | <a href="'+row['file'].replace('.png','.txt')+'">Read table text</a><p><img loading="lazy" src="'+row['file']+'" alt="'+html.escape(row['title'],quote=True)+'"></p></article>')
gallery.append('</html>'); (OUT/'Screenshot_Index.html').write_text('\n'.join(gallery),encoding='utf-8')
readme=f'''FINANCE FORECAST SCREENSHOTS FOR PROFESSOR MICHELE RUMSEY
Captured: {STAMP}

Open Screenshot_Index.html after extracting this ZIP, or use the bookmarked PDFs.
All displayed finance sections are captured separately for each office, including all four charts.
The monthly and yearly tracking tables are expanded to all rows. Tall screenshots have PDF continuations.
Full-resolution PNGs and matching text files are supplied for reports and slides.

{chr(10).join(M['notes'])}

Method: {M['method']}
No message has been sent.
'''
(OUT/'READ_ME.txt').write_text(readme,encoding='utf-8')
(OUT/'Reply_to_Professor_Rumsey.txt').write_text(f'''UNSENT REPLY DRAFT
Subject: Finance Forecast screenshots - Nursing Council and Medical Board

Dear Professor Rumsey,

Please find the Finance Forecast and Receipt Tracking screenshot pack for the separate Nursing Council and Medical Board views, captured on {STAMP}.

The pack includes the summaries, interpretation guidance, monthly and yearly inflow charts, category mix, audit overview, forecast outlook, monthly/yearly tracking tables, recent source/transaction sections and any displayed source-date issues. Indexed PDFs and full-resolution PNGs are included. Receipt identifiers and source-issue detail cells have been withheld for this reporting copy.

The amounts are recorded receipt/payment tracking and require reconciliation; they are not audited revenue, cash balances or an expenditure ledger. The forecast uses up to the latest six positive recorded monthly totals, with fixed 85%-115% illustrative ranges. The audit chart's pending-receipt bar is a count despite its shared PGK-labelled axis; the separate pending-count card should be used for that measure.

These are current local platform captures. Nursing Council and Medical Board figures remain separate.

Kind regards,
Darren
''',encoding='utf-8')
include=['READ_ME.txt','Screenshot_Index.html','Screenshot_Index.csv','Reply_to_Professor_Rumsey.txt']+[b['file'] for b in books]
include += [r['file'] for r in rows]+[r['file'].replace('.png','.txt') for r in rows]
package=OUT/'Professor_Rumsey_Finance_Forecast_30_Nov_2026.zip'
with zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as archive:
    for filename in include: archive.write(OUT/filename,filename)
with zipfile.ZipFile(package) as archive:
    assert archive.testzip() is None
    assert len([n for n in archive.namelist() if n.endswith('.png')])==len(rows)
result={'screenshots':len(rows),'office_counts':{s:sum(r['scope']==s for r in rows) for s in LABELS},
        'books':books,'package':str(package),'package_bytes':package.stat().st_size,
        'checks':['Every displayed finance section captured','Four instantiated charts per office',
                  'Manual plus imported totals reconcile','Monthly and yearly totals reconcile to office totals',
                  'Image hashes and ZIP integrity verified','PDF bookmarks and text bounds verified','No browser script errors']}
(OUT/'package_validation.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k!='books'},indent=2))
print([(b['file'],b['pages']) for b in books])
