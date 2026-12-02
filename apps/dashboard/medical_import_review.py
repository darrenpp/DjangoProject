"""Medical Board-only recent imports and correction/reconciliation screens."""
from pathlib import Path
from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count,Q
from django.http import FileResponse,Http404
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET,require_http_methods
from django.contrib.contenttypes.models import ContentType
from apps.dashboard.access import is_medical_board_staff,can_manage_regulatory_operations
from apps.workforce.models import MedicalImportReviewRow,DataImportBatch,PracticingLicenseRecord,MissingDataReview,AuditLog

FIELDS=['full_name','first_name','last_name','date_of_birth','gender','nationality','phone','email','address','practitioner_number','full_registration_number','provisional_number','licence_number','certificate_number','qualification','specialty','employer','employment_sector','employment_status','application_for','source_status','source_year','next_due_date','receipt_reference','payment_date','amount','remarks']
class ReviewForm(forms.ModelForm):
    reference=forms.CharField(label='Evidence / correction reference',widget=forms.Textarea(attrs={'rows':2}))
    class Meta:
        model=MedicalImportReviewRow
        fields=FIELDS
        widgets={name:forms.DateInput(attrs={'type':'date'}) for name in ['date_of_birth','payment_date','next_due_date']}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():field.widget.attrs['class']='form-control'
    def clean_email(self):
        value=self.cleaned_data.get('email','')
        if value:
            from django.core.validators import validate_email
            validate_email(value)
        return value

def notice():
    rows=MedicalImportReviewRow.objects.all()
    values=rows.aggregate(pending=Count('pk',filter=Q(status='under_review')),duplicates=Count('pk',filter=Q(status='duplicate')),accepted=Count('pk',filter=Q(status='accepted')))
    latest=DataImportBatch.objects.filter(medical_review_rows__isnull=False).distinct().order_by('-started_at').first()
    return {'medical_import_review_notice':{**values,'latest_batch':latest}}

def permitted(request):
    if not is_medical_board_staff(request.user):raise Http404('Medical Board review not available.')

@login_required
@never_cache
@require_GET
def index(request):
    permitted(request)
    rows=MedicalImportReviewRow.objects.select_related('batch','sheet')
    status=request.GET.get('status','under_review');query=request.GET.get('q','').strip();batch=request.GET.get('batch','');category=request.GET.get('category','')
    if status!='all':
        if status not in dict(MedicalImportReviewRow._meta.get_field('status').choices):raise Http404('Invalid status')
        rows=rows.filter(status=status)
    if batch:
        if not batch.isdecimal():raise Http404('Invalid batch')
        rows=rows.filter(batch_id=int(batch))
    if category:rows=rows.filter(category=category)
    if query:rows=rows.filter(Q(full_name__icontains=query)|Q(practitioner_number__icontains=query)|Q(archive_reference__icontains=query))
    params=request.GET.copy();params.pop('page',None)
    return render(request,'dashboard/medical_import_review.html',{**notice(),'page':Paginator(rows,30).get_page(request.GET.get('page')),'batches':DataImportBatch.objects.filter(medical_review_rows__isnull=False).distinct(),'categories':MedicalImportReviewRow.objects.order_by('category').values_list('category',flat=True).distinct(),'query':query,'selected_status':status,'selected_batch':batch,'selected_category':category,'page_query':params.urlencode()})

@login_required
@never_cache
@require_http_methods(['GET','POST'])
def detail(request,pk):
    permitted(request);row=get_object_or_404(MedicalImportReviewRow.objects.select_related('batch','sheet','reviewed_by','duplicate_of'),pk=pk)
    form=ReviewForm(request.POST or None,instance=row);error=''
    if request.method=='POST':
        if not can_manage_regulatory_operations(request.user):raise PermissionDenied
        if row.status not in {'under_review','duplicate'}:raise PermissionDenied('Reviewed rows are immutable; use the governed correction workflow.')
        if form.is_valid():
            action=request.POST.get('action');reference=form.cleaned_data['reference']
            with transaction.atomic():
                locked=MedicalImportReviewRow.objects.select_for_update().get(pk=row.pk)
                if locked.status not in {'under_review','duplicate'}:raise PermissionDenied
                before={key:str(getattr(locked,key)) for key in FIELDS}
                row=form.save(commit=False)
                if action=='accept' and (not row.full_name.strip() or row.duplicate_of_id):
                    error='A name is required, and duplicate candidates must be reconciled rather than accepted as new records.'
                elif action not in {'save','accept','reject','duplicate'}:error='Invalid review action.'
                else:
                    if action=='accept':
                        # Accepted source data remains independent from licence approval.
                        record=PracticingLicenseRecord.objects.create(batch=row.batch,sheet=row.sheet,record_type='workforce_listing',target_model=row.target_model,source_sheet_name=row.sheet.sheet_name,source_row=row.source_row,record_year=row.source_year,full_name=row.full_name,first_name=row.first_name,last_name=row.last_name,gender=row.gender,date_of_birth=row.date_of_birth,registration_no=row.full_registration_number or row.licence_number,practitioner_number=row.practitioner_number,applicant_type=row.applicant_type,nationality=row.nationality,qualification_name=row.qualification,specialty=row.specialty,category=row.category,workplace_address=row.employer,payment_date=row.payment_date,amount=row.amount,reference_number=row.receipt_reference,raw_payload={'office_scope':'medical','controlled_review_row':row.pk,'independent_registration_verification_required':True,'source_cells':row.raw_payload['cells']})
                        MissingDataReview.objects.create(content_type=ContentType.objects.get_for_model(record),object_id=record.pk,full_name=row.full_name,registration_no=record.registration_no,professional_type=row.target_model,source_label=row.sheet.sheet_name,source_row=row.source_row,status='under_review',severity='high',missing_count=1,missing_fields=['independent_registration_verification'])
                        row.imported_record=record;row.status='accepted'
                    elif action=='reject':row.status='rejected'
                    elif action=='duplicate':row.status='duplicate'
                    row.reviewed_by=request.user;row.reviewed_at=timezone.now();row.review_reference=reference;row.save()
                    AuditLog.objects.create(actor=request.user,action='medical_import_'+action,entity_type='MedicalImportReviewRow',entity_id=str(row.pk),old_values_json=before,new_values_json={'status':row.status,'reference':reference,'fields':{key:str(getattr(row,key)) for key in FIELDS}})
                    return redirect('medical_import_review_detail',pk=row.pk)
    return render(request,'dashboard/medical_import_review_detail.html',{'row':row,'form':form,'error':error,'can_review':can_manage_regulatory_operations(request.user) and row.status in {'under_review','duplicate'},'periods':row.periods.order_by('year','source_column')})

@login_required
@never_cache
@require_GET
def source_download(request,pk):
    permitted(request)
    batch=get_object_or_404(DataImportBatch.objects.filter(medical_review_rows__isnull=False).distinct(),pk=pk)
    root=Path(getattr(settings,'PRIVATE_COLLECTION_ROOT',Path(settings.BASE_DIR)/'private_collections'))/'medical_board_sources'
    path=Path(batch.source_file_path).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():raise Http404('Private source unavailable.')
    return FileResponse(path.open('rb'),as_attachment=True,filename=batch.source_file_name)
