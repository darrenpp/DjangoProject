"""Check report scope, reconciliation, file integrity and package the final briefing."""
from pathlib import Path
import json,zipfile,hashlib
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from docx import Document
from openpyxl import load_workbook
import fitz
BASE=Path(__file__).resolve().parents[1]
OUT=BASE/'docs/prof_michelle_update_20261129'
D=json.loads((OUT/'05_Source_and_QA/aggregate_statistics.json').read_text(encoding='utf-8'))
checks=[]
def passed(message):checks.append(message)
for key in ['nursing_source','medical_source']:
 c=D[key];assert sum(r['total'] for r in c['rows'])==c['total']
 assert c['total']==c['under_review']+c['duplicates']
 passed(key+': source rows and review/duplicate totals reconcile')
for office in ['nursing','medical']:
 f=D['finance'][office]
 assert Decimal(f['manual_completed_total'])+Decimal(f['imported_total'])==Decimal(f['combined_total'])
 passed(office+': financial streams reconcile separately')
assert sum(r[1] for r in D['nursing_totals']['sections'][1]['rows'] if r[0]!='TOTAL')==2176
assert sum(r[1] for r in D['nursing_source']['institutions'])==24
assert D['screening']['source_approved']+D['screening']['not_source_approved']==D['screening']['total']
passed('Nursing midwife ATP year totals, recent cohort institutions and source approved-list counts reconcile')
name='Prof_Michelle_Regulatory_Data_Update_2026-11-29'
word=OUT/'01_Reports'/(name+'.docx');pdf=OUT/'01_Reports'/(name+'.pdf')
with zipfile.ZipFile(word) as archive:assert archive.testzip() is None
w=Document(word)
wordtext='\n'.join(p.text for p in w.paragraphs)+'\n'+'\n'.join(c.text for t in w.tables for row in t.rows for c in row.cells)
assert len(w.inline_shapes)==12,(len(w.inline_shapes),'expected 5 graphs and 7 screenshots')
p=fitz.open(pdf);text='\n'.join(page.get_text() for page in p)
for content in [wordtext,text]:
 for phrase in ['990','2,176','5,110','4,967','537,986.30','361,929.00','Health Extension Officer','Environmental Health Officer','20%']:
  assert phrase in content,phrase
 for title in ['1. Executive update','3. Nursing Council','8. Medical Board','Annex A. Medical Board']:
  assert title in content,title
nursing=text[text.index('3. Nursing Council'):text.index('8. Medical Board')]
medical=text[text.index('8. Medical Board'):text.index('11. Capture')]
assert '361,929.00' not in nursing and 'Health Extension Officer' not in nursing
assert '537,986.30' not in medical and 'Pacific Adventist' not in medical
assert sum(page.rect.width>page.rect.height for page in p)==7
for number,page in enumerate(p):
 for block in page.get_text('blocks'):
  assert block[0]>=20 and block[2]<=page.rect.width-20,('horizontal overflow',number+1,block[:4])
passed(f'PDF/Word content and office scope verified; {len(p)} PDF pages; five graphs and seven screenshots; no horizontal PDF text overflow')
for i,page in enumerate(p):
 if i==0 or '4. Nursing Council - midwifery' in page.get_text() or '8. Medical Board - registry' in page.get_text() or i==len(p)-1:
  page.get_pixmap(matrix=fitz.Matrix(1.2,1.2)).save(str(OUT/'05_Source_and_QA'/f'final_review_page_{i+1:02d}.png'))
p.close()
book=load_workbook(OUT/'01_Reports/Scoped_Statistics_and_Cadre_Analysis.xlsx',read_only=True,data_only=False)
rows=list(book['MB Source Cadres'].values)[1:]
assert len(rows)==len(D['medical_source']['rows'])==50
assert sum(row[1] for row in rows)==5110
assert [r[0].casefold() for r in rows]==sorted(r[0].casefold() for r in rows)
assert not any(c.data_type=='f' for ws in book for row in ws for c in row)
passed('Analysis workbook: 50 sorted Medical Board source labels, 5,110 rows, separate NC/MB tabs and no source-text formulas')
book.close()
screens=json.loads((OUT/'03_Screenshots/screenshot_index.json').read_text(encoding='utf-8'))
assert len(screens)==7 and all('error' not in s and (OUT/'03_Screenshots'/s['file']).is_file() for s in screens)
passed('Seven indexed full-resolution aggregate screenshots present')
eml=BytesParser(policy=policy.default).parsebytes((OUT/'04_Messages/Email_Draft_with_Attachments.eml').read_bytes())
assert eml['X-Unsent']=='1' and not eml['To']
assert len(list(eml.iter_attachments()))==4
passed('Email remains unsent with four attachments; recipient to complete. WhatsApp is a local text draft.')
checks+=['New Medical Board Excel import skipped as instructed; no import performed by preparation scripts.',
         'No new comparable cleansing percentage asserted; previous 20% attributed to supplied conversation.',
         'Fee/form statements attributed to supplied conversation; approved schedule and versions still require confirmation.',
         'Gmail unavailable due to reauthentication; no additional email content assumed.']
(OUT/'05_Source_and_QA/Validation.txt').write_text('VALIDATION - PROF. MICHELLE UPDATE PACK\n\n'+'\n'.join('PASS: '+c for c in checks),encoding='utf-8')
manifest={str(path.relative_to(OUT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in OUT.rglob('*') if path.is_file() and path.name!='SHA256_manifest.json'}
(OUT/'05_Source_and_QA/SHA256_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
pack=OUT.parent/'Prof_Michelle_Update_Pack_2026-11-29.zip'
with zipfile.ZipFile(pack,'w',zipfile.ZIP_DEFLATED) as archive:
 for path in OUT.rglob('*'):
  if path.is_file():archive.write(path,str(path.relative_to(OUT)))
with zipfile.ZipFile(pack) as archive:assert archive.testzip() is None
print('\n'.join(checks));print('Complete pack:',pack);print('ZIP bytes:',pack.stat().st_size)
