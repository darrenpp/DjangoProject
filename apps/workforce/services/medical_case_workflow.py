"""Human-controlled Medical Board routing. No decisions inferred from imported data."""
from datetime import date
from decimal import Decimal,InvalidOperation
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from apps.dashboard.access import is_medical_board_staff,can_manage_regulatory_operations
from apps.workforce.models import Application,MedicalBoardCase,MedicalCaseTask,MedicalCaseEvent,MedicalWorkflowPolicy

GROUPS={'intake':'Medical Board Secretariat','finance':'Medical Board Finance','vetting':'Medical Board Registrar','decision':'Medical Board Chair','certificate':'Medical Board Certificate Officer'}
REQUIREMENTS={'chw':['identity','school_confirmation','training_completion'],
 'overseas':['passport','home_registration','good_standing','qualification_transcript','employment'],
 'renewal':['existing_registration','employment','professional_evidence','declarations']}

def pathway(application):
    if application.form_code in {'MD2','MBRN'}:return 'renewal'
    if application.form_code in {'CHW1','CHWP','CHWF'}:return 'chw'
    if application.form_code in {'MD1','HEO1','MBSP'} and ((application.payload or {}).get('applicant_type')=='overseas' or getattr(application.professional,'applicant_type','')=='overseas'):
        return 'overseas'
    return None

def seed_configuration():
    for group in GROUPS.values():Group.objects.get_or_create(name=group)
    for code,items in REQUIREMENTS.items():MedicalWorkflowPolicy.objects.get_or_create(pathway=code,defaults={'version':'draft-reference-20261123','required_evidence':items})

def ensure_case(application):
    code=pathway(application)
    if not code or application.status!='pending':return None
    case,_=MedicalBoardCase.objects.get_or_create(application=application,defaults={'pathway':code})
    for step,group in GROUPS.items():MedicalCaseTask.objects.get_or_create(case=case,step=step,defaults={'assigned_group':group})
    return case

def authorised(user,step):
    return bool(is_medical_board_staff(user) and can_manage_regulatory_operations(user) and user.groups.filter(name=GROUPS[step]).exists())

def required(data,key):
    value=str(data.get(key,'')).strip()
    if not value:raise ValidationError('Required: '+key.replace('_',' '))
    return value

def policy_for(case):
    policy=MedicalWorkflowPolicy.objects.filter(pathway=case.pathway).first()
    if not policy or not policy.required_evidence:raise ValidationError('Configure the pathway checklist before routing.')
    return policy

def complete(case,policy):
    if not case.fee_verification:raise ValidationError('Finance must verify the receipt first.')
    if any(case.evidence.get(item,{}).get('status')!='accepted' for item in policy.required_evidence):
        raise ValidationError('Accept every required evidence item before routing.')

@transaction.atomic
def act(case,user,action,data):
    case=MedicalBoardCase.objects.select_for_update().select_related('application').get(pk=case.pk)
    if case.updated_at!=parse_datetime(required(data,'version')):raise ValidationError('The case changed. Reload and review the latest file.')
    source=case.state
    if action=='intake' and case.state=='submitted':step='intake';case.state='intake'
    elif action=='evidence' and case.state in {'intake','fee_documents'}:
        step='intake';policy=policy_for(case);item=required(data,'item')
        if item not in policy.required_evidence:raise ValidationError('Unknown checklist item.')
        evidence={'status':'accepted','reference':required(data,'reference'),'method':required(data,'method'),'source':required(data,'source'),'verified_by':user.pk,'verified_at':timezone.now().isoformat()}
        case.evidence={**case.evidence,item:evidence};case.state='fee_documents'
    elif action=='fee' and case.state in {'intake','fee_documents'}:
        step='finance'
        try:amount=Decimal(required(data,'amount'))
        except InvalidOperation:raise ValidationError('Enter a valid verified amount.') from None
        if not amount.is_finite() or amount<0:raise ValidationError('Enter a nonnegative finite amount.')
        case.fee_verification={'receipt':required(data,'receipt'),'amount':str(amount),'fee_schedule_reference':required(data,'fee_schedule_reference'),'verified_by':user.pk,'verified_at':timezone.now().isoformat()};case.state='fee_documents'
    elif action=='send_to_registrar' and case.state=='fee_documents':
        step='intake';complete(case,policy_for(case));case.state='registrar_vetting'
    elif action=='recommend' and case.state=='registrar_vetting':
        step='vetting';complete(case,policy_for(case));case.recommendation=required(data,'reason');case.state='board_decision'
    elif action=='decide' and case.state=='board_decision':
        step='decision';policy=policy_for(case);complete(case,policy)
        if case.fee_verification.get('fee_schedule_reference')!=policy.fee_schedule_reference:
            raise ValidationError('Finance verification must match the approved fee schedule reference.')
        if not policy.approved or not policy.approval_reference or not policy.fee_schedule_reference or not policy.certificate_rules_reference:
            raise ValidationError('Agency-approved checklist, fee, signatory and certificate policy references are required before decisions.')
        outcome=required(data,'outcome')
        if outcome not in {'approved','rejected'}:raise ValidationError('Choose approved or rejected.')
        if outcome=='approved' and (not case.application.professional or case.application.identity_verification_status!='verified'):
            raise ValidationError('Link and independently verify the practitioner identity before approval.')
        case.decision={'outcome':outcome,'reason':required(data,'reason'),'reference':required(data,'reference'),'method':required(data,'method'),'actor':user.pk,'decided_at':timezone.now().isoformat()}
        case.policy_snapshot={'version':policy.version,'approval_reference':policy.approval_reference,'required_evidence':policy.required_evidence,'fee_schedule_reference':policy.fee_schedule_reference,'certificate_rules_reference':policy.certificate_rules_reference}
        case.state=outcome
    elif action=='prepare_certificate' and case.state=='approved':
        step='certificate';case.certificate_number=required(data,'certificate_number')
        if MedicalBoardCase.objects.exclude(pk=case.pk).filter(certificate_number=case.certificate_number).exists():raise ValidationError('Certificate number already used.')
        if len(case.certificate_number)>100:raise ValidationError('Certificate number is too long.')
        case.certificate={'number':case.certificate_number,'private_evidence_reference':required(data,'reference'),'prepared_by':user.pk,'prepared_at':timezone.now().isoformat()};case.state='certificate_prepared'
    elif action=='authorise_issue' and case.state=='certificate_prepared':
        step='decision';case.certificate={**case.certificate,'signature_reference':required(data,'reference'),'signature_method':required(data,'method'),'signed_by':user.pk,'signed_at':timezone.now().isoformat()};case.state='issued'
    elif action=='release' and case.state=='issued':
        step='certificate';case.release={'recipient':required(data,'recipient'),'collector_authority':required(data,'authority'),'channel':required(data,'channel'),'reference':required(data,'reference'),'released_by':user.pk,'released_at':timezone.now().isoformat()};case.state='released'
    elif action=='close' and case.state=='released':
        step='certificate';case.release={**case.release,'acknowledgement_reference':required(data,'reference')};case.state='closed'
    elif action=='request_information' and case.state in {'intake','fee_documents','registrar_vetting','board_decision'}:
        step='vetting' if case.state in {'registrar_vetting','board_decision'} else 'intake';required(data,'reason');case.state='needs_information'
    elif action=='resume' and case.state=='needs_information':
        step='intake';case.state='intake';case.evidence={};case.fee_verification={};case.recommendation=''
    else:raise ValidationError('This action is not available in the current case state.')
    if not authorised(user,step):raise PermissionDenied
    case.save()
    if action=='decide':
        application=case.application
        from apps.workforce.models import ApplicationStatusHistory
        ApplicationStatusHistory.objects.create(application=application,old_status=application.status,new_status=case.state,changed_by=user,reason=case.decision['reason'][:255],comment=case.decision['reference'])
        application.status=case.state;application.reviewed_by=user;application.reviewer_notes=case.decision['reason']
        application.approved_date=timezone.localdate() if case.state=='approved' else None
        application.save(update_fields=['status','reviewed_by','reviewer_notes','approved_date'])
    if action not in {'evidence','request_information','resume'}:case.tasks.filter(step=step).update(completed_by=user,completed_at=timezone.now())
    MedicalCaseEvent.objects.create(case=case,actor=user,action=action,from_state=source,to_state=case.state,details={key:str(value)[:4000] for key,value in data.items() if key not in {'csrfmiddlewaretoken','version'}})
    return case

@transaction.atomic
def reset_after_revision(application,user):
    case=MedicalBoardCase.objects.select_for_update().filter(application=application).first()
    if not case:return
    if case.state in {'approved','rejected','certificate_prepared','issued','released','closed'}:raise ValidationError('Final case content cannot be edited through the submission form.')
    old=case.state;case.state='intake';case.evidence={};case.fee_verification={};case.recommendation='';case.save()
    case.tasks.update(completed_by=None,completed_at=None)
    MedicalCaseEvent.objects.create(case=case,actor=user,action='submission_revised',from_state=old,to_state='intake',details={'recheck_required':True})
