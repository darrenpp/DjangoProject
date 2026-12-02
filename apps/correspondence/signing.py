import json
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa, ec, padding
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from .models import Note, SigningCertificate, Signature
from .services import member, event

def manifest(note):
    package = note.packages.get(version=note.current_version)
    return json.dumps({"note": str(note.pk), "version": package.version, "sha256": package.digest}, sort_keys=True, separators=(",", ":")).encode()

@transaction.atomic
def sign(note, user, credential_id, signature):
    note = Note.objects.select_for_update().get(pk=note.pk)
    if not member(user) or member(user).role != 'signatory' or not note.staff.filter(pk=user.pk).exists() or note.state != 'signature':
        raise PermissionDenied
    credential = SigningCertificate.objects.filter(pk=credential_id, signatory=user, active=True).first()
    if not credential:
        raise PermissionDenied
    package = note.packages.get(version=note.current_version)
    if package.digest != note.approved_digest:
        raise ValidationError('Approval does not match current package.')
    try:
        cert = x509.load_pem_x509_certificate(credential.certificate_pem.encode())
        if not cert.not_valid_before_utc <= timezone.now() <= cert.not_valid_after_utc:
            raise ValueError('Expired certificate')
        usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        if not usage.digital_signature:
            raise ValueError('Certificate does not allow signatures')
        content = manifest(note)
        key = cert.public_key()
        if isinstance(key, rsa.RSAPublicKey) and key.key_size >= 2048:
            key.verify(signature, content, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256())
        elif isinstance(key, ec.EllipticCurvePublicKey) and key.key_size >= 256:
            key.verify(signature, content, ec.ECDSA(hashes.SHA256()))
        else:
            raise ValueError('Unsupported certificate key')
    except (ValueError, InvalidSignature, x509.ExtensionNotFound):
        raise ValidationError('Signature or approved certificate is invalid.') from None
    Signature.objects.create(note=note, version=note.current_version, signer=user, manifest=content,
        signature=signature, certificate_pem=credential.certificate_pem, fingerprint=cert.fingerprint(hashes.SHA256()).hex())
    note.state = 'approved'
    note.save()
    event(note, user, 'signed')
