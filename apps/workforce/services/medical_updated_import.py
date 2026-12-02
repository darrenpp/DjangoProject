"""Lossless Medical Board workbook staging. No practitioner creation or licence approval."""
import hashlib
import json
import re
from collections import Counter,defaultdict
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from pathlib import Path
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from openpyxl import load_workbook
from apps.workforce.models import DataImportBatch,ImportedWorkbookSheet,MedicalImportReviewRow,MedicalImportPeriod,PracticingLicenseRecord

CATEGORIES={1:'Overseas Medical Board Practitioner',2:'Medical Doctor',3:'Medical Laboratory Technician / Assistant',4:'Health Extension Officer',5:'Dental Therapist',6:'Dental Practitioner',7:'Radiographer',8:'Physiotherapist',9:'Anaesthetic Technical Officer',10:'Anaesthetic Technical Officer',11:'Clinical Eye Care',12:'Environmental Health Officer',13:'Environmental Health Officer'}
ALIASES={
 'firstname':'first_name','lastname':'last_name','surname':'last_name','suranme':'last_name','name':'name','names':'name','fullnames':'name','doctorsname':'name',
 'dob':'date_of_birth','dateofbirth':'date_of_birth','gender':'gender','nationality':'nationality','natoinality':'nationality','mstatus':'marital_status','maritalstatus':'marital_status','phone':'phone','email':'email','address':'address','schooladdress':'address',
 'pn':'practitioner_number','practisioners':'practitioner_number','practitionersno':'practitioner_number','practitionerno':'practitioner_number','medicalpractioners':'practitioner_number','mp':'practitioner_number',
 'full':'full_registration_number','fullregistration':'full_registration_number','fullregistrationno':'full_registration_number','fullrego':'full_registration_number',
 'prov':'provisional_number','provno':'provisional_number','provisional':'provisional_number','provmltnos':'provisional_number','provisionalregistrationno':'provisional_number',
 'license':'licence_number','licence':'licence_number','cert':'certificate_number','certificateno':'certificate_number','spec':'specialist_number','arc':'archive_reference','arch':'archive_reference','mbregocard':'archive_reference',
 'qualification':'qualification','qualifications':'qualification','qualificationdesignation':'qualification','speciality':'specialty','specialty':'specialty',
 'employer':'employer','placeofemployment':'employer','areaofemployement':'employment_sector','areaofemployment':'employment_sector','employmentstatus':'employment_status',
 'applyfor':'application_for','appfor':'application_for','atpfullrc':'source_status','atpfrc':'source_status','appstatus':'source_status',
 'year':'source_year','years':'source_year','nextduedate':'next_due_date','expir yduedate':'next_due_date',
 'reciept':'receipt_reference','receipt':'receipt_reference','receiptno':'receipt_reference','recieptno':'receipt_reference',
 'dateofthereceipt':'payment_date','receiptdate':'payment_date','recieptdate':'payment_date','amount':'amount','remarks':'remarks','remarks2':'remarks','comments':'remarks'}

def norm(value):return re.sub(r'[^a-z0-9]','',str(value or '').lower())
ALIASES.update({'natoin ality'.replace(' ',''):'nationality','nat oinality'.replace(' ',''):'nationality','natoinality':'nationality','expiryduedate':'next_due_date'})

def text(value):
    if value is None:return ''
    if isinstance(value,(date,datetime)):return value.isoformat()
    if isinstance(value,float) and value.is_integer():return str(int(value))
    return str(value).strip()

def json_value(value):
    if isinstance(value,(datetime,date)):return value.isoformat()
    return value

def parsed_date(value):
    if isinstance(value,datetime):return value.date()
    if isinstance(value,date):return value
    s=text(value)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}(T.*)?',s):
        try:return date.fromisoformat(s[:10])
        except ValueError:return None
    match=re.fullmatch(r'(\d{1,2})[./-](\d{1,2})[./-](\d{4})',s)
    if match:
        try:return date(int(match[3]),int(match[2]),int(match[1]))
        except ValueError:return None
    return None

def money(value):
    s=text(value).replace(',','').strip()
    if not re.fullmatch(r'(?:K|PGK)?\s*\d+(?:\.\d{1,2})?',s,re.I):return None
    try:
        amount=Decimal(re.sub(r'(?i)PGK|K|\s','',s)).quantize(Decimal('0.01'))
        return amount if amount<Decimal('1000000000000') else None
    except InvalidOperation:return None

def usable_identifier(value):
    value=text(value)
    return bool(value and norm(value) not in {'full','prov','provisional','na','nil','unknown','pending'} and not re.fullmatch(r'[A-Za-z/-]+[.]?0?1',value))

def parse_workbook(path):
    path=Path(path)
    number=int(path.name.split('.')[0]);category=CATEGORIES[number]
    workbook=load_workbook(path,read_only=True,data_only=True)
    formulas=load_workbook(path,read_only=True,data_only=False)
    output=[];sheet_info=[]
    try:
        for sheet in workbook:
            rows=sheet.iter_rows(values_only=True);formula_rows=formulas[sheet.title].iter_rows(values_only=True)
            header=None;header_number=0;skipped=Counter();raw_count=0;sheet_rows=[]
            for row_number,(row,formula_row) in enumerate(zip(rows,formula_rows),1):
                raw_count+=1
                keys=[norm(value) for value in row]
                if header is None:
                    if row_number<=20 and any(key in {'name','names','firstname','fullnames','doctorsname'} for key in keys) and sum(key in ALIASES for key in keys)>=3:
                        header=[text(value) for value in row];header_number=row_number
                    continue
                if not any(value is not None and text(value) for value in formula_row):skipped['blank']+=1;continue
                if sum(key in {'name','names','firstname','surname','dob','gender','qualifications'} for key in keys)>=3:skipped['repeated_header']+=1;continue
                mapped={};raw=[];issues=[]
                for i,source_header in enumerate(header):
                    value=row[i] if i<len(row) else None
                    formula=formula_row[i] if i<len(formula_row) else None
                    if value is None and not text(formula):continue
                    item={'column':i+1,'header':source_header,'value':json_value(value)}
                    if isinstance(formula,str) and formula.startswith('='):
                        item['formula']=formula
                        if value is None:issues.append('formula_without_cached_value')
                    raw.append(item)
                    field=ALIASES.get(norm(source_header))
                    if field:
                        if mapped.get(field) and value is not None:
                            if field in {'archive_reference','remarks'}:mapped[field]=text(mapped[field])+' | '+text(value)
                            elif text(mapped[field])!=text(value):issues.append('conflicting_columns_'+field)
                        elif value is not None:mapped[field]=value
                name=text(mapped.pop('name',''));first=text(mapped.get('first_name'));last=text(mapped.get('last_name'))
                if not first and name:
                    if last and norm(name).endswith(norm(last)):
                        full=name;first=re.sub(re.escape(last)+r'\s*$','',name,flags=re.I).strip()
                    else:full=' '.join(value for value in (name,last) if value);first=name if last else ''
                else:full=' '.join(value for value in (first,last) if value)
                if norm(full) in {'name','names','male','female','total','totalmale','totalfemale'}:skipped['summary_or_label']+=1;continue
                # Rows containing only a sequence/summary number have no person/evidence fields.
                if not full and not any(text(v) for k,v in mapped.items() if k not in {'remarks','source_year'}):skipped['non_person_note']+=1;continue
                data={field:text(value) for field,value in mapped.items() if field not in {'date_of_birth','payment_date','amount','source_year','next_due_date'}}
                data.update(full_name=full,first_name=first,last_name=last,category=category,target_model='medicaldoctor' if number==2 else 'other')
                if number==1:
                    data['category']=text(mapped.get('qualification')) or category
                    data['target_model']='medicaldoctor' if any(term in data['category'].upper() for term in ['MBBS','MEDICAL PRACTITIONER','MEDICAL PRACTIONER']) else 'other'
                source_cadres=[text(row[i]) for i,heading in enumerate(header) if i<len(row) and norm(heading) in {'fieldcarhs','fieildcarhs','professional','designation'} and row[i]]
                if source_cadres:data['raw_source_cadre']=source_cadres
                for field in ['date_of_birth','payment_date','next_due_date']:
                    value=mapped.get(field);data[field]=parsed_date(value)
                    if text(value) and data[field] is None:issues.append('unparsed_'+field)
                if data['date_of_birth'] and not 1900<=data['date_of_birth'].year<=timezone.localdate().year:
                    data['date_of_birth']=None;issues.append('invalid_date_of_birth')
                data['amount']=money(mapped.get('amount'))
                if text(mapped.get('amount')) and data['amount'] is None:issues.append('unparsed_amount')
                year=text(mapped.get('source_year'));data['source_year']=int(year) if re.fullmatch(r'(?:19|20)\d{2}',year) else None
                if year and data['source_year'] is None:issues.append('unparsed_source_year')
                nationality=text(mapped.get('nationality'))
                data['applicant_type']='overseas' if number==1 else ('national' if norm(nationality) in {'png','papuanewguinea'} else ('overseas' if nationality else ''))
                gender=text(mapped.get('gender')).lower();data['gender']={'m':'male','f':'female'}.get(gender,gender)
                if data.get('email'):
                    from django.core.validators import validate_email
                    try:validate_email(data['email'])
                    except ValidationError:issues.append('invalid_email')
                identifiers=[data.get(key) for key in ['practitioner_number','full_registration_number','provisional_number','licence_number','certificate_number']]
                if not any(usable_identifier(v) for v in identifiers):issues.append('missing_verified_identity_number')
                if data.get('archive_reference'):issues.append('archive_reference_is_not_identity')
                if not full:issues.append('missing_name')
                if full and (not first or not last):issues.append('name_parts_require_review')
                periods=[]
                for i,heading in enumerate(header):
                    if not re.fullmatch(r'(?:19|20)\d{2}',heading):continue
                    previous=row[i-1] if i>0 and i-1<len(row) and norm(header[i-1])=='date' else None
                    value=row[i] if i<len(row) else None
                    receipt=row[i+1] if i+1<len(row) and i+1<len(header) and norm(header[i+1]).startswith(('reciept','receipt')) else None
                    if not any(text(v) for v in [previous,value,receipt]):continue
                    periods.append({'year':int(heading),'source_column':i+1,'payment_date':parsed_date(previous),'amount':money(value),'receipt_reference':text(receipt)[:150],
                        'raw_values':{'date':json_value(previous),'value':json_value(value),'receipt':json_value(receipt)}})
                if periods:
                    issues.append('historical_period_evidence_requires_verification')
                    data['payment_date']=None;data['amount']=None;data['receipt_reference']=''
                fingerprint=hashlib.sha256(json.dumps({'category':category,'cells':raw},sort_keys=True,default=str).encode()).hexdigest()
                payload={'cells':raw,'source_cadre':data.pop('raw_source_cadre',[]),'header_row':header_number,'office_scope':'medical','import_mode':'controlled_source_review'}
                sheet_rows.append({'source_row':row_number,'data':data,'payload':payload,'issues':sorted(set(issues)),'fingerprint':fingerprint,'periods':periods})
            sheet_info.append({'name':sheet.title,'raw_rows':raw_count,'header_row':header_number,'rows':sheet_rows,'skipped':dict(skipped)})
            output.extend(sheet_rows)
    finally:workbook.close();formulas.close()
    return {'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'sheets':sheet_info,'rows':len(output),'periods':sum(len(row['periods']) for row in output)}

@transaction.atomic
def import_plan(plan):
    prior=DataImportBatch.objects.filter(source_sha256=plan['sha256']).first()
    if prior:return prior,False
    batch=DataImportBatch.objects.create(source_file_name=Path(plan['path']).name,source_file_path=plan['path'],source_sha256=plan['sha256'],source_kind='medical_board_workbook',status='running',total_sheets=len(plan['sheets']),total_rows=plan['rows'],summary={'import_mode':'controlled_medical_review','office_scope':'medical'})
    fingerprints={row.fingerprint:row for row in MedicalImportReviewRow.objects.filter(fingerprint__in=[row['fingerprint'] for sheet in plan['sheets'] for row in sheet['rows']]).only('id','fingerprint')}
    # Candidate identifiers flag overlap with existing Medical Board data; never merge automatically.
    existing=defaultdict(list)
    for pk,registration,practitioner in PracticingLicenseRecord.objects.filter(batch__source_kind__in=['medical_board_workbook','medical_board_heo_safe']).values_list('id','registration_no','practitioner_number'):
        for value in [registration,practitioner]:
            if usable_identifier(value) and len(existing[norm(value)])<25:existing[norm(value)].append(pk)
    counts=Counter()
    for source in plan['sheets']:
        sheet=ImportedWorkbookSheet.objects.create(batch=batch,sheet_name=source['name'],sheet_type='medical_controlled_review',status='processed' if source['header_row'] else 'skipped',raw_rows=source['raw_rows'],imported_rows=len(source['rows']),skipped_rows=sum(source['skipped'].values()),metadata={'header_row':source['header_row'],'skipped':source['skipped'],'source_sha256':plan['sha256']})
        for prepared in source['rows']:
            data=dict(prepared['data']);issues=list(prepared['issues']);candidates=set()
            for field in ['practitioner_number','full_registration_number','provisional_number','licence_number','certificate_number']:
                value=data.get(field)
                if usable_identifier(value):candidates.update(existing[norm(value)])
            if candidates:issues.append('possible_existing_identity')
            duplicate=fingerprints.get(prepared['fingerprint'])
            if duplicate:issues.append('exact_source_duplicate')
            # Preserve full originals while respecting bounded typed fields.
            for field,value in list(data.items()):
                model_field=MedicalImportReviewRow._meta.get_field(field)
                if isinstance(value,str) and model_field.max_length and len(value)>model_field.max_length:
                    data[field]=value[:model_field.max_length];issues.append('source_value_exceeds_'+field)
            row=MedicalImportReviewRow.objects.create(batch=batch,sheet=sheet,source_row=prepared['source_row'],fingerprint=prepared['fingerprint'],raw_payload=prepared['payload'],issues=sorted(set(issues)),possible_existing_ids=sorted(candidates)[:25],duplicate_of=duplicate,status='duplicate' if duplicate else 'under_review',**data)
            fingerprints.setdefault(row.fingerprint,row)
            MedicalImportPeriod.objects.bulk_create([MedicalImportPeriod(row=row,**period) for period in prepared['periods']])
            counts['rows']+=1;counts[row.status]+=1;counts['periods']+=len(prepared['periods'])
    batch.processed_sheets=len(plan['sheets']);batch.processed_rows=counts['rows'];batch.status='completed';batch.completed_at=timezone.now();batch.summary.update(dict(counts));batch.save()
    return batch,True
