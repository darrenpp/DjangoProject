"""Bounded local agents: propose only; this module never edits source records."""
import hashlib
import json
import re
from collections import Counter
from datetime import date
from difflib import SequenceMatcher
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.utils import timezone
from apps.workforce.services.reference_normalization import canonical_cadre_label, canonical_facility_label, canonical_institution_label
from apps.workforce.services.ai_import_cleanser import PROVINCE_ALIASES,PNG_PROVINCES
from .cleansing_models import CleansingProposal,CleansingRun
from .cleansing_sources import values,digest,lineage,querysets,EDITABLE
from .cleansing_local import runtime_status,summarize

VERSION='local-cleansing-1.2'
AGENTS={'profiler':'Data profiler','standardizer':'Reference standardizer','identity':'Duplicate investigator','evidence':'Source evidence','renewal':'Renewal reconciliation','quality':'Quality reporting','model':'Local model advisory'}


def key(value):return re.sub(r'[^a-z0-9]','',str(value or '').casefold())


def identifier(value):
    text=str(value or '').strip()
    if not text or key(text) in {'full','prov','provisional','unknown','nil','na','none','nc1','nc2','md1'}:return ''
    return key(text) if sum(c.isdigit() for c in text)>=3 and len(text)<=60 else ''


def lifecycle_signature(snapshot):
    from .models import NursingLifecycleFact
    ignored={'id','snapshot','record_id','created_at','source_workbook','source_sheet','source_row','source_lineage','raw_payload'}
    fields=[field.name for field in NursingLifecycleFact._meta.concrete_fields if field.name not in ignored]
    signatures=[]
    for row in NursingLifecycleFact.objects.filter(snapshot=snapshot).values(*fields).iterator(chunk_size=1000):
        signatures.append(hashlib.sha256(json.dumps(row,sort_keys=True,default=str).encode()).hexdigest())
    return hashlib.sha256(''.join(sorted(signatures)).encode()).hexdigest() if signatures else ''


def proposal(run,obj,dataset,agent,action,explanation,*,patch=None,findings=None,extra=None,severity='review',provider='local-rules'):
    before=values(obj,dataset);fingerprint=digest(obj,dataset)
    evidence=lineage(obj,dataset)+(extra or [])
    identity={'scope':run.scope,'dataset':dataset,'pk':obj.pk,'digest':fingerprint,'agent':agent,'action':action,'patch':patch or {},'findings':findings or [],'evidence':evidence,'version':VERSION}
    dedupe=hashlib.sha256(json.dumps(identity,sort_keys=True,default=str).encode()).hexdigest()
    return CleansingProposal(run=run,scope=run.scope,dataset=dataset,object_id=obj.pk,agent=agent,action=action,severity=severity,
        rule_version=VERSION,provider=provider,dedupe_key=dedupe,source_digest=fingerprint,original=before,proposed=patch or {},
        evidence=evidence,findings=findings or [],explanation=explanation)


def checks(run,obj,dataset):
    row=values(obj,dataset);findings=[];patch={};reasons=[]
    if dataset=='versions':return [],[]
    if 'full_name' in row and not str(row.get('full_name','')).strip():findings.append('missing_name')
    gender_field='sex' if 'sex' in row else 'gender' if 'gender' in row else None
    if gender_field and not row.get(gender_field):findings.append('gender_not_captured')
    if 'province' in row and not row['province']:findings.append('province_not_captured')
    identifiers=[identifier(row.get(f)) for f in ['registration_no','practitioner_number','practitioner_no','full_registration_number','licence_number','provisional_number']]
    if not any(identifiers):findings.append('missing_usable_registration_identifier')
    dob=row.get('date_of_birth') or row.get('dob')
    if dob:
        try:
            birthday=date.fromisoformat(dob)
            if birthday>timezone.localdate():findings.append('birth_date_in_future')
            elif birthday.year<1900:findings.append('birth_date_before_1900')
            event=row.get('issued_date') or row.get('event_date')
            if event and date.fromisoformat(event)<birthday:findings.append('event_precedes_birth')
            year=row.get('record_year') or row.get('cycle_year')
            if year and year<birthday.year:findings.append('recorded_cycle_precedes_birth')
        except ValueError:findings.append('invalid_birth_date')
    elif 'date_of_birth' in row or 'dob' in row:findings.append('birth_date_not_captured')
    for field in ['email']:
        if row.get(field):
            try:validate_email(row[field])
            except ValidationError:findings.append('invalid_email')
    for field in EDITABLE[dataset]:
        old=row.get(field)
        if not isinstance(old,str) or not old.strip():continue
        new=old
        if field in {'gender','sex'}:
            label={'f':'Female','female':'Female','m':'Male','male':'Male'}.get(old.strip().casefold())
            if label:new=label
            else:findings.append('unrecognized_gender_value')
        elif field=='province':
            new=PROVINCE_ALIASES.get(old.strip().upper(),next((p for p in PNG_PROVINCES if p.casefold()==old.strip().casefold()),old))
            if new==old and old not in PNG_PROVINCES:findings.append('province_not_in_reference_list')
        elif field in {'category','cadre'}:new=canonical_cadre_label(old)
        elif field in {'institution','institution_name'}:new=canonical_institution_label(old,scope=run.scope)
        elif field in {'facility','workplace_address','employer','employer_address'}:new=canonical_facility_label(old)
        if new!=old:
            patch[field]=new;reasons.append(field+': approved code/reference alias or explicit recorded sex code')
    output=[]
    if patch:output.append(proposal(run,obj,dataset,'standardizer','correction','; '.join(reasons),patch=patch,extra=[{'reference':'reference_normalization.py / PROVINCE_ALIASES / explicit M-F code table','method':'Exact alias lookup; no fuzzy auto-correction.'}]))
    if findings:output.append(proposal(run,obj,dataset,'profiler','issue','Source evidence is required to resolve these findings. No values have been invented.',findings=sorted(set(findings))))
    # Locate values in original retained cells. Only direct, unambiguous text is
    # eligible; no name-based sex inference, date guessing or receipt-as-ID.
    raw=getattr(obj,'raw_payload',{}) or getattr(obj,'source_payload',{}) or {}
    aliases={'gender':'gender','sex':'sex','email':'email','nationality':'nationality','dob':'dob','dateofbirth':'date_of_birth'}
    cells=raw.get('cells',[]) if isinstance(raw,dict) else []
    if not isinstance(cells,list):cells=[]
    if isinstance(raw,dict):
        cells=cells+[{'header':k,'value':v,'column':k} for k,v in raw.items() if not isinstance(v,(dict,list))]
    candidates={};proofs=[]
    for cell in cells if isinstance(cells,list) else []:
        if not isinstance(cell,dict):continue
        source_field=aliases.get(key(cell.get('header','')))
        if source_field=='dob' and dataset!='lifecycle':source_field='date_of_birth'
        if source_field=='date_of_birth' and dataset=='lifecycle':source_field='dob'
        if source_field in {'gender','sex'}:source_field='sex' if dataset in {'lifecycle','screening'} else 'gender'
        if source_field not in EDITABLE[dataset] or row.get(source_field):continue
        value=cell.get('value')
        if not isinstance(value,str) or not value.strip():continue
        if source_field in {'gender','sex'}:
            value={'m':'Male','male':'Male','f':'Female','female':'Female'}.get(value.strip().casefold())
            if not value:continue
        elif source_field in {'dob','date_of_birth'}:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):continue
            try:
                parsed=date.fromisoformat(value)
                if parsed>timezone.localdate() or parsed.year<1900:continue
            except ValueError:continue
        elif source_field=='email':
            try:validate_email(value)
            except ValidationError:continue
        candidates.setdefault(source_field,set()).add(value)
        proofs.append({'reference':'retained source cell','column':str(cell.get('column','')),'heading':str(cell.get('header',''))[:150],'literal':str(cell.get('value'))[:300]})
    evidence_patch={field:next(iter(choices)) for field,choices in candidates.items() if len(choices)==1}
    if evidence_patch:output.append(proposal(run,obj,dataset,'evidence','correction','Missing typed field has a single explicit value in retained original source cells. Officer must verify the cell before acceptance.',patch=evidence_patch,extra=proofs))
    return output,findings


def analyze_run(run):
    allowed=querysets(run.scope)
    if run.dataset!='all':
        if run.dataset not in allowed:raise ValueError('Dataset unavailable in this office.')
        allowed={run.dataset:allowed[run.dataset]}
    seen={};versions={};buffer=[];counts=Counter();model_used=0;model_failures=0
    runtime=runtime_status() if run.use_model else {'available':False,'detail':'Model assistance not requested.'}
    def flush():
        if buffer:CleansingProposal.objects.bulk_create(buffer,ignore_conflicts=True,batch_size=100);buffer.clear()
        CleansingRun.objects.filter(pk=run.pk).update(summary={**dict(counts),'model_used':model_used,'model_failures':model_failures,'model_status':runtime['detail'],'rule_version':VERSION})
    for dataset,qs in allowed.items():
        if dataset=='activity':qs=qs.select_related('batch')
        elif dataset in {'medical_review','nursing_review'}:qs=qs.select_related('batch',*(['sheet'] if dataset=='medical_review' else []))
        elif dataset=='screening':qs=qs.select_related('source_batch')
        for obj in qs.order_by('pk').iterator(chunk_size=200):
            if counts['scanned']>=run.limit:break
            if counts['scanned']%200==0:
                state=CleansingRun.objects.get(pk=run.pk)
                if state.status=='cancelled':flush();return
                if run.requested_by_id:
                    from .access import can_manage_regulatory_operations
                    from .institution_lists import _scope
                    owner=state.requested_by
                    if not owner.is_active or not can_manage_regulatory_operations(owner) or _scope(owner,run.scope)!=run.scope:raise ValueError('Scan owner is no longer authorized.')
            counts['scanned']+=1;counts[dataset+'_scanned']+=1
            items,findings=checks(run,obj,dataset);buffer.extend(items)
            for item in items:counts[item.agent+'_findings']+=1
            row=values(obj,dataset)
            if dataset=='versions':
                logical=lifecycle_signature(obj)
                checksum='facts:'+logical if logical else 'file:'+obj.source_file_hash if obj.source_file_hash else ''
                prior=versions.get(checksum) if checksum else None
                if prior:
                    buffer.append(proposal(run,obj,dataset,'identity','source_version','Retained snapshot versions have identical normalized lifecycle row multisets or the same source-file SHA256. Retain history; do not sum these versions as independent people.',extra=[{**prior,'relation':'same_lifecycle_multiset' if logical else 'same_source_hash','signature':checksum}]))
                    counts['version_matches']+=1
                else:versions[checksum]={'dataset':dataset,'id':obj.pk,'digest':digest(obj,dataset),'reference':'workbook SHA256'}
                continue
            ids=[identifier(row.get(f)) for f in ['registration_no','practitioner_number','practitioner_no','full_registration_number','licence_number','provisional_number']]
            dob=row.get('date_of_birth') or row.get('dob');name=key(row.get('full_name'))
            blocks=[('id',v) for v in ids if v]
            if dob and name:blocks.append(('name_dob',name,dob))
            matched=set()
            for block in blocks:
                prior=seen.get(block)
                if prior and (prior['dataset'],prior['id']) not in matched:
                    matched.add((prior['dataset'],prior['id']))
                    if len(matched)>3:continue
                    conflict=bool(dob and prior['dob'] and dob!=prior['dob']) or bool(name and prior['name'] and SequenceMatcher(None,name,prior['name']).ratio()<.65)
                    recurring=bool(not conflict and block[0]=='id' and row.get('record_type',row.get('lifecycle_stage')) in {'practicing_license','Authority to Practice'} and prior['stage'] in {'practicing_license','Authority to Practice'} and row.get('record_year',row.get('cycle_year')) and prior['year'] and row.get('record_year',row.get('cycle_year'))!=prior['year'])
                    action='renewal' if recurring else 'identity'
                    text='Candidate annual renewal history: matching recorded identifier and different years. Annual transactions are retained separately.' if recurring else 'Conflicting evidence: do not link until conflicts are resolved.' if conflict else 'Possible identity match from a shared identifier or exact recorded name plus DOB. This is not proof of identity.'
                    buffer.append(proposal(run,obj,dataset,'renewal' if recurring else 'identity',action,text,
                         findings=['conflicting_identity_evidence'] if conflict else ['candidate_identity_match'],severity='conflict' if conflict else 'review',
                         extra=[{'dataset':prior['dataset'],'id':prior['id'],'digest':prior['digest'],'reference':str(block[0]),'agreement':block[0],'conflict':conflict}]))
                    counts['renewal_candidates' if recurring else 'identity_candidates']+=1
                if not prior:seen[block]={'dataset':dataset,'id':obj.pk,'digest':digest(obj,dataset),'dob':dob,'name':name,'stage':row.get('record_type',row.get('lifecycle_stage')),'year':row.get('record_year',row.get('cycle_year'))}
            if run.use_model and runtime['available'] and findings and model_used+model_failures<3:
                try:
                    text,model=summarize(findings)
                    buffer.append(proposal(run,obj,dataset,'model','issue',text,findings=findings,provider=('ollama:'+model)[:60],extra=[{'reference':'loopback model runtime','model':model,'weights_digest':runtime.get('digest','not reported')}]))
                    model_used+=1
                except Exception:model_failures+=1
            if len(buffer)>=200 or counts['scanned']%200==0:flush()
    flush()
    # Quality reporting is a measured summary, not an LLM assertion that issues
    # disappeared. Only explicit accepted/reversed changes count as corrections.
    total=CleansingProposal.objects.filter(run=run).count()
    run.refresh_from_db();run.summary={**run.summary,'new_proposals':total,'checks_complete':True,'limit_reached':counts['scanned']>=run.limit,
        'coverage':'Requested limit reached; additional rows may remain.' if counts['scanned']>=run.limit else 'Selected dataset traversal completed.'};run.save(update_fields=['summary'])
