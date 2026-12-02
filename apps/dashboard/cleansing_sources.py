"""Whitelisted office datasets and evidence fingerprints; no unrestricted SQL."""
import hashlib
import json
from django.http import Http404
from django.db.models import Q
from apps.workforce.models import PracticingLicenseRecord, MedicalImportReviewRow, NursingImportReviewRow, NursingScreeningCase
from .models import NursingLifecycleFact,NursingAnalyticsSnapshot,RegistryArchiveRecord

FIELDS={
 'activity':['full_name','first_name','last_name','registration_no','practitioner_number','gender','date_of_birth','province','category','institution_name','workplace_address','nationality','record_year','issued_date','payment_date','reference_number','record_type'],
 'lifecycle':['full_name','registration_no','practitioner_no','sex','dob','province','cadre','institution','facility','country','cycle_year','event_date','lifecycle_stage','record_quality'],
 'medical_review':['full_name','first_name','last_name','date_of_birth','gender','nationality','phone','email','province','practitioner_number','full_registration_number','provisional_number','licence_number','archive_reference','qualification','specialty','employer','source_year','status'],
 'nursing_review':['full_name','registration_no','cadre','cycle_year','status'],
 'screening':['full_name','provisional_number','sex','date_of_birth','province','employer_address','institution','graduation_year','review_status'],
 'versions':['source_file_name','source_file_hash','imported_rows','is_active'],
 'archive':['source_label','registration_no','practitioner_number','cadre','facility','province','record_year','archive_reason','archive_status','latest_renewal_year'],
}
EDITABLE={
 'activity':{'gender','date_of_birth','province','category','institution_name','workplace_address','nationality'},
 'lifecycle':{'sex','dob','province','cadre','institution','facility','country'},
 'medical_review':{'gender','date_of_birth','nationality','phone','email','qualification','specialty','employer'},
 'nursing_review':{'cadre'}, 'screening':{'sex','date_of_birth','province','employer_address','institution'},'versions':set(),
 'archive':{'cadre','facility','province'},
}


def querysets(scope):
    if scope=='nursing':
        return {'activity':PracticingLicenseRecord.objects.filter(target_model__in=['nursingprofessional','midwife','nurseaide','healthstudent']).exclude(batch__source_kind__startswith='medical'),
                'lifecycle':NursingLifecycleFact.objects.all(),'nursing_review':NursingImportReviewRow.objects.filter(batch__source_kind__startswith='nursing_').exclude(imported_record__batch__source_kind__startswith='medical').exclude(imported_record__target_model__in=['medicaldoctor','communityhealthworker','other']),
                'screening':NursingScreeningCase.objects.all(),'versions':NursingAnalyticsSnapshot.objects.all(),'archive':RegistryArchiveRecord.objects.filter(scope=scope)}
    if scope=='medical':
        return {'activity':PracticingLicenseRecord.objects.filter(Q(target_model__in=['medicaldoctor','communityhealthworker'])|Q(target_model='other',batch__source_kind__startswith='medical')).exclude(batch__source_kind__startswith='nursing'),
                'medical_review':MedicalImportReviewRow.objects.filter(batch__source_kind__startswith='medical'),'archive':RegistryArchiveRecord.objects.filter(scope=scope)}
    raise Http404


def get_record(scope,dataset,pk,lock=False):
    qs=querysets(scope).get(dataset)
    if qs is None:raise Http404('Dataset not in this office.')
    if lock:qs=qs.select_for_update()
    obj=qs.filter(pk=pk).first()
    if obj is None:raise Http404('Record not in this office.')
    return obj


def values(obj,dataset):
    return {name:json.loads(json.dumps(getattr(obj,name),default=str)) for name in FIELDS[dataset] if hasattr(obj,name)}


def digest(obj,dataset):
    data=values(obj,dataset)
    for name in ['raw_payload','evidence','source_row','source_sheet','source_sheet_name','source_year','batch_id','snapshot_id','updated_at','duplicate_of_id','imported_record_id','include_in_official_totals']:
        if hasattr(obj,name):data['_'+name]=getattr(obj,name)
    return hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()


def lineage(obj,dataset):
    if dataset=='versions':return [{'reference':'snapshot:'+str(obj.pk),'file':obj.source_file_name,'hash':obj.source_file_hash}]
    row={'reference':dataset+':'+str(obj.pk),'row':getattr(obj,'source_row',None),
         'sheet':getattr(obj,'source_sheet_name',getattr(obj,'source_sheet','')),'file':getattr(obj,'source_workbook','')}
    batch=getattr(obj,'batch',None) or getattr(obj,'source_batch',None)
    if batch:row.update(file=batch.source_file_name,batch_id=batch.pk)
    if dataset=='medical_review':row['sheet']=obj.sheet.sheet_name
    if dataset=='lifecycle':row['snapshot_id']=obj.snapshot_id
    return [row]
