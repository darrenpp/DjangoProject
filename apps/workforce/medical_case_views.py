from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError,PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render,redirect,get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET,require_http_methods,require_POST
from apps.dashboard.access import is_medical_board_staff,can_manage_regulatory_operations
from apps.workforce.models import MedicalBoardCase,MedicalWorkflowPolicy,Application
from .services.medical_case_workflow import act,authorised,ensure_case

@login_required
@never_cache
@require_GET
def queue(request):
    if not is_medical_board_staff(request.user):raise Http404
    rows=MedicalBoardCase.objects.select_related('application','assigned_officer').order_by('-updated_at')
    state=request.GET.get('state','')
    if state:rows=rows.filter(state=state)
    return render(request,'workforce/medical_case_queue.html',{'page':Paginator(rows,30).get_page(request.GET.get('page')),'selected_state':state,'policies':MedicalWorkflowPolicy.objects.all()})

@login_required
@never_cache
@require_POST
def open_case(request,pk):
    if not is_medical_board_staff(request.user) or not can_manage_regulatory_operations(request.user):raise PermissionDenied
    application=get_object_or_404(Application,pk=pk)
    case=ensure_case(application)
    if not case:raise Http404('No pending supported Medical Board pathway.')
    return redirect('medical_case_detail',pk=case.pk)

@login_required
@never_cache
@require_http_methods(['GET','POST'])
def detail(request,pk):
    if not is_medical_board_staff(request.user):raise Http404
    case=get_object_or_404(MedicalBoardCase.objects.select_related('application','assigned_officer'),pk=pk)
    error=''
    if request.method=='POST':
        try:
            act(case,request.user,request.POST.get('action',''),request.POST)
            return redirect('medical_case_detail',pk=case.pk)
        except ValidationError as exc:error='; '.join(exc.messages)
    policy=MedicalWorkflowPolicy.objects.filter(pathway=case.pathway).first()
    available=[]
    def add(step,action,label,fields):
        if authorised(request.user,step):available.append({'action':action,'label':label,'fields':fields})
    state=case.state
    if state=='submitted':add('intake','intake','Start Secretariat intake',[])
    if state in {'intake','fee_documents'}:
        add('intake','evidence','Accept independently checked evidence',['item','reference','method','source'])
        add('finance','fee','Verify official receipt',['receipt','amount','fee_schedule_reference'])
    if state=='fee_documents':add('intake','send_to_registrar','Send complete file to Registrar',[])
    if state=='registrar_vetting':add('vetting','recommend','Record Registrar recommendation',['reason'])
    if state=='board_decision':add('decision','decide','Record authorised Board decision',['outcome','reason','reference','method'])
    if state=='approved':add('certificate','prepare_certificate','Record certificate preparation',['certificate_number','reference'])
    if state=='certificate_prepared':add('decision','authorise_issue','Record signature and authorise issue',['reference','method'])
    if state=='issued':add('certificate','release','Record collection or secure dispatch',['recipient','authority','channel','reference'])
    if state=='released':add('certificate','close','Confirm acknowledgement and close',['reference'])
    if state in {'intake','fee_documents','registrar_vetting','board_decision'}:add('vetting' if state in {'registrar_vetting','board_decision'} else 'intake','request_information','Request missing information',['reason'])
    if state=='needs_information':add('intake','resume','Resume intake and recheck all evidence',[])
    return render(request,'workforce/medical_case_detail.html',{'case':case,'policy':policy,'available':available,'events':case.events.select_related('actor').order_by('created_at'),'error':error,'required_items':policy.required_evidence if policy else []})
