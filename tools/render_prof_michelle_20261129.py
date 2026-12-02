"""Create a scoped Word/PDF briefing and unsent messages from aggregate evidence."""
from pathlib import Path
import json,zipfile,hashlib
from datetime import datetime
from xml.sax.saxutils import escape
from PIL import Image,ImageDraw,ImageFont
BASE=Path(__file__).resolve().parents[1]
OUT=BASE/'docs/prof_michelle_update_20261129'
D=json.loads((OUT/'05_Source_and_QA/aggregate_statistics.json').read_text(encoding='utf-8'))
DATE=datetime.fromisoformat(D['extracted_at']).strftime('%d %B %Y, %H:%M PNG time')
NAME='Prof_Michelle_Regulatory_Data_Update_2026-11-29'
NC=D['nursing_source'];MB=D['medical_source'];NT=D['nursing_totals'];NS=D['screening']
S=[]
def add(title,paragraphs,headers=None,rows=(),chart=None):S.append(dict(title=title,paragraphs=paragraphs,headers=headers,rows=list(rows),chart=chart))
def fmt(value):return f'{value:,}' if isinstance(value,int) else str(value)
def money(value):return 'PGK '+f'{float(value):,.2f}'

def chart(name,title,rows,color,note):
    image=Image.new('RGB',(1500,145+len(rows)*74),'#f7fafc');draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',24);bold=ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf',30)
    draw.rectangle((0,0,1500,8),fill=color);draw.text((25,25),title,font=bold,fill='#14344c');draw.text((25,70),note,font=font,fill='#526578')
    maximum=max([n for _,n in rows]+[1])
    for i,(label,value) in enumerate(rows):
        y=115+i*74;label=str(label)
        if len(label)>43:
            split=label.rfind(' ',0,44);split=split if split>10 else 43
            draw.text((25,y),label[:split],font=font,fill='#14344c');draw.text((25,y+26),label[split:].strip(),font=font,fill='#14344c')
        else:draw.text((25,y),label,font=font,fill='#14344c')
        draw.rectangle((650,y,650+max(1,round(value/maximum*660)),y+30),fill=color);draw.text((1335,y),fmt(value),font=font,fill='#14344c')
    path=OUT/'02_Charts'/name;image.save(path);return path

CHARTS={
 'full':chart('01_Nursing_full_licence.png','Nursing Council | historical full-licence records',[(r[0],r[1]) for r in NT['sections'][0]['rows'] if r[0] in ['Registered Nurse (exact category)','Midwifery','Other named nursing specialties','Other / unclassified full-licence records']],'#007c70','Snapshot workbook: 27 May 2026. Record counts, not current unique workforce.'),
 'atp':chart('02_Midwife_ATP_years.png','Nursing Council | midwife ATP records by recorded year',[(r[0],r[1]) for r in NT['sections'][1]['rows'] if r[0]!='TOTAL'],'#007c70','2,176 historical records. Renewals and missing-year coverage require reconciliation.'),
 'nc_review':chart('03_Nursing_pending_review.png','Nursing Council | source rows awaiting review',[(r['category'],r['under_review']) for r in NC['rows']],'#007c70','Queue state only; not active practitioners or a cleansing-completion percentage.'),
 'mb_review':chart('04_Medical_cadres_pending.png','Medical Board | ten largest source categories awaiting review',[(r['category'],r['under_review']) for r in sorted(MB['rows'],key=lambda r:r['under_review'],reverse=True)[:10]],'#305b94','Source labels are provisional. All categories are retained in the sorted annex.'),
 'quality':chart('05_Nursing_snapshot_quality.png','Nursing Council | snapshot quality labels',[(r['record_quality'],r['rows']) for r in D['nursing_quality']],'#007c70','Quality labels are not verified end-to-end cleansing-completion measures.')}

add('1. Executive update for Monday, 30 November 2026',[
 'Prepared for Prof. Michelle in response to the supplied WhatsApp discussion: updated cleansing figures, the midwifery position, screenshots and any changes to fees or forms. This pack can support the existing slides.',
 'Statistics extracted: '+DATE+'. Nursing Council and Medical Board data and financial totals are kept separate. The new Medical Board Excel import was explicitly skipped at the user\'s request.',
 'The available evidence does not support replacing the previously mentioned 20% cleansing estimate with a new comparable percentage. A consistent eligible population and independently verified completion count have not been established.',
 'Nursing Council has 990 historical full-licence midwifery records and 2,176 historical midwife ATP records, including 278 recorded under 2026. The recent 24 PAU/St Mary\'s cohort entries are separate source evidence. These measures must not be added together as people.',
 f'Medical Board has {MB["total"]:,} supplied source-review rows: {MB["under_review"]:,} awaiting review and {MB["duplicates"]:,} retained as duplicates. HEO, EHO and all other source categories are included in the sorted annex.',
 'For Monday: agree the cleansing denominator and sign-off criteria; confirm the midwifery counting method and source coverage; verify fee schedule/form versions; prioritise outstanding identity, location and payment evidence.'])
add('2. Cleansing progress: what the figures establish',[
 'The 20% figure is a previous conversation reference, not a newly validated baseline. Snapshot quality labels, reporting inclusion, staged-source review and licence approval measure different things.',
 'The Nursing Council snapshot contains 34,851 included lifecycle records across High, Medium and Needs Review labels. Inclusion does not establish independent verification of every identity, supporting document or current licence status.',
 'Neither source-review queue currently records completed reviews: Nursing has no cleared rows and Medical Board no accepted rows. This describes these particular staged imports, and does not mean no earlier cleansing occurred across the wider platform.',
 'Before publishing a completion percentage, define the eligible source population and a checklist covering source reconciliation, critical fields, identity, evidence and regulator sign-off. Keep duplicate dispositions separate from verified practitioner totals.'],
 ['Nursing snapshot quality label','Included records'],[[r['record_quality'],r['rows']] for r in D['nursing_quality']],'quality')
add('3. Nursing Council - historical full-licence records',NT['intro']+[
 'The small operational registry-table total is a separate dataset and must not replace these historical snapshot totals. Registry and snapshot records still require reconciliation; a small operational master table does not demonstrate loss of the historical data.'],NT['sections'][0]['headers'],NT['sections'][0]['rows'],'full')
add('4. Nursing Council - midwifery and recent cohorts',[
 '990 historical full-licence midwifery records, 2,176 historical ATP records and 278 ATP records under 2026 are distinct measures. The source workbook is dated 27 May 2026; extraction today does not make its coverage current to today.',
 'The recent cohort workbook contains 14 St Mary\'s School of Nursing entries and 10 Pacific Adventist University entries. St Mary\'s maps to Divine Word University - Rabaul Campus in the institutional reference; the original school name is preserved.',
 'The user confirmed these as midwife numbers: St Mary\'s PG 6411-PG 6423 plus PG 6713; PAU PG 6548-PG 6557. The dates remain preserved but unclassified; no licence issue date was inferred.',
 'Candidate reconciliation identified 17 exact-name matches, 3 similar-name matches and 4 unmatched entries. These are potential references, not confirmed identities or additional verified workforce. No automatic merge or licence approval was performed.'],NT['sections'][1]['headers'],NT['sections'][1]['rows'],'atp')
add('5. Nursing Council - staged source coverage',[
 f'The scoped review area holds {NC["total"]:,} source rows, {NC["under_review"]:,} awaiting review and {NC["duplicates"]:,} duplicates retained for audit. These are not additional practitioner totals.',
 'Screening-list membership, source review, application processing and licence issuance remain separate. The source approved-list field is not a platform licensing decision.'],['Source category','Rows','Awaiting review','Duplicate'],[[r['category'],r['total'],r['under_review'],r['duplicate_skipped']] for r in NC['rows']],'nc_review')
add('6. Nursing Council - screening and payment evidence',[
 'Cases marked duplicate are excluded. Recorded screening payments are a separate evidence set and must not be added to dashboard financial totals without reconciliation. Receipt quality indicators can overlap.'],['Screening measure','Stored value'],[
 ['Screening applications',NS['total']],['On source approved list (not a licence decision)',NS['source_approved']],['Not on source approved list',NS['not_source_approved']],['Source follow-up comments',NS['follow_up']],['Linked to application workflow',NS['linked_applications']],['Combined source-recorded payments',money(NS['source_payments'] or 0)],['Linked completed receipts',money(NS['verified_receipts'])],['Payment entries awaiting amounts',NS['unallocated']],['Missing/placeholder receipt references',NS['missing_reference']],['Entries with repeated receipt references',NS['repeated_reference_entries']],['Missing/invalid payment dates',NS['invalid_date']]])
for office,label,number in [('nursing','Nursing Council',7),('medical','Medical Board',10)]:
 if office=='medical':
  add('8. Medical Board - registry and source-review coverage',[
   'This section excludes Nursing Council snapshot, midwife cohort and screening information.',
   f'Operational registry entries: {D["analytics"]["medical"]["current_registry_total"]:,}; historical activity rows: {D["analytics"]["medical"]["total_records"]:,}. They are different datasets and must not be added to the {MB["total"]:,} staged source rows.',
   f'There are {len(MB["rows"])} source category labels after case/whitespace grouping. These include cadres, specialties, registration routes and ambiguous mixed descriptions. Exact labels are preserved in the annex; no new import or database recategorisation was performed.',
   'PHA remains unassigned for source-review rows without a verified location field. Do not infer current workplace or PHA from school names or employer text. Historical PHA activity analytics remain a separate source.'],['Registry table','Entries','Active flag'],[[r['label'],r['current_count'],r['active_count']] for r in D['analytics']['medical']['current_registry_rows']],'mb_review')
  add('9. Medical Board - selected supplied source cadres',[
   'Selected exact source categories are shown here. The annex contains every category in alphabetical order, including mixed MBBS/anaesthetic, specialty, route-only and unclear labels. They require officer classification and do not represent verified current people.'],['Source category','Rows','Awaiting review','Duplicate'],[[r['category'],r['total'],r['under_review'],r['duplicate']] for r in MB['rows'] if r['category'] in ['Health Extension Officer','Environmental Health Officer','Medical Laboratory Technician / Assistant','Medical Doctor','Anaesthetic Technical Officer','Dental Practitioner','Dental Therapist','Radiographer','Physiotherapist','Clinical Eye Care']])
 f=D['finance'][office]
 notes=['Stored receipt/payment tracking values require evidence and duplicate/date reconciliation before being described as audited revenue or confirmed collections. Pending receipts are workflow counts, not additional confirmed cash. No combined regulator financial total is presented.']
 if office=='nursing':notes += ['The supplied conversation reports fees unchanged and Nursing Council forms changed. This is attributed communication, not independent confirmation of a statutory fee schedule. No approved fee amendment, effective date or definitive form-version list was supplied. Confirm the documents before external circulation.','Screening payment amounts are not added to these dashboard totals.']
 else:notes+=['No amounts from the staged source-review dataset were promoted merely for this briefing. These values do not establish fee rates or a fee change.']
 add(f'{number}. {label} - financial tracking'+(' and fees' if office=='nursing' else ''),notes,['Financial measure','Amount / count'],[
 ['Completed manual receipt amount',money(f['manual_completed_total'])],['Imported spreadsheet payment amount',money(f['imported_total'])],['Dashboard tracking total (two streams)',money(f['combined_total'])],['Completed manual receipts',f['manual_completed_count']],['Pending manual receipts',f['manual_pending_count']],['Imported payment rows',f['imported_count']],['Flagged source-date issues',f['date_quality_issue_count']]])
add('11. Capture, cleansing, processing and delivery status',[
 'The JavaScript visualisation explains the workflow with fictional examples and separate office-scoped stored-data counters. It does not establish that every row has completed each stage.',
 'Source capture preserves the workbook or paper evidence; staging maps fields; cleansing standardises approved formats while retaining originals; validation flags gaps; identity checks retain candidates; authorised review records decisions; permitted registry updates preserve references; reporting refreshes scoped graphs and quality findings.',
 'Screenshots in this pack are read-only captures of current local templates with an authorised administrator. They are not certification of deployment, UAT completion or production readiness. The running application must reload revised code before newly added routes and code changes are active.'])
add('12. Actions for Monday and source limitations',[
 'Use the scoped record counts and queue states in the existing slides. Do not replace the earlier 20% estimate with a quality-label percentage. Agree the cleansing denominator, responsible owners and evidence needed for sign-off.',
 'Nursing Council: confirm midwifery coverage, reconcile the 24 PG cohort entries, follow up screening and receipt issues, and confirm the fee schedule and revised form versions. Medical Board: review the sorted cadre list, resolve mixed labels, reconcile duplicate/identity evidence and obtain verified location information.',
 f'Nursing snapshot: {D["snapshot"]["file"]}, workbook date {D["snapshot"]["workbook_date"]}, snapshot ID {D["snapshot"]["id"]}. Source provenance is retained in the analysis workbook and aggregate JSON.',
 'Other sources: regulator-filtered registry and historical activity, NursingImportReviewRow, MedicalImportReviewRow, Nursing screening cases/payments and the configured financial report. No practitioner names, dates of birth, contact details or individual receipt references are included in this pack.',
 'Only the supplied screenshot messages were available. Gmail could not be read because the connection requires reauthentication; no additional messages were assumed. New Medical Board Excel import was explicitly skipped by instruction. Email and WhatsApp are unsent drafts. No funding amount, licence approval, fee amendment or production-readiness certification is asserted.'])
add('Annex A. Medical Board - complete sorted source-category register',[
 'Reporting-only case/whitespace grouping retains each source category; underlying source rows are unchanged. Duplicate and rejected dispositions remain separate. The table includes all source labels, not just doctors and community health workers.'],['Source label','Rows','Review','Accepted','Duplicate','Rejected'],[[r['category'],r['total'],r['under_review'],r['accepted'],r['duplicate'],r['rejected']] for r in MB['rows']]+[['TOTAL',MB['total'],MB['under_review'],sum(r['accepted'] for r in MB['rows']),MB['duplicates'],sum(r['rejected'] for r in MB['rows'])]])

def render_reports(screens):
 from docx import Document
 from docx.shared import Inches,Pt,RGBColor
 from docx.enum.section import WD_SECTION,WD_ORIENT
 from docx.oxml import OxmlElement
 from reportlab.platypus import BaseDocTemplate,PageTemplate,Frame,Paragraph,Spacer,Table,TableStyle,Image as PDFImage,PageBreak,NextPageTemplate
 from reportlab.lib.pagesizes import A4,landscape
 from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
 from reportlab.lib import colors
 doc=Document();sec=doc.sections[0];sec.page_width=Inches(8.27);sec.page_height=Inches(11.69);sec.top_margin=sec.bottom_margin=Inches(.65);sec.left_margin=sec.right_margin=Inches(.7)
 doc.styles['Normal'].font.name='Calibri';doc.styles['Normal'].font.size=Pt(10)
 for name in ['Title','Heading 1','Heading 2']:doc.styles[name].font.color.rgb=RGBColor.from_string('14344C')
 doc.add_paragraph('REGULATORY WORKFORCE PLATFORM',style='Subtitle');doc.add_heading('Data, cleansing and reporting update',0)
 doc.add_paragraph('Prepared for Prof. Michelle',style='Subtitle');doc.add_paragraph('For Monday, 30 November 2026\nExtracted '+DATE)
 doc.add_paragraph('Nursing Council | Medical Board\nSeparate scopes, traceable measures',style='Subtitle')
 doc.add_paragraph('Working briefing - aggregate data for review. Not a certified workforce census or audited financial statement.')
 doc.add_heading('Reading guide',1);doc.add_paragraph('Sections 3-7 cover Nursing Council only. Sections 8-10 cover Medical Board only. Annex A contains the complete sorted Medical Board source-cadre list. Full-resolution screenshots and a scoped analysis workbook accompany the reports.');doc.add_page_break()
 styles=getSampleStyleSheet()
 styles.add(ParagraphStyle(name='BBody',fontSize=9,leading=13,spaceAfter=9,textColor=colors.HexColor('#243c4e')))
 styles.add(ParagraphStyle(name='BTitle',fontName='Helvetica-Bold',fontSize=25,leading=30,textColor=colors.HexColor('#14344c'),spaceAfter=18))
 styles.add(ParagraphStyle(name='BHead',fontName='Helvetica-Bold',fontSize=14,leading=18,textColor=colors.HexColor('#007c70'),spaceBefore=13,spaceAfter=10,keepWithNext=True))
 styles.add(ParagraphStyle(name='BCell',fontSize=7.5,leading=10));styles.add(ParagraphStyle(name='BTH',fontName='Helvetica-Bold',fontSize=7.5,leading=10,textColor=colors.white))
 def p(text,style='BBody'):return Paragraph(escape(str(text)).replace('\n','<br/>'),styles[style])
 def pdf_table(headers,rows,width):
  weights=[.67,.33] if len(headers)==2 else [.45]+[.55/(len(headers)-1)]*(len(headers)-1)
  data=[[p(c,'BTH') for c in headers]]+[[p(fmt(c),'BCell') for c in row] for row in rows]
  t=Table(data,repeatRows=1,colWidths=[w*width for w in weights],hAlign='LEFT');t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#14344c')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f0f5f7')]),('GRID',(0,0),(-1,-1),.3,colors.HexColor('#cbd6de')),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]));return t
 story=[Spacer(1,45),p('REGULATORY WORKFORCE PLATFORM'),p('Data, cleansing and reporting update','BTitle'),p('Prepared for Prof. Michelle'),p('For Monday, 30 November 2026'),p('Nursing Council and Medical Board - separate scopes'),Spacer(1,20),p('Extracted '+DATE),p('Working briefing: aggregate data for review. Not a certified workforce census or audited financial statement.'),Spacer(1,20),p('Reading guide','BHead'),p('Sections 3-7 cover Nursing Council only. Sections 8-10 cover Medical Board only. Annex A contains the full sorted Medical Board source-cadre register. Full-resolution screenshots and a separate analysis workbook accompany this report.'),PageBreak()]
 for item in S:
  if item['title'].startswith('Annex'):doc.add_page_break();story.append(PageBreak())
  doc.add_heading(item['title'],1);story.append(p(item['title'],'BHead'))
  for text in item['paragraphs']:doc.add_paragraph(text);story.append(p(text))
  if item['headers']:
   table=doc.add_table(rows=1,cols=len(item['headers']));table.style='Light Shading Accent 1'
   for cell,value in zip(table.rows[0].cells,item['headers']):cell.text=value
   table.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
   for row in item['rows']:
    for cell,value in zip(table.add_row().cells,row):cell.text=fmt(value)
   story.extend([pdf_table(item['headers'],item['rows'],A4[0]-84),Spacer(1,8)])
  if item['chart']:
   path=CHARTS[item['chart']];im=Image.open(path);w,h=im.size
   doc.add_paragraph();doc.add_picture(str(path),width=Inches(6.75));width=A4[0]-84
   story.extend([PDFImage(str(path),width=width,height=width*h/w),Spacer(1,10)])
 successful=[s for s in screens if 'error' not in s]
 if successful:
  sec=doc.add_section(WD_SECTION.NEW_PAGE);sec.orientation=WD_ORIENT.LANDSCAPE;sec.page_width=Inches(11.69);sec.page_height=Inches(8.27);sec.top_margin=sec.bottom_margin=Inches(.5);sec.left_margin=sec.right_margin=Inches(.6)
  story.extend([NextPageTemplate('Evidence'),PageBreak()])
 for index,screen in enumerate(successful):
  if index:doc.add_page_break();story.append(PageBreak())
  title='Evidence gallery | '+screen['title'];doc.add_heading(title,1);story.append(p(title,'BHead'))
  caption='Read-only local template capture | '+DATE+' | '+screen['file'];doc.add_paragraph(caption);story.append(p(caption))
  image=OUT/'03_Screenshots'/screen['file'];im=Image.open(image);w,h=im.size
  doc.add_picture(str(image),width=Inches(min(10.3,5.4*w/h)))
  wide=landscape(A4);width=min(wide[0]-80,385*w/h);story.append(PDFImage(str(image),width=width,height=width*h/w))
  text='Current local templates; not certification of production deployment or licence approval. Full-resolution PNG supplied separately.'
  doc.add_paragraph(text);story.extend([Spacer(1,8),p(text)])
 for sec in doc.sections:sec.footer.paragraphs[0].text='Prof. Michelle | Regulatory data update | 29 November 2026 | Working briefing'
 word=OUT/'01_Reports'/(NAME+'.docx');doc.save(word)
 def frame(canvas,document):
  width,height=canvas._pagesize;canvas.saveState();canvas.setFillColor(colors.HexColor('#14344c'));canvas.rect(0,height-29,width,29,fill=1,stroke=0);canvas.setFillColor(colors.white);canvas.setFont('Helvetica-Bold',8);canvas.drawString(40,height-18,'REGULATORY DATA UPDATE | Prof. Michelle | Separate office scopes')
  canvas.setFillColor(colors.HexColor('#526578'));canvas.setFont('Helvetica',7);canvas.drawString(40,20,'Working briefing | '+DATE);canvas.drawRightString(width-40,20,str(document.page));canvas.restoreState()
 pdf=OUT/'01_Reports'/(NAME+'.pdf');document=BaseDocTemplate(str(pdf),pagesize=A4)
 wide=landscape(A4)
 document.addPageTemplates([PageTemplate(id='Briefing',frames=Frame(42,38,A4[0]-84,A4[1]-86,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0),onPage=frame,pagesize=A4),PageTemplate(id='Evidence',frames=Frame(40,36,wide[0]-80,wide[1]-80,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0),onPage=frame,pagesize=wide)])
 document.build(story);return pdf,word


def workbook():
 from openpyxl import Workbook
 from openpyxl.styles import Font,PatternFill,Alignment
 wb=Workbook();ws=wb.active;ws.title='Read first'
 for row in [['Prof. Michelle - scoped analysis'],['Extraction',DATE],['Scope','Keep Nursing Council and Medical Board totals separate'],['Import','New Medical Board Excel import explicitly skipped'],['Cleansing','No comparable updated completion percentage established'],['Fees','Conversation says unchanged; approved fee schedule not independently verified']]:ws.append(row)
 def tab(name,headers,rows):
  ws=wb.create_sheet(name);ws.append(headers)
  for row in rows:ws.append(row)
  ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
 tab('NC Full Licence',NT['sections'][0]['headers'],NT['sections'][0]['rows'])
 tab('NC Midwife ATP',NT['sections'][1]['headers'],NT['sections'][1]['rows'])
 tab('NC Source Review',['Category','Rows','Under review','Cleared','Duplicate','Linked activity'],[[r['category'],r['total'],r['under_review'],r['cleared'],r['duplicate_skipped'],r['linked']] for r in NC['rows']])
 tab('NC Cohorts',['Institution','Source entries'],NC['institutions'])
 tab('NC Screening',['Measure','Value'],[[k,str(v)] for k,v in NS.items()])
 tab('NC Snapshot Quality',['Label','Included in snapshot','Rows'],[[r['record_quality'],r['include_in_official_totals'],r['rows']] for r in D['nursing_quality']])
 tab('MB Source Cadres',['Source category','Rows','Under review','Accepted','Duplicate','Rejected','PHA unassigned'],[[r['category'],r['total'],r['under_review'],r['accepted'],r['duplicate'],r['rejected'],r['pha_unassigned']] for r in MB['rows']])
 tab('MB Registry',['Registry table','Entries','Active flag'],[[r['label'],r['current_count'],r['active_count']] for r in D['analytics']['medical']['current_registry_rows']])
 for office,label,coverage in [('nursing','NC',NC),('medical','MB',MB)]:
  tab(label+' Financial',['Measure','Value'],[[k,str(v)] for k,v in D['finance'][office].items()])
  tab(label+' Source Files',['Batch','File','Review rows','Completed'],[[r['batch_id'],r['batch__source_file_name'],r['rows'],str(r['batch__completed_at'])] for r in coverage['sources']])
 tab('Provenance',['Item','Value'],[[k,str(v)] for k,v in D['snapshot'].items()]+[['Extraction',D['extracted_at']],['Message evidence','User-supplied screenshots; Gmail unavailable']])
 for ws in wb:
  colour='007C70' if ws.title.startswith('NC') else '305B94' if ws.title.startswith('MB') else '14344C';ws.sheet_properties.tabColor=colour
  for cell in ws[1]:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor=colour)
  for col in ws.columns:ws.column_dimensions[col[0].column_letter].width=60 if col[0].column==1 else 24
  for row in ws:
   for cell in row:
    if cell.data_type=='f':cell.data_type='s'
    cell.alignment=Alignment(wrap_text=True,vertical='top')
 path=OUT/'01_Reports/Scoped_Statistics_and_Cadre_Analysis.xlsx';wb.save(path);return path

def messages(pdf,word,xlsx,screens):
 from email.message import EmailMessage
 from email import policy
 from email.utils import format_datetime
 successful=[s for s in screens if 'error' not in s]
 screenshot_zip=OUT/'03_Screenshots/Prof_Michelle_Screenshots_2026-11-29.zip'
 index='SCREENSHOT INDEX\nExtracted '+DATE+'\n\n'
 for screen in screens:
  index+=screen['file']+' | '+screen['title']+' | '+screen.get('scope','capture unavailable')+'\n'+screen.get('method',screen.get('error',''))+'\n\n'
 indexpath=OUT/'03_Screenshots/Screenshot_Index.txt';indexpath.write_text(index,encoding='utf-8')
 with zipfile.ZipFile(screenshot_zip,'w',zipfile.ZIP_DEFLATED) as archive:
  for screen in successful:archive.write(OUT/'03_Screenshots'/screen['file'],screen['file'])
  archive.write(indexpath,indexpath.name)
 subject='For Monday 30 November: regulatory data update, cleansing position and screenshots'
 body=f'''Dear Prof. Michelle,

Please find the PDF and Word briefing for Monday, 30 November 2026, together with the scoped analysis workbook and organised screenshots. The figures were extracted on {DATE}. Nursing Council and Medical Board statistics remain separate throughout.

Nursing Council: the active historical snapshot contains 990 full-licence midwifery records and 2,176 midwife ATP records across the recorded years, including 278 under 2026. Its source workbook is dated 27 May 2026. The 24 recent PAU/St Mary's cohort entries are separate source evidence with PG midwife numbers and require identity reconciliation. These measures are not added together as a current headcount.

Medical Board: the supplied source-review dataset contains 5,110 rows: 4,967 awaiting review and 143 retained duplicates. The report includes HEO, EHO and the other source categories, with all category labels sorted in the annex and workbook. They remain separate from registry entries and historical activity.

Regarding the earlier 20% cleansing figure, I cannot yet substantiate a new comparable percentage. The briefing provides the current quality labels and queue states, and proposes agreeing the denominator and sign-off checklist before reporting updated completion.

Nursing Council financial tracking shows PGK 50.00 in completed manual receipts and PGK 537,936.30 in imported payments, giving a tracking total of PGK 537,986.30. Medical Board tracking is separately PGK 361,929.00. These amounts require reconciliation and are not presented as audited revenue or fee rates. As noted in our conversation, fees were reported unchanged while Nursing Council forms had changed; the approved fee schedule and exact form versions still need documentary confirmation.

The screenshots show current local templates and the processing visualisation, not certification of production deployment. No new Excel import was performed for this update.

Could we confirm the cleansing measurement and fee/form evidence to use in the existing slides? The final section sets out the proposed follow-up actions for each regulator.

Kind regards,
[Your name]
'''
 whatsapp='''Good morning Prof. Michelle. I have prepared the PDF/Word briefing, analysis workbook and screenshots for Monday, with Nursing Council and Medical Board figures kept separate.

Nursing: 990 historical full-licence midwifery records; 2,176 midwife ATP records across recorded years, including 278 under 2026. The 24 recent PAU/St Mary's PG-number cohort entries are separate and await identity reconciliation.

Medical Board: 5,110 source-review rows, comprising 4,967 awaiting review and 143 duplicates. HEO, EHO and the other categories are included in the sorted annex.

I cannot yet substantiate a new comparable cleansing percentage against the earlier 20%; the report explains the current quality labels and review queues. Fees were reported unchanged in our conversation, while Nursing Council forms had changed; documentary confirmation remains needed.

The pack includes separate financial tracking and current local screenshots. These are working record counts, not verified current workforce headcounts or audited revenue. I have included the proposed follow-up points for the existing slides.'''
 (OUT/'04_Messages/Email_Draft.txt').write_text('UNSENT DRAFT\nTo: Prof. Michelle [email address to confirm]\nSubject: '+subject+'\n\n'+body,encoding='utf-8')
 (OUT/'04_Messages/WhatsApp_Draft.txt').write_text('UNSENT DRAFT\n\n'+whatsapp,encoding='utf-8')
 message=EmailMessage(policy=policy.SMTP);message['Subject']=subject;message['Date']=format_datetime(datetime.fromisoformat(D['extracted_at']));message['X-Unsent']='1';message.set_content(body)
 message.add_alternative('<html><body>'+''.join('<p>'+escape(paragraph).replace('\n','<br>')+'</p>' for paragraph in body.split('\n\n'))+'</body></html>',subtype='html')
 for path,subtype in [(pdf,'pdf'),(word,'vnd.openxmlformats-officedocument.wordprocessingml.document'),(xlsx,'vnd.openxmlformats-officedocument.spreadsheetml.sheet'),(screenshot_zip,'zip')]:message.add_attachment(path.read_bytes(),maintype='application',subtype=subtype,filename=path.name)
 (OUT/'04_Messages/Email_Draft_with_Attachments.eml').write_bytes(message.as_bytes())


def main():
 screens=json.loads((OUT/'03_Screenshots/screenshot_index.json').read_text(encoding='utf-8'))
 pdf,word=render_reports(screens);xlsx=workbook();messages(pdf,word,xlsx,screens)
 readme='''PROF. MICHELLE UPDATE PACK - 29 NOVEMBER 2026
For Monday, 30 November 2026.

01_Reports: matching PDF/Word briefing and separate NC/MB analysis tabs.
02_Charts: scoped aggregate charts.
03_Screenshots: numbered full-resolution current local captures and index; ZIP ready to share.
04_Messages: unsent email and WhatsApp drafts. The .eml includes PDF, Word, analysis workbook and screenshot ZIP. Complete the recipient and sender before sending. No message was sent.
05_Source_and_QA: aggregate extraction, provenance and validation.

Historical records, operational registry entries, screening cases and source-review rows are different overlapping measures. No combined regulator headcount or financial total is used. There is no new comparable cleansing-completion percentage. Fees unchanged/forms changed is attributed to the supplied conversation and requires documentary confirmation.

New Medical Board Excel import was explicitly skipped. No practitioner records were imported, merged or reclassified. Only user-supplied screenshot messages were read; Gmail needs reconnection. Screenshots use current local platform templates rendered read-only with an authorised administrator and do not certify production deployment. Individual case lists and personal identifiers are excluded from the briefing.
'''
 (OUT/'00_READ_FIRST.txt').write_text(readme,encoding='utf-8')
 print(pdf);print(word);print(xlsx)


if __name__=='__main__':main()
