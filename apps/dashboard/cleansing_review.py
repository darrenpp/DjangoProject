"""Only officer-controlled, compare-and-swap changes to whitelisted data fields."""
from datetime import date
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.utils import timezone
from .cleansing_models import CleansingProposal,CleansingChange,CleansingRelationship
from .cleansing_sources import get_record,values,digest,EDITABLE
from .access import can_manage_regulatory_operations
from .institution_lists import _scope
from .analytics_views import audit


def check_actor(user,scope):
    if not user.is_active or not can_manage_regulatory_operations(user) or _scope(user,scope)!=scope:raise PermissionDenied


def typed_patch(obj,dataset,patch,validate_dates=True):
    if not isinstance(patch,dict) or not patch or set(patch)-EDITABLE[dataset]:raise ValidationError('Only approved data-quality fields can be corrected. Identity numbers, names and legal statuses are excluded.')
    result={}
    for field,value in patch.items():
        model_field=obj._meta.get_field(field)
        result[field]=model_field.clean(value,obj)
        if validate_dates and field in {'dob','date_of_birth'} and result[field] and (result[field]>timezone.localdate() or result[field].year<1900):raise ValidationError('Birth date requires a valid source-supported date.')
    return result


def invalidate(scope,obj,dataset):
    from .report_freshness import mark_report_data_changed
    mark_report_data_changed(scope,reason='Officer-reviewed cleansing correction',source_label=dataset+':'+str(obj.pk))
    if dataset=='lifecycle':
        from .cleansing_summaries import rebuild_snapshot_summaries
        rebuild_snapshot_summaries(obj.snapshot_id)


@transaction.atomic
def decide(pk,user,action,reference,confirmed=False,refresh=True):
    item=CleansingProposal.objects.select_for_update().get(pk=pk)
    check_actor(user,item.scope)
    if item.status not in {'open','information_requested'}:raise ValidationError('Proposal already decided. Reload the latest review state.')
    if not reference or not reference.strip():raise ValidationError('An evidence/decision reference is required.')
    reference=reference.strip()[:4000]
    if action in {'reject','request_information'}:
        item.status='rejected' if action=='reject' else 'information_requested'
    elif action=='accept':
        if not confirmed:raise ValidationError('Confirm that you independently checked the evidence before accepting.')
        obj=get_record(item.scope,item.dataset,item.object_id,lock=True)
        if digest(obj,item.dataset)!=item.source_digest:
            item.status='stale';item.save(update_fields=['status'])
            audit(user,'cleansing_proposal_stale',item,{'reference':reference})
            return item
        if item.action=='correction':
            patch=typed_patch(obj,item.dataset,item.proposed)
            before={field:values(obj,item.dataset).get(field) for field in patch}
            update=dict(patch)
            if hasattr(obj,'updated_at'):update['updated_at']=timezone.now()
            # Do not run unrelated model save hooks, infer approval, or rewrite
            # original source cells. Every typed correction has its own history.
            type(obj).objects.filter(pk=obj.pk).update(**update)
            obj.refresh_from_db()
            after={field:values(obj,item.dataset).get(field) for field in patch}
            CleansingChange.objects.create(proposal=item,before=before,after=after,before_digest=item.source_digest,after_digest=digest(obj,item.dataset),actor=user,reference=reference)
            if refresh:invalidate(item.scope,obj,item.dataset)
        elif item.action in {'identity','renewal','source_version'}:
            if item.severity=='conflict':raise ValidationError('Conflicting identity evidence cannot be confirmed. Resolve the conflict and run a new review.')
            partner=next((row for row in item.evidence if row.get('dataset') and row.get('id')),None)
            if not partner:raise ValidationError('Missing paired source evidence.')
            other=get_record(item.scope,partner['dataset'],partner['id'],lock=True)
            if digest(other,partner['dataset'])!=partner.get('digest'):
                item.status='stale';item.save(update_fields=['status']);return item
            if item.action=='source_version' and partner.get('signature','').startswith('facts:'):
                from .cleansing_agents import lifecycle_signature
                if 'facts:'+lifecycle_signature(obj)!=partner['signature'] or 'facts:'+lifecycle_signature(other)!=partner['signature']:
                    item.status='stale';item.save(update_fields=['status'])
                    audit(user,'cleansing_version_stale',item,{'reference':reference})
                    return item
            CleansingRelationship.objects.create(proposal=item,scope=item.scope,kind=item.action,left_dataset=item.dataset,left_id=item.object_id,
                right_dataset=partner['dataset'],right_id=partner['id'],confirmed_by=user,reference=reference)
            # This is an evidence link between source observations, never a
            # master-record merge or independent legal identity verification.
        else:raise ValidationError('An issue or AI advisory cannot be accepted as a data correction. Provide source-supported field evidence or request information.')
        item.status='accepted'
    else:raise ValidationError('Unknown decision.')
    item.decided_by=user;item.decided_at=timezone.now();item.decision_reference=reference;item.save()
    audit(user,'cleansing_'+action,item,{'reference':reference,'status':item.status,'fields':list(item.proposed)})
    return item


@transaction.atomic
def reverse(pk,user,reference):
    item=CleansingProposal.objects.select_for_update().get(pk=pk);check_actor(user,item.scope)
    if item.status!='accepted':raise ValidationError('Only accepted corrections/links can be reversed.')
    if not reference or not reference.strip():raise ValidationError('A reversal/correction reference is required.')
    if item.action=='correction':
        change=CleansingChange.objects.select_for_update().get(proposal=item)
        obj=get_record(item.scope,item.dataset,item.object_id,lock=True)
        if digest(obj,item.dataset)!=change.after_digest:raise ValidationError('The record changed after this correction. Reconcile it manually; automatic reversal is blocked.')
        patch=typed_patch(obj,item.dataset,change.before,validate_dates=False)
        # Reversal may restore a pre-existing invalid birth date; restoring the
        # exact original is permitted only through this audited reversal path.
        if hasattr(obj,'updated_at'):patch['updated_at']=timezone.now()
        type(obj).objects.filter(pk=obj.pk).update(**patch)
        change.reversed_at=timezone.now();change.reversed_by=user;change.reversal_reference=reference[:4000];change.save()
        obj.refresh_from_db();invalidate(item.scope,obj,item.dataset)
    else:
        link=CleansingRelationship.objects.select_for_update().get(proposal=item)
        link.reversed_at=timezone.now();link.reversed_by=user;link.reversal_reference=reference[:4000];link.save()
    item.status='reversed';item.save(update_fields=['status'])
    audit(user,'cleansing_reversed',item,{'reference':reference[:4000]})
    return item
