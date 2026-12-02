"""Nursing screening evidence, kept separate from approved/issued licences."""
import uuid

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

from .collection_storage import CollectionEvidenceStorage


class NursingScreeningCase(models.Model):
    REVIEW_STATES = [('review', 'Awaiting review'), ('follow_up', 'Follow-up required'),
                     ('ready', 'Ready to accept'), ('accepted', 'Linked to application'),
                     ('duplicate', 'Duplicate / excluded')]
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    case_key = models.CharField(max_length=64, unique=True, editable=False)
    cycle_date = models.DateField(default=timezone.localdate, db_index=True)
    source_batch = models.ForeignKey('workforce.DataImportBatch', null=True, blank=True,
                                    on_delete=models.PROTECT, related_name='screening_cases')
    source_sheet = models.CharField(max_length=255, blank=True)
    source_row = models.PositiveIntegerField(null=True, blank=True)
    source_payload = models.JSONField(default=dict, blank=True)
    full_name = models.CharField(max_length=255)
    provisional_number = models.CharField(max_length=100, blank=True)
    provisional_key = models.CharField(max_length=100, blank=True, db_index=True)
    country = models.CharField(max_length=100, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=20, blank=True)
    mobile = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    residential_address = models.TextField(blank=True)
    province = models.CharField(max_length=100, blank=True)
    employer_address = models.TextField(blank=True)
    institution = models.CharField(max_length=255, blank=True)
    qualification = models.CharField(max_length=255, blank=True)
    graduation_year = models.PositiveIntegerField(null=True, blank=True)
    checklist = models.JSONField(default=dict, blank=True)
    screening_comment = models.TextField(blank=True)
    on_approved_list = models.BooleanField(null=True, blank=True)
    recorded_total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    review_status = models.CharField(max_length=20, choices=REVIEW_STATES, default='review', db_index=True)
    review_notes = models.TextField(blank=True)
    follow_up_date = models.DateField(null=True, blank=True)
    issues = models.JSONField(default=list, blank=True)
    application = models.ForeignKey('workforce.Application', null=True, blank=True,
                                   on_delete=models.PROTECT, related_name='screening_cases')
    duplicate_of = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT,
                                    related_name='duplicate_cases')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                  related_name='created_screening_cases')
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='reviewed_screening_cases')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-cycle_date', 'full_name', 'pk']

    @property
    def label(self):
        return f'NC-SCR-{self.pk:06d}' if self.pk else 'New screening case'

    @property
    def has_follow_up_comment(self):
        return self.screening_comment.strip().casefold() != 'full license recommended'

    def __str__(self):
        return f'{self.label} | {self.full_name}'


class NursingScreeningDocument(models.Model):
    TYPES = [('nc2', 'NC2 application'), ('nc6', 'NC6 competency report'),
             ('provisional', 'Provisional certificate'), ('supervisor', 'Supervisor letter'),
             ('receipt', 'Receipt / bank evidence'), ('decision', 'Committee decision'), ('other', 'Other evidence')]
    case = models.ForeignKey(NursingScreeningCase, on_delete=models.PROTECT, related_name='documents')
    kind = models.CharField(max_length=20, choices=TYPES)
    file = models.FileField(storage=CollectionEvidenceStorage(), upload_to='screening/evidence/%Y/%m/',
                            validators=[FileExtensionValidator(['pdf', 'jpg', 'jpeg', 'png', 'tif', 'tiff'])])
    notes = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    uploaded_at = models.DateTimeField(auto_now_add=True)


class NursingScreeningPayment(models.Model):
    TYPES = [('registration', 'Full registration'), ('atp', 'ATP'), ('combined', 'Registration and ATP'), ('other', 'Other')]
    case = models.ForeignKey(NursingScreeningCase, on_delete=models.PROTECT, related_name='payments')
    kind = models.CharField(max_length=20, choices=TYPES)
    reference = models.CharField(max_length=100, blank=True)
    reference_key = models.CharField(max_length=100, blank=True, db_index=True)
    payment_date = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    raw_payload = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)
    evidence = models.ForeignKey(NursingScreeningDocument, null=True, blank=True, on_delete=models.PROTECT)
    receipt = models.OneToOneField('dashboard.Receipt', null=True, blank=True, on_delete=models.PROTECT,
                                  related_name='screening_payment')
    superseded_by = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT,
                                     related_name='superseded_payments')
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    verified_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['pk']

    def __str__(self):
        return f'{self.get_kind_display()} | {self.reference or "Reference missing"}'
