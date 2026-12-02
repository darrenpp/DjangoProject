"""Office-scoped cleansing proposals, decisions and reversible change evidence."""
from django.conf import settings
from django.db import models
from apps.workforce.collection_storage import CollectionEvidenceStorage


class CleansingRun(models.Model):
    scope=models.CharField(max_length=12,choices=[('nursing','Nursing Council'),('medical','Medical Board')],db_index=True)
    dataset=models.CharField(max_length=30,default='all')
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)
    status=models.CharField(max_length=16,default='queued',db_index=True)
    limit=models.PositiveIntegerField(default=500)
    use_model=models.BooleanField(default=False)
    summary=models.JSONField(default=dict)
    error=models.CharField(max_length=255,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    started_at=models.DateTimeField(null=True,blank=True)
    completed_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['scope'],condition=models.Q(status__in=['queued','running']),name='one_active_cleansing_run_office')]


class CleansingProposal(models.Model):
    run=models.ForeignKey(CleansingRun,on_delete=models.PROTECT,related_name='proposals')
    scope=models.CharField(max_length=12,db_index=True)
    dataset=models.CharField(max_length=30)
    object_id=models.PositiveBigIntegerField()
    agent=models.CharField(max_length=30,db_index=True)
    action=models.CharField(max_length=30)
    severity=models.CharField(max_length=12,default='review')
    status=models.CharField(max_length=24,default='open',db_index=True)
    rule_version=models.CharField(max_length=50)
    provider=models.CharField(max_length=60,default='local-rules')
    dedupe_key=models.CharField(max_length=64,unique=True)
    source_digest=models.CharField(max_length=64)
    original=models.JSONField(default=dict)
    proposed=models.JSONField(default=dict)
    evidence=models.JSONField(default=list)
    findings=models.JSONField(default=list)
    explanation=models.TextField()
    decided_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    decided_at=models.DateTimeField(null=True,blank=True)
    decision_reference=models.TextField(blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        indexes=[models.Index(fields=['scope','status','agent']),models.Index(fields=['scope','dataset','object_id'])]


class CleansingChange(models.Model):
    proposal=models.OneToOneField(CleansingProposal,on_delete=models.PROTECT)
    before=models.JSONField()
    after=models.JSONField()
    before_digest=models.CharField(max_length=64)
    after_digest=models.CharField(max_length=64)
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    reference=models.TextField()
    created_at=models.DateTimeField(auto_now_add=True)
    reversed_at=models.DateTimeField(null=True,blank=True)
    reversed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    reversal_reference=models.TextField(blank=True)


class CleansingRelationship(models.Model):
    proposal=models.OneToOneField(CleansingProposal,on_delete=models.PROTECT)
    scope=models.CharField(max_length=12,db_index=True)
    kind=models.CharField(max_length=24)
    left_dataset=models.CharField(max_length=30)
    left_id=models.PositiveBigIntegerField()
    right_dataset=models.CharField(max_length=30)
    right_id=models.PositiveBigIntegerField()
    confirmed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    reference=models.TextField()
    created_at=models.DateTimeField(auto_now_add=True)
    reversed_at=models.DateTimeField(null=True,blank=True)
    reversal_reference=models.TextField(blank=True)
    reversed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')


class CleansingDocument(models.Model):
    proposal=models.ForeignKey(CleansingProposal,on_delete=models.PROTECT,related_name='documents')
    file=models.FileField(storage=CollectionEvidenceStorage(),upload_to='cleansing/evidence/%Y/%m/')
    uploaded_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    sha256=models.CharField(max_length=64)
    pages=models.JSONField(default=list)
    extraction_note=models.CharField(max_length=255,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
