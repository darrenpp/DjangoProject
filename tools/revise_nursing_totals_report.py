"""Preserve the supplied report layout and clarify the midwife ATP figures."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from zipfile import ZipFile, ZIP_DEFLATED
from docx import Document
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph

SOURCE = Path(r'C:\Users\darre\OneDrive\Documents\Nursing_Council_Data\PNG_Nursing_Council_Nurses_and_Midwives_Totals.docx')
OUTPUT = SOURCE.with_name(SOURCE.stem + '_Revised_ATP_Clarification.docx')
doc = Document(SOURCE)
original_tables = [[[c.text for c in r.cells] for r in t.rows] for t in doc.tables]
anchor = next(p for p in doc.paragraphs if p.text == 'Lifecycle totals')

def before(text, style='Normal', bold=False):
    p = anchor.insert_paragraph_before(text, style)
    if bold:
        for run in p.runs:
            run.bold = True
    return p

def table(headers, rows):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = doc.tables[0].style
    for c,v in zip(t.rows[0].cells, headers):
        c.text = v
    repeat = OxmlElement('w:tblHeader')
    t.rows[0]._tr.get_or_add_trPr().append(repeat)
    for row in rows:
        for c,v in zip(t.add_row().cells,row):
            c.text = str(v)
    anchor._p.addprevious(t._tbl)
    before('')
    return t

summary = next(p for p in doc.paragraphs if p.text.startswith('The imported full-licence dataset'))
element = OxmlElement('w:p')
summary._p.addnext(element)
p = Paragraph(element, summary._parent)
p.style = 'Normal'
p.add_run('The dashboard also shows 2,176 historical Authority to Practice (ATP) records classified as Midwife, including 278 records for 2026. These are a different measure from the 990 Midwifery full-licence records. They must not be added together as a headcount. See the midwife ATP explanation and year breakdown below.').bold = True

before('Midwife ATP total — explanation and source', 'Heading 1')
before('The 2,176 shown in the Nursing Council dashboard comes from Authority to Practice (ATP) records classified as “Midwife”, accumulated across several years. It is not the full-licence register total. The chart labels this measure “Midwife ATP Cadre”.')
before('The verified breakdown is:')
table(['ATP year', 'Midwife records'], [('2020','225'),('2021','65'),('2022','695'),('2024','913'),('2026','278'),('TOTAL','2,176')])
before('Only years with matching Midwife ATP records are listed. An omitted year does not establish that no midwives were practising in that year.')
before('These records came from the ATP_Cleansed source sheets and were imported into PNG_Nursing_Council_Integrated_Dashboard_Model.xlsx, dated 27 May 2026. The active snapshot was imported on 11 June 2026. The source-sheet totals reconcile as follows:')
table(['Source workbook', 'Source sheet', 'Midwife ATP records'], [
    ('ATP_Cleansed','ATP 2020-2021 payment','290'),
    ('ATP_Cleansed','ATP RECORD 2022','695'),
    ('ATP_Cleansed','ATP RECORD 2024','913'),
    ('ATP_Cleansed','ATP RECORD 2026','278'),
    ('TOTAL','','2,176'),
])
before('How the three midwifery figures differ', 'Heading 2')
table(['Figure', 'Meaning', 'Interpretation'], [
    ('2,176','Historical Midwife ATP records across the listed years','Includes possible repeat renewals; not a unique-person total.'),
    ('990','Full-licence records classified as Midwifery','A separate registration record category; not a verified current headcount.'),
    ('278','Midwife ATP records for 2026 in this dataset','Already included in 2,176; not an additional total or proof of current validity.'),
])
before('Neither 2,176 nor 990 is a confirmed current headcount of individual midwives. They measure different records and should not be added together. The 278 records for 2026 are a subset of 2,176 and must not be added again.', bold=True)
before('The earlier summary emphasised full-licence records. This revised report presents the historical Midwife ATP total alongside the full-licence figure to make the distinction explicit.')

limitations = next(p for p in doc.paragraphs if p.text.startswith('Midwifery classification'))
element = OxmlElement('w:p'); limitations._p.addnext(element)
p = Paragraph(element, limitations._parent); p.style='Normal'
p.add_run('For midwives, the dashboard count of 2,176 represents historical ATP rows, while 990 represents Midwifery full-licence rows. The 278 Midwife ATP rows for 2026 are included within 2,176. Repeat renewals and possible overlap between ATP and full-licence records prevent these figures from being summed into a unique-person headcount.')

doc.add_paragraph('Midwife ATP clarification: verified against the active snapshot using lifecycle_stage = Authority to Practice and cadre = Midwife, grouped by cycle_year and by source_workbook/source_sheet. The five year totals and four source-sheet totals each sum to 2,176. The 2026 subset is 278. This revision adds an explanation of the previously verified extraction; it does not refresh the underlying dataset.')
doc.add_paragraph('Report revision prepared: ' + datetime.now(ZoneInfo('Pacific/Port_Moresby')).strftime('%d %B %Y') + '. Original supplied report retained separately.')
doc.save(OUTPUT)

# python-docx may reserialize untouched header/footer XML. Retain the supplied
# parts byte for byte so its letterhead and footer markup are preserved.
with ZipFile(SOURCE) as original, ZipFile(OUTPUT) as revised:
    parts = [(info, revised.read(info.filename)) for info in revised.infolist()]
    preserved = {name: original.read(name) for name in original.namelist()
                 if name.startswith('word/header') or name.startswith('word/footer')}
with ZipFile(OUTPUT, 'w', compression=ZIP_DEFLATED) as revised:
    for info, data in parts:
        revised.writestr(info, preserved.get(info.filename, data))

check=Document(OUTPUT)
new_tables=[[[c.text for c in r.cells] for r in t.rows] for t in check.tables]
assert all(t in new_tables for t in original_tables), 'Original data tables were altered'
assert len(new_tables)==len(original_tables)+3
assert sum([225,65,695,913,278])==2176
assert sum([290,695,913,278])==2176
with ZipFile(SOURCE) as a, ZipFile(OUTPUT) as b:
    for name in a.namelist():
        if name.startswith('word/media/') or name.startswith('word/header') or name.startswith('word/footer'):
            assert a.read(name)==b.read(name), 'Changed letterhead, image, header or footer: '+name
assert len(doc.sections)==len(check.sections)
print(OUTPUT)
print('Verified: all 8 original tables retained; 3 clarification tables added; images, headers and footers unchanged.')
