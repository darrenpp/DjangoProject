"""Medical Board source reconciliation and independently authorised case workflows."""
from django.conf import settings
from django.db import models

class MedicalImportReviewRow(models.Model):
    batch=models.ForeignKey('workforce.DataImportBatch',on_delete=models.PROTECT,related_name='medical_review_rows')
    sheet=models.ForeignKey('workforce.ImportedWorkbookSheet',on_delete=models.PROTECT)
    source_row=models.PositiveIntegerField()
    fingerprint=models.CharField(max_length=64,db_index=True)
    status=models.CharField(max_length=24,default='under_review',choices=[('under_review','Under review'),('accepted','Data accepted'),('duplicate','Duplicate'),('rejected','Rejected')],db_index=True)
    category=models.CharField(max_length=150,db_index=True)
    target_model=models.CharField(max_length=40,default='other')
    full_name=models.CharField(max_length=255,blank=True,db_index=True)
    first_name=models.CharField(max_length=100,blank=True)
    last_name=models.CharField(max_length=100,blank=True)
    date_of_birth=models.DateField(null=True,blank=True)
    gender=models.CharField(max_length=20,blank=True)
    nationality=models.CharField(max_length=100,blank=True)
    applicant_type=models.CharField(max_length=20,blank=True)
    marital_status=models.CharField(max_length=40,blank=True)
    phone=models.CharField(max_length=100,blank=True)
    email=models.CharField(max_length=255,blank=True)
    address=models.TextField(blank=True)
    practitioner_number=models.CharField(max_length=100,blank=True,db_index=True)
    full_registration_number=models.CharField(max_length=100,blank=True)
    provisional_number=models.CharField(max_length=100,blank=True)
    licence_number=models.CharField(max_length=100,blank=True)
    certificate_number=models.CharField(max_length=100,blank=True)
    specialist_number=models.CharField(max_length=100,blank=True)
    archive_reference=models.CharField(max_length=255,blank=True)
    qualification=models.CharField(max_length=255,blank=True)
    specialty=models.CharField(max_length=255,blank=True)
    employer=models.CharField(max_length=255,blank=True)
    employment_sector=models.CharField(max_length=100,blank=True)
    employment_status=models.CharField(max_length=100,blank=True)
    application_for=models.CharField(max_length=150,blank=True)
    source_status=models.CharField(max_length=150,blank=True)
    source_year=models.PositiveIntegerField(null=True,blank=True)
    next_due_date=models.DateField(null=True,blank=True)
    receipt_reference=models.CharField(max_length=150,blank=True)
    payment_date=models.DateField(null=True,blank=True)
    amount=models.DecimalField(max_digits=14,decimal_places=2,null=True,blank=True)
    remarks=models.TextField(blank=True)
    raw_payload=models.JSONField(default=dict)
    issues=models.JSONField(default=list)
    possible_existing_ids=models.JSONField(default=list)
    duplicate_of=models.ForeignKey('self',on_delete=models.PROTECT,null=True,blank=True)
    imported_record=models.ForeignKey('workforce.PracticingLicenseRecord',on_delete=models.PROTECT,null=True,blank=True)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_reference=models.TextField(blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['batch','sheet','source_row'],name='medical_source_review_row')]
        ordering=['-batch_id','sheet_id','source_row']

class MedicalImportPeriod(models.Model):
    row=models.ForeignKey(MedicalImportReviewRow,on_delete=models.PROTECT,related_name='periods')
    year=models.PositiveIntegerField()
    source_column=models.PositiveIntegerField()
    payment_date=models.DateField(null=True,blank=True)
    amount=models.DecimalField(max_digits=14,decimal_places=2,null=True,blank=True)
    receipt_reference=models.CharField(max_length=150,blank=True)
    raw_values=models.JSONField(default=dict)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['row','year','source_column'],name='medical_source_period')]

class MedicalWorkflowPolicy(models.Model):
    pathway=models.CharField(max_length=40,unique=True,choices=[('chw','CHW new registration'),('overseas','Overseas registration'),('renewal','Annual renewal')])
    version=models.CharField(max_length=50)
    approval_reference=models.TextField(blank=True)
    approved=models.BooleanField(default=False)
    required_evidence=models.JSONField(default=list)
    fee_schedule_reference=models.CharField(max_length=255,blank=True)
    certificate_rules_reference=models.TextField(blank=True)

class MedicalBoardCase(models.Model):
    application=models.OneToOneField('workforce.Application',on_delete=models.PROTECT,related_name='medical_case')
    pathway=models.CharField(max_length=40)
    state=models.CharField(max_length=30,default='submitted',db_index=True)
    assigned_officer=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='medical_board_cases')
    due_date=models.DateField(null=True,blank=True)
    evidence=models.JSONField(default=dict)
    fee_verification=models.JSONField(default=dict)
    recommendation=models.TextField(blank=True)
    decision=models.JSONField(default=dict)
    policy_snapshot=models.JSONField(default=dict)
    certificate_number=models.CharField(max_length=100,unique=True,null=True,blank=True)
    certificate=models.JSONField(default=dict)
    release=models.JSONField(default=dict)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)

class MedicalCaseTask(models.Model):
    case=models.ForeignKey(MedicalBoardCase,on_delete=models.PROTECT,related_name='tasks')
    step=models.CharField(max_length=40)
    assigned_group=models.CharField(max_length=100)
    completed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)
    completed_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['case','step'],name='medical_case_task_step')]

class MedicalCaseEvent(models.Model):
    case=models.ForeignKey(MedicalBoardCase,on_delete=models.PROTECT,related_name='events')
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    action=models.CharField(max_length=50)
    from_state=models.CharField(max_length=30)
    to_state=models.CharField(max_length=30)
    details=models.JSONField(default=dict)
    created_at=models.DateTimeField(auto_now_add=True)
