import uuid
from django.conf import settings
from django.db import models

class Membership(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=[(x, x) for x in ("registry", "officer", "signatory")])
    active = models.BooleanField(default=True)

class Note(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=100, unique=True)
    sensitivity = models.CharField(max_length=20, choices=[(x, x) for x in ("official", "confidential", "restricted")])
    kind = models.CharField(max_length=20, default="departmental", choices=[(x, x) for x in ("departmental", "diplomatic", "briefing")])
    state = models.CharField(max_length=20, default="draft")
    signature_required = models.BooleanField(default=False)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_secure_notes")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="review_secure_notes")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="approve_secure_notes")
    staff = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="assigned_secure_notes")
    recipients = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="received_secure_notes")
    current_version = models.PositiveIntegerField(default=0)
    approved_digest = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class Package(models.Model):
    note = models.ForeignKey(Note, on_delete=models.PROTECT, related_name="packages")
    version = models.PositiveIntegerField()
    ciphertext = models.BinaryField()
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["note", "version"], name="secure_note_version")]

class Event(models.Model):
    note = models.ForeignKey(Note, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=30)
    version = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

class Receipt(models.Model):
    note = models.ForeignKey(Note, on_delete=models.PROTECT, related_name="receipts")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    acknowledged_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["note", "recipient"], name="secure_note_receipt")]

class SigningCertificate(models.Model):
    signatory = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    certificate_pem = models.TextField()
    active = models.BooleanField(default=True)
    label = models.CharField(max_length=100)

class Signature(models.Model):
    note = models.ForeignKey(Note, on_delete=models.PROTECT, related_name="signatures")
    version = models.PositiveIntegerField()
    signer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    manifest = models.BinaryField()
    signature = models.BinaryField()
    certificate_pem = models.TextField()
    fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["note", "version"], name="secure_package_signature")]
