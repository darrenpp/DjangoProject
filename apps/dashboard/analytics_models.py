"""Evidence used for analytics is separate from legal registration decisions."""
from django.conf import settings
from django.db import models
import uuid

OFFICES = [('nursing', 'Nursing Council'), ('medical', 'Medical Board')]


class AnalyticsIdentityLink(models.Model):
    scope = models.CharField(max_length=12, choices=OFFICES)
    canonical_key = models.UUIDField(default=uuid.uuid4, db_index=True)
    subject_model = models.CharField(max_length=40)
    subject_id = models.PositiveIntegerField()
    proof_reference = models.CharField(max_length=255)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawal_reason = models.CharField(max_length=255, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['scope', 'subject_model', 'subject_id'], condition=models.Q(withdrawn_at__isnull=True), name='analytics_active_identity_link')]


class AnalyticsEvidence(models.Model):
    KINDS = [('authority', 'Practice authority evidence'), ('posting', 'Confirmed employment'),
             ('education', 'Education cohort'), ('population', 'Population denominator'),
             ('benchmark', 'Approved staffing benchmark')]
    scope = models.CharField(max_length=12, choices=OFFICES, db_index=True)
    kind = models.CharField(max_length=20, choices=KINDS, db_index=True)
    subject_model = models.CharField(max_length=40, blank=True)
    subject_id = models.PositiveIntegerField(null=True, blank=True)
    reference = models.CharField(max_length=200)
    source = models.CharField(max_length=255)
    method = models.CharField(max_length=200)
    province = models.CharField(max_length=120, blank=True, db_index=True)
    district = models.CharField(max_length=120, blank=True)
    cadre = models.CharField(max_length=150, blank=True, db_index=True)
    facility = models.ForeignKey('workforce.Facility', on_delete=models.PROTECT, null=True, blank=True)
    institution = models.ForeignKey('workforce.TrainingInstitution', on_delete=models.PROTECT, null=True, blank=True)
    effective_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    confirmed_on = models.DateField()
    authority_type = models.CharField(max_length=60, blank=True)
    authority_status = models.CharField(max_length=20, default='current', choices=[('current', 'Current'), ('restricted', 'Restricted'), ('suspended', 'Suspended'), ('revoked', 'Revoked')])
    application = models.ForeignKey('workforce.Application', on_delete=models.PROTECT, null=True, blank=True)
    previous_authority = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True)
    renewal_due = models.DateField(null=True, blank=True, db_index=True)
    renewal_eligible = models.BooleanField(default=True)
    fte = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    hours_per_week = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    cohort_year = models.PositiveIntegerField(null=True, blank=True)
    population = models.PositiveIntegerField(null=True, blank=True)
    boundary_version = models.CharField(max_length=120, blank=True)
    value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text='Benchmark practitioners per 10,000 population')
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawal_reason = models.CharField(max_length=255, blank=True)
    withdrawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['scope', 'kind', 'reference'], name='analytics_evidence_reference')]
        indexes = [models.Index(fields=['scope', 'kind', 'effective_date'])]


class AnalyticsSavedView(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    scope = models.CharField(max_length=12, choices=OFFICES)
    name = models.CharField(max_length=100)
    filters = models.JSONField(default=dict)
    tab = models.CharField(max_length=30, default='overview')
    configuration = models.JSONField(default=dict)
    scheduled = models.BooleanField(default=False)
    rolling_as_of = models.BooleanField(default=True)
    alert_metric = models.CharField(max_length=50, blank=True)
    alert_threshold = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner', 'scope', 'name'], name='analytics_view_owner_name')]


class AnalyticsSnapshot(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    scope = models.CharField(max_length=12, choices=OFFICES, db_index=True)
    name = models.CharField(max_length=100)
    payload = models.JSONField()
    checksum = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


class AnalyticsAlert(models.Model):
    view = models.ForeignKey(AnalyticsSavedView, on_delete=models.CASCADE)
    snapshot = models.ForeignKey(AnalyticsSnapshot, on_delete=models.PROTECT)
    metric = models.CharField(max_length=50)
    observed = models.PositiveIntegerField()
    threshold = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class AnalyticsRelease(models.Model):
    """Fixed, suppressed output; no public route or unrestricted queries."""
    snapshot = models.ForeignKey(AnalyticsSnapshot, on_delete=models.PROTECT)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    approval_reference = models.CharField(max_length=255)
    minimum_cell = models.PositiveIntegerField(default=5)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
