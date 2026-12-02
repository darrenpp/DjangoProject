import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from functools import wraps
from django.core import signing
from django.conf import settings
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError,transaction
from django.db.models import Count,Q,Min
from django.http import FileResponse,Http404,JsonResponse
from django.shortcuts import get_object_or_404,redirect,render
from django.urls import reverse as url
from django.utils import timezone
from django.views.decorators.http import require_GET,require_POST
from .analytics_views import scoped as api_scoped,audit,identifier
from .cleansing_models import CleansingRun,CleansingProposal,CleansingChange,CleansingRelationship,CleansingDocument
from .cleansing_sources import querysets,get_record,values,digest,lineage,EDITABLE
from .cleansing_agents import AGENTS,checks,proposal
from .cleansing_review import check_actor,decide,reverse,typed_patch
from .cleansing_local import runtime_status


def scoped(view):
    @api_scoped
    @wraps(view)
    def wrapped(request,*args,**kwargs):
        try:return view(request,*args,**kwargs)
        except ValidationError as error:
            if 'application/json' in request.headers.get('Accept',''):raise
            return render(request,'dashboard/cleansing_error.html',{'error':'; '.join(error.messages),'scope':request.analytics_scope},status=400)
    return wrapped


def stats(scope):
    rows=CleansingProposal.objects.filter(scope=scope)
    return {'open':rows.filter(status='open').count(),'awaiting_evidence':rows.filter(status='information_requested').count(),
            'field_corrections':CleansingChange.objects.filter(proposal__scope=scope,reversed_at__isnull=True).count(),
            'confirmed_source_links':CleansingRelationship.objects.filter(scope=scope,reversed_at__isnull=True).count(),
            'resolved_after_recheck':rows.filter(status='resolved_after_recheck').count(),'rejected':rows.filter(status='rejected').count(),
            'stale':rows.filter(status='stale').count(),'reversed':rows.filter(status='reversed').count()}


@scoped
@require_GET
def workbench(request):
    scope=request.analytics_scope;rows=CleansingProposal.objects.filter(scope=scope).select_related('run','decided_by')
    for key,allowed in [('status',{'open','accepted','rejected','information_requested','stale','reversed','resolved_after_recheck'}),('agent',set(AGENTS)),('dataset',set(querysets(scope)))]:
        value=request.GET.get(key,'open' if key=='status' else '')
        if value and value!='all':
            if value not in allowed:raise ValidationError('Invalid review filter.')
            rows=rows.filter(**{key:value})
    if request.GET.get('run'):rows=rows.filter(run_id=identifier(request.GET['run']))
    if request.GET.get('q'):
        query=request.GET['q'][:150];rows=rows.filter(Q(original__full_name__icontains=query)|Q(explanation__icontains=query))
    page=Paginator(rows.order_by('-created_at','-pk'),25).get_page(request.GET.get('page'))
    params=request.GET.copy();params.pop('page',None)
    from .access import can_manage_regulatory_operations
    groups=CleansingProposal.objects.filter(scope=scope,status='open',agent='standardizer',action='correction').order_by().values('dataset','proposed').annotate(total=Count('pk'),example=Min('pk')).order_by('-total')[:10]
    totals=stats(scope)
    labels={'open':'Open proposals','awaiting_evidence':'Awaiting information','field_corrections':'Accepted correction packages','confirmed_source_links':'Confirmed source links','resolved_after_recheck':'Issues resolved after recheck','rejected':'Rejected proposals','stale':'Stale proposals','reversed':'Reversed decisions'}
    cards=[{'key':key,'label':labels[key],'value':value} for key,value in totals.items()]
    return render(request,'dashboard/cleansing_workbench.html',{'scope':scope,'page':page,'stats':totals,'stat_cards':cards,'runs':CleansingRun.objects.filter(scope=scope).order_by('-created_at')[:8],
            'runtime':runtime_status(),'agents':AGENTS,'datasets':querysets(scope),'groups':groups,'params':params.urlencode(),'can_review':can_manage_regulatory_operations(request.user)})


@scoped
@require_POST
def start(request):
    scope=request.analytics_scope;check_actor(request.user,scope)
    dataset=request.POST.get('dataset','all')
    if dataset not in {'all',*querysets(scope)}:raise ValidationError('Dataset unavailable in this office.')
    limit=identifier(request.POST.get('limit','500'))
    if limit>250000:raise ValidationError('Maximum scan size is 250000 rows.')
    try:
        with transaction.atomic():run=CleansingRun.objects.create(scope=scope,dataset=dataset,limit=limit,use_model=request.POST.get('use_model')=='on',requested_by=request.user)
    except IntegrityError:raise ValidationError('This office already has a queued/running scan. Inspect or cancel that run first.') from None
    audit(request.user,'cleansing_scan_queued',run,{'scope':scope,'dataset':dataset,'limit':limit})
    logs=Path(settings.BASE_DIR)/'logs';logs.mkdir(exist_ok=True)
    try:
        with (logs/f'cleansing-run-{run.pk}.log').open('ab') as log:
            subprocess.Popen([sys.executable,str(Path(settings.BASE_DIR)/'manage.py'),'run_cleansing_workbench','--run-id',str(run.pk)],cwd=str(settings.BASE_DIR),stdout=log,stderr=log,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
    except Exception:
        run.status='failed';run.error='Local worker could not start.';run.save(update_fields=['status','error'])
    return redirect(url('cleansing_workbench')+'?scope='+scope)


@scoped
@require_POST
def cancel(request,pk):
    check_actor(request.user,request.analytics_scope)
    with transaction.atomic():
        run=get_object_or_404(CleansingRun.objects.select_for_update(),pk=pk,scope=request.analytics_scope,status__in=['queued','running'])
        run.status='cancelled';run.completed_at=timezone.now();run.save(update_fields=['status','completed_at'])
        audit(request.user,'cleansing_scan_cancelled',run)
    return redirect(url('cleansing_workbench')+'?scope='+request.analytics_scope)


@scoped
@require_GET
def progress(request):
    return JsonResponse({'stats':stats(request.analytics_scope),'runs':list(CleansingRun.objects.filter(scope=request.analytics_scope).order_by('-created_at').values('id','status','summary','error','created_at')[:8])})


@scoped
@require_GET
def detail(request,pk):
    item=get_object_or_404(CleansingProposal,pk=pk,scope=request.analytics_scope)
    try:obj=get_record(item.scope,item.dataset,item.object_id);current=values(obj,item.dataset);changed=digest(obj,item.dataset)!=item.source_digest
    except Http404:current={};changed=True
    from .access import can_manage_regulatory_operations
    return render(request,'dashboard/cleansing_proposal.html',{'item':item,'scope':item.scope,'current':current,'changed':changed,
        'diff':[{'field':field,'before':item.original.get(field),'after':value} for field,value in item.proposed.items()],
        'documents':item.documents.all(),'editable':EDITABLE[item.dataset],'can_review':can_manage_regulatory_operations(request.user),
        'change':CleansingChange.objects.filter(proposal=item).first(),'relationship':CleansingRelationship.objects.filter(proposal=item).first()})


@scoped
@require_GET
def record(request):
    dataset=request.GET.get('dataset','');obj=get_record(request.analytics_scope,dataset,identifier(request.GET.get('id')))
    raw=getattr(obj,'raw_payload',{}) or getattr(obj,'source_payload',{})
    return render(request,'dashboard/cleansing_record.html',{'scope':request.analytics_scope,'dataset':dataset,'record':obj,'values':values(obj,dataset),'lineage':lineage(obj,dataset),'raw':json.dumps(raw,indent=2,default=str)})


@scoped
def group_review(request,pk):
    if request.method not in {'GET','POST'}:raise ValidationError('Use GET or POST for group review.')
    check_actor(request.user,request.analytics_scope)
    example=get_object_or_404(CleansingProposal,pk=pk,scope=request.analytics_scope,agent='standardizer',action='correction')
    group=CleansingProposal.objects.filter(scope=example.scope,status='open',dataset=example.dataset,agent='standardizer',action='correction',proposed=example.proposed)
    if request.method=='POST':
        reference=request.POST.get('reference','').strip()
        ids=request.POST.get('proposal_ids','').split(',')
        if not reference or request.POST.get('confirmed')!='on':raise ValidationError('Review every displayed before/after value and provide an evidence reference.')
        if not ids or len(ids)>50:raise ValidationError('Review at most 50 displayed corrections at once.')
        ids=[identifier(value) for value in ids]
        try:selection=signing.loads(request.POST.get('selection',''),salt='cleansing-group',max_age=1800)
        except signing.BadSignature:raise ValidationError('Review selection expired or changed. Reload the batch before approving.') from None
        if selection!={'ids':ids,'user':request.user.pk,'scope':example.scope,'example':example.pk}:raise ValidationError('Only the displayed, signed review selection can be accepted.')
        with transaction.atomic():
            rows=list(group.select_for_update().filter(pk__in=ids).order_by('pk'))
            if len(rows)!=len(set(ids)):raise ValidationError('The group changed or contains records from another office/rule. Reload before deciding.')
            changed=set();accepted=0
            for row in rows:
                result=decide(row.pk,request.user,'accept',reference,True,refresh=False)
                if result.status=='accepted':
                    accepted+=1
                    obj=get_record(row.scope,row.dataset,row.object_id)
                    if row.dataset=='lifecycle':changed.add(obj.snapshot_id)
            if accepted:
                from .report_freshness import mark_report_data_changed
                mark_report_data_changed(example.scope,reason='Officer-reviewed normalization group',source_label='Cleansing group '+str(example.pk))
                from .cleansing_summaries import rebuild_snapshot_summaries
                for snapshot_id in changed:rebuild_snapshot_summaries(snapshot_id)
            audit(request.user,'cleansing_group_review',example,{'accepted':accepted,'stale':len(rows)-accepted,'reference':reference[:4000],'proposal_ids':ids})
        return redirect(url('cleansing_workbench')+'?scope='+example.scope+'&accepted='+str(accepted))
    selected=list(group.order_by('pk')[:50])
    for row in selected:row.review_diff=[{'field':field,'before':row.original.get(field),'after':value} for field,value in row.proposed.items()]
    selection=signing.dumps({'ids':[p.pk for p in selected],'user':request.user.pk,'scope':example.scope,'example':example.pk},salt='cleansing-group')
    return render(request,'dashboard/cleansing_group.html',{'scope':example.scope,'example':example,'rows':selected,'total':group.count(),'ids':','.join(str(p.pk) for p in selected),'selection':selection})


@scoped
@require_POST
def decision(request,pk):
    item=get_object_or_404(CleansingProposal,pk=pk,scope=request.analytics_scope)
    action=request.POST.get('action');reference=request.POST.get('reference','')
    if action=='reverse':reverse(item.pk,request.user,reference)
    elif action=='recheck':
        check_actor(request.user,item.scope)
        if item.action!='issue' or item.status not in {'open','information_requested'} or item.agent not in {'profiler','model'}:raise ValidationError('Only open profile/advisory issues can be rechecked.')
        if not reference.strip():raise ValidationError('A recheck reference is required.')
        with transaction.atomic():
            item=CleansingProposal.objects.select_for_update().get(pk=item.pk)
            obj=get_record(item.scope,item.dataset,item.object_id,lock=True)
            _,findings=checks(item.run,obj,item.dataset)
            if set(item.findings)&set(findings):raise ValidationError('Source checks still find one or more original issues. Correct the evidence first; dismissal is not resolution.')
            item.status='resolved_after_recheck';item.decided_by=request.user;item.decided_at=timezone.now();item.decision_reference=reference[:4000];item.save()
            audit(request.user,'cleansing_recheck_resolved',item,{'reference':reference[:4000],'checked_digest':digest(obj,item.dataset)})
    else:decide(item.pk,request.user,action,reference,request.POST.get('confirmed')=='on')
    return redirect(url('cleansing_proposal',args=[pk])+'?scope='+item.scope)


@scoped
@require_POST
def upload(request,pk):
    item=get_object_or_404(CleansingProposal,pk=pk,scope=request.analytics_scope);check_actor(request.user,item.scope)
    source=request.FILES.get('file')
    if not source or source.size>10*1024*1024:raise ValidationError('Upload a PDF/JPEG/PNG evidence file up to 10 MB.')
    data=source.read()
    if not (data.startswith(b'%PDF') or data.startswith(b'\x89PNG\r\n') or data.startswith(b'\xff\xd8\xff')):raise ValidationError('Supported evidence: PDF, PNG or JPEG.')
    from .cleansing_documents import extract
    pages,note=extract(data);source.seek(0)
    document=CleansingDocument.objects.create(proposal=item,file=source,uploaded_by=request.user,sha256=hashlib.sha256(data).hexdigest(),pages=pages,extraction_note=note)
    audit(request.user,'cleansing_evidence_uploaded',document,{'sha256':document.sha256,'pages_extracted':len(pages)})
    return redirect(url('cleansing_proposal',args=[pk])+'?scope='+item.scope)


@scoped
@require_GET
def download(request,pk):
    document=get_object_or_404(CleansingDocument.objects.select_related('proposal'),pk=pk,proposal__scope=request.analytics_scope)
    audit(request.user,'cleansing_evidence_download',document)
    response=FileResponse(document.file.open('rb'),as_attachment=True,filename=Path(document.file.name).name)
    response['X-Content-Type-Options']='nosniff';return response


@scoped
@require_POST
def evidenced_correction(request,pk):
    item=get_object_or_404(CleansingProposal,pk=pk,scope=request.analytics_scope);check_actor(request.user,item.scope)
    doc=get_object_or_404(CleansingDocument,pk=identifier(request.POST.get('document')),proposal__scope=item.scope,proposal=item)
    field=request.POST.get('field','');value=request.POST.get('value','').strip();page=request.POST.get('page','')
    source=next((p for p in doc.pages if str(p['page'])==page),None)
    if not value or not source or value not in source['text']:raise ValidationError('The proposed literal value must occur on the selected extracted source page. Never infer a missing value.')
    obj=get_record(item.scope,item.dataset,item.object_id)
    patch=typed_patch(obj,item.dataset,{field:value})
    prepared=proposal(item.run,obj,item.dataset,'evidence','correction','Officer-proposed correction from an attached private source page; independent review is still required.',
              patch=json.loads(json.dumps(patch,default=str)),extra=[{'reference':'private document '+str(doc.pk),'document_id':doc.pk,'sha256':doc.sha256,'page':int(page),'literal':value[:300],'proposed_by':request.user.pk}])
    prepared.save();audit(request.user,'cleansing_evidenced_proposal',prepared,{'document_id':doc.pk,'field':field})
    return redirect(url('cleansing_proposal',args=[prepared.pk])+'?scope='+item.scope)
