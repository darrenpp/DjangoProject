import base64
import hashlib
import json
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from . import crypto
from .models import Event, Membership, Note, Package, Receipt

RELEASED = {"dispatched", "receipt", "archived"}

def member(user):
    return Membership.objects.filter(user=user, active=True, user__is_active=True).first()

def can_read(note, user):
    return bool(member(user) and (note.staff.filter(pk=user.pk).exists() or
        (note.state in RELEASED and note.recipients.filter(pk=user.pk).exists())))

def event(note, user, action):
    package = note.packages.filter(version=note.current_version).first()
    Event.objects.create(note=note, actor=user, action=action, version=note.current_version, digest=package.digest if package else "")

@transaction.atomic
@sensitive_variables()
def revise(note, user, subject, body, attachments, expected_version=None):
    note = Note.objects.select_for_update().get(pk=note.pk)
    if expected_version is not None and note.current_version != expected_version:
        raise ValidationError("The package changed. Refresh and review the current version.")
    if not member(user) or not note.staff.filter(pk=user.pk).exists() or note.state in RELEASED:
        raise PermissionDenied
    if len(subject) > 200 or len(body) > 200000 or sum(len(x[1]) for x in attachments) > 10*1024*1024:
        raise ValidationError("Package exceeds permitted size.")
    payload = json.dumps({"subject": subject, "body": body, "attachments": [
        {"name": name, "data": base64.b64encode(data).decode()} for name, data in attachments
    ]}, sort_keys=True, separators=(",", ":")).encode()
    version = note.current_version + 1
    ciphertext = crypto.encrypt(payload, f"{note.pk}:{version}")
    Package.objects.create(note=note, version=version, ciphertext=ciphertext, digest=hashlib.sha256(payload).hexdigest())
    note.current_version = version
    note.state = "draft"
    note.approved_digest = ""
    note.save()
    event(note, user, "revised")
    return note

@transaction.atomic
def transition(note, user, action, expected_version):
    note = Note.objects.select_for_update().get(pk=note.pk)
    if expected_version is not None and note.current_version != expected_version:
        raise ValidationError("The package changed. Refresh and review the current version.")
    if not can_read(note, user):
        raise PermissionDenied
    assigned = note.staff.filter(pk=user.pk).exists()
    if action == "acknowledge":
        if note.state not in {"dispatched", "receipt"} or not note.recipients.filter(pk=user.pk).exists():
            raise PermissionDenied
        _, created = Receipt.objects.get_or_create(note=note, recipient=user)
        if created:
            event(note, user, "acknowledged")
        if note.receipts.count() == note.recipients.count():
            note.state = "receipt"
    elif action == "submit" and note.state == "draft" and assigned and note.current_version:
        note.state = "review"
    elif action == "review" and note.state == "review" and user.pk == note.reviewer_id:
        note.state = "approval"
    elif action == "approve" and note.state == "approval" and user.pk == note.approver_id and user.pk != note.creator_id:
        package = note.packages.get(version=note.current_version)
        note.approved_digest = package.digest
        note.state = "signature" if note.signature_required else "approved"
    elif action == "dispatch" and note.state == "approved" and assigned and member(user).role == "registry":
        package = note.packages.get(version=note.current_version)
        if package.digest != note.approved_digest or not note.recipients.exists() or note.kind != "departmental":
            raise ValidationError("Only approved internal departmental packages can be dispatched.")
        if note.signature_required:
            from .models import SigningCertificate
            signature = note.signatures.filter(version=note.current_version).first()
            if not signature or not SigningCertificate.objects.filter(signatory=signature.signer, certificate_pem=signature.certificate_pem, active=True).exists():
                raise ValidationError("An active agency-approved package signature is required.")
        if any(not member(u) for u in note.recipients.all()):
            raise ValidationError("All recipients need active workspace membership.")
        note.state = "dispatched"
        from apps.notifications.models import Notification
        Notification.objects.bulk_create([Notification(user=u, subject="Secure correspondence waiting",
            message="Sign in with MFA at /correspondence/ to view your secure inbox.") for u in note.recipients.all()])
    elif action == "archive" and note.state == "receipt" and assigned and member(user).role == "registry":
        note.state = "archived"
    else:
        raise ValidationError("This action is not authorised in the current state.")
    note.save()
    if action != "acknowledge":
        event(note, user, action)
    return note
