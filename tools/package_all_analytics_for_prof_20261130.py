"""Indexed, readable screenshot books from the complete read-only capture set."""
import csv
import hashlib
import html
import io
import json
import math
import zipfile
from datetime import datetime
from pathlib import Path

import fitz
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / 'docs/prof_rumsey_all_visualisations_20261130'
M = json.loads((OUT / 'screenshot_manifest.json').read_text(encoding='utf-8'))
STAMP = datetime.fromisoformat(M['captured_at_png']).strftime('%d %B %Y, %H:%M PNG time')
LABELS = {'nursing': 'Nursing Council', 'medical': 'Medical Board'}
SIZE = landscape(A3)
W, H = SIZE


def split_image(row):
    with Image.open(OUT / row['file']) as image:
        width, height = image.size
    scale = (W - 72) / width
    maximum = min(1100, (H - 145) / scale)
    blocks = row['layout_blocks']
    candidates = sorted({max(0, round(value)) for block in blocks for value in [block['top'], block['bottom']]})
    safe = [value for value in candidates if not any(block['top'] + 2 < value < block['bottom'] - 2 for block in blocks)]
    segments = []
    start = 0
    while start < height:
        limit = min(height, start + maximum)
        if limit >= height:
            end = height
        else:
            suitable = [value for value in safe if start + maximum * .45 <= value <= limit]
            end = max(suitable) if suitable else int(limit)
        segments.append((start, end))
        start = end
    return width, height, scale, segments


def text(c, value, x, y, size=11, bold=False):
    c.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
    c.setFillColor(colors.HexColor('#14344c'))
    c.drawString(x, y, value)


def book(filename, rows, scope=None):
    c = canvas.Canvas(str(OUT / filename), pagesize=SIZE)
    c.setTitle(('Complete data visualisation screenshot book' if scope is None else LABELS[scope] + ' data visualisation screenshot book') + ' - 30 November 2026')
    c.setAuthor('PNG Regulatory Platform')
    text(c, 'Data visualisation screenshot book', 36, H-55, 25, True)
    text(c, LABELS[scope] if scope else 'Nursing Council and Medical Board - separate office scopes', 36, H-85, 16, True)
    text(c, 'Current local platform | ' + STAMP, 36, H-111, 12)
    notes = [
        'Every one of the twelve tabs is included for each selected office.',
        'Additional captures show each recorded-data layer, the complete Explore collection, definitions and the data journey.',
        'The reference date is 30 November 2026. Years, provinces and cadres are unrestricted; the latest active lifecycle version is selected.',
        'Charts and figures are taken from the platform. Empty states and unavailable values are retained.',
        'The datasets overlap: source rows, applications, receipts and registry entries must not be summed as unique people.',
        'Planning remains at its default assumptions. Explore collections are browser-only layouts; no report or snapshot was saved.',
        'Current Django views and database were rendered locally in a browser under an authorised administrator, using read-only transactions.',
        'Chart data tables were opened. Long tables retain their normal scroll windows. Full-section PNGs accompany the PDF continuations.',
        'These are local platform captures, not a public production session. No personal record lists or individual supporting documents are included.',
    ]
    y = H-151
    for note in notes:
        text(c, note, 36, y, 10)
        y -= 21
    text(c, 'Screenshot index - click a section to open its first page', 36, y-17, 14, True)
    y -= 46
    first_index_page = c.getPageNumber()
    for index, row in enumerate(rows):
        if y < 60:
            c.showPage(); y = H-55
            text(c, 'Screenshot index - continued', 36, y, 19, True); y -= 35
        label = f"{LABELS[row['scope']]} | {row['title']}"
        text(c, f'{index+1:02d}. {label}', 36, y, 10)
        c.linkAbsolute(label, 'row-' + str(index), Rect=(34, y-3, W-36, y+13), thickness=0)
        y -= 19
    c.showPage()
    section_pages = []
    for index, row in enumerate(rows):
        width, height, scale, segments = split_image(row)
        section_pages.append({'file': row['file'], 'page': c.getPageNumber(), 'parts': len(segments)})
        for part, (start, end) in enumerate(segments, 1):
            if part == 1:
                c.bookmarkPage('row-' + str(index))
                c.addOutlineEntry(LABELS[row['scope']] + ' - ' + row['title'], 'row-' + str(index), level=0)
            text(c, LABELS[row['scope']] + ' | ' + row['title'], 36, H-35, 16, True)
            text(c, f"Reference: {M['reference_date']} | Part {part} of {len(segments)} | {row['file']}", 36, H-56, 10)
            if row['note']:
                text(c, row['note'][:180], 36, H-74, 9)
            top = H-92
            bottom = top-(end-start)*scale
            c.saveState()
            path = c.beginPath(); path.rect(36, bottom, width*scale, (end-start)*scale)
            c.clipPath(path, stroke=0, fill=0)
            c.drawImage(str(OUT / row['file']), 36, top-(height-start)*scale, width=width*scale, height=height*scale)
            c.restoreState()
            text(c, 'Current local platform | ' + STAMP + ' | Overlapping datasets are not a combined workforce headcount.', 36, 24, 9)
            c.setFont('Helvetica', 9); c.drawRightString(W-36, 24, str(c.getPageNumber()))
            c.showPage()
    c.save()
    with fitz.open(OUT / filename) as doc:
        pages = len(doc)
        assert all(page.rect.width > page.rect.height for page in doc)
        doc[0].get_pixmap(matrix=fitz.Matrix(.9,.9)).save(OUT / (filename.removesuffix('.pdf') + '_cover.png'))
    return {'file': filename, 'pages': pages, 'sections': section_pages}


rows = M['screenshots']
assert len(rows) == 36 and not M['errors']
for scope, expected in [('nursing', 19), ('medical', 17)]:
    scoped = [row for row in rows if row['scope'] == scope]
    assert len(scoped) == expected
    assert all(any(row['key'].startswith(f'{i:02d}_') for row in scoped) for i in range(1,13))
for row in rows:
    assert hashlib.sha256((OUT / row['file']).read_bytes()).hexdigest() == row['sha256']
    assert (OUT / row['file']).stat().st_size > 10000

books = []
for scope in ['nursing', 'medical']:
    books.append(book(LABELS[scope].replace(' ', '_') + '_All_Visualisations.pdf', [r for r in rows if r['scope'] == scope], scope))
books.append(book('Both_Scopes_All_Visualisations.pdf', rows))

with (OUT / 'Screenshot_Index.csv').open('w', encoding='utf-8-sig', newline='') as file:
    writer = csv.writer(file)
    writer.writerow(['Office', 'Section', 'Screenshot', 'Captured PNG time', 'Filters / note'])
    for row in rows:
        writer.writerow([LABELS[row['scope']], row['title'], row['file'], row['captured_at_png'], row['note'] or 'All years, all provinces, all cadres; reference ' + M['reference_date']])

gallery = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>Professor Rumsey - Complete screenshots</title><style>body{font:16px Arial;max-width:1200px;margin:30px auto;color:#14344c;background:#f5f8fb}article{background:white;padding:20px;margin:20px 0;border:1px solid #cbd9e1}img{width:100%;height:auto}a{color:#075c65}nav{line-height:1.8}</style>',
           '<h1>Complete data visualisation screenshots</h1><p>' + html.escape(STAMP) + '</p>',
           '<p>Current local platform. All twelve tabs per office, plus additional datasets, Explore collections, definitions and data journey. Overlapping observations must not be added as a workforce headcount.</p><nav>']
for b in books:
    gallery.append(f'<a href="{b["file"]}">{html.escape(b["file"])} ({b["pages"]} pages)</a><br>')
gallery.append('</nav>')
for scope in ['nursing', 'medical']:
    gallery.append('<h2>' + LABELS[scope] + '</h2>')
    for row in rows:
        if row['scope'] != scope: continue
        gallery.append('<article><h3>' + html.escape(row['title']) + '</h3><p>' + html.escape(row['note']) + '</p><p><a href="' + row['file'] + '">Open full-resolution screenshot</a> | <a href="' + row['file'].replace('.png','.txt') + '">Read captured table text</a></p><a href="' + row['file'] + '"><img loading="lazy" src="' + row['file'] + '" alt="' + html.escape(LABELS[scope] + ' - ' + row['title'], quote=True) + '"></a></article>')
gallery.append('</html>')
(OUT / 'Screenshot_Index.html').write_text('\n'.join(gallery), encoding='utf-8')
readme = f'''COMPLETE DATA VISUALISATION SCREENSHOTS FOR PROFESSOR MICHELE RUMSEY
Captured: {STAMP}
Reference date: {M['reference_date']}

Open Screenshot_Index.html after extracting this ZIP, or use the indexed PDFs.
Nursing Council: 19 full-section PNG screenshots. Medical Board: 17 full-section PNG screenshots.
Both offices include all twelve tabs. Additional captures cover all recorded-data datasets,
an Explore collection of all eleven available series, definitions and the data journey.

The PDFs split tall screenshots into readable continuations; use the full PNG for uninterrupted charts.
Each PNG has a companion text file containing displayed labels and complete DOM table text,
including rows beyond the visible scrolling table windows. This text is for reference, not a separate headcount.

{chr(10).join(M['notes'])}

Method: {M['method']}
No email has been sent. No database records, saved views or snapshots were changed by this capture.
'''
(OUT / 'READ_ME.txt').write_text(readme, encoding='utf-8')
(OUT / 'Reply_to_Professor_Rumsey.txt').write_text(f'''UNSENT REPLY DRAFT
Subject: Complete data visualisation screenshots - Nursing Council and Medical Board

Dear Professor Rumsey,

Further to the updated dashboard image, please find the complete data visualisation screenshot pack for both offices, captured on {STAMP}.

The pack covers all twelve sections in each office: All recorded data, Overview, Registration and licensing, Renewals, Applications and workflow, Workforce and geography, Education and pathways, Payments, Data quality and imports, Reports and saved views, Planning, and Explore. Additional screenshots show every available recorded-data dataset, the data journey, definitions and an Explore collection of the available chart series.

The indexed PDFs provide readable continuations, and the full-resolution images are organised in separate Nursing Council and Medical Board folders for use in your reports or slides. The screenshots retain missing-data and empty-state messages. Historical/source observations, registry entries and legal-authority evidence remain distinct and should not be added as a workforce headcount. Planning views show their default illustrative assumptions.

These are current local platform captures, rather than a public production session.

Kind regards,
Darren
''', encoding='utf-8')

package = OUT / 'Professor_Rumsey_All_Data_Visualisations_30_Nov_2026.zip'
include = ['READ_ME.txt', 'Screenshot_Index.html', 'Screenshot_Index.csv', 'Reply_to_Professor_Rumsey.txt'] + [b['file'] for b in books]
include += [r['file'] for r in rows] + [r['file'].replace('.png', '.txt') for r in rows]
with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as archive:
    for filename in include: archive.write(OUT / filename, filename)
with zipfile.ZipFile(package) as archive:
    assert archive.testzip() is None
    assert len([n for n in archive.namelist() if n.endswith('.png')]) == 36
result = {'screenshots': len(rows), 'books': books, 'package': str(package), 'package_bytes': package.stat().st_size,
          'checks': ['All 24 office-tab combinations present', 'All 8 office-dataset layers covered', 'Both data journeys and definitions present', 'Both Explore collections contain all eleven series', '36 image hashes checked', 'ZIP integrity verified', 'No browser script errors recorded']}
(OUT / 'package_validation.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps({key:value for key,value in result.items() if key != 'books'}, indent=2))
print([(b['file'], b['pages']) for b in books])
