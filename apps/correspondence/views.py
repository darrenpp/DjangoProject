import json
from functools import wraps
from django.core.exceptions import PermissionDenied, ValidationError, ImproperlyConfigured
from django.conf import settings
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import JsonResponse, HttpResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.http import require_http_methods
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from apps.accounts.security import session_has_valid_mfa
from .models import Note, Membership
from .services import member, can_read, revise, transition, event, RELEASED
from .crypto import decrypt

def secure(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not settings.DEBUG and not request.is_secure():
            return JsonResponse({"error": "HTTPS is required for secure correspondence."}, status=403)
        if not request.user.is_authenticated or not member(request.user):
            if view.__name__ == 'workspace':
                return redirect('correspondence:correspondence_sign_in')
            raise PermissionDenied
        if not session_has_valid_mfa(request, request.user):
            return JsonResponse({"error": "Verify MFA before opening this workspace."}, status=403)
        try:
            response = view(request, *args, **kwargs)
        except IntegrityError:
            response = JsonResponse({"error": "Reference or action already exists. Refresh and retry."}, status=409)
        except ValidationError as exc:
            response = JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        except (ValueError, KeyError, TypeError):
            response = JsonResponse({"error": "Invalid request."}, status=400)
        except ImproperlyConfigured:
            response = JsonResponse({"error": "Managed encryption is not configured. Contact the workspace administrator."}, status=503)
        response["Cache-Control"] = "no-store, private"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    return wrapped

@secure
@require_http_methods(["GET"])
def workspace(request):
    from apps.dashboard.platform_resilience import current_platform_status
    configured = bool(settings.CORRESPONDENCE_KEY_PROVIDER)
    if settings.CORRESPONDENCE_KEY_PROVIDER == 'apps.correspondence.providers.VaultTransitProvider':
        configured = all(getattr(settings, key, '') for key in ('CORRESPONDENCE_VAULT_URL','CORRESPONDENCE_VAULT_KEY','CORRESPONDENCE_VAULT_TOKEN_FILE'))
    return render(request, "correspondence/workspace.html", {"workspace_role": member(request.user).role,
        "connection_mode": current_platform_status()['mode'], "key_configured": configured})

@sensitive_post_parameters()
@secure
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def registry(request):
    if request.method == "GET":
        notes = Note.objects.filter(Q(staff=request.user) | Q(recipients=request.user, state__in=RELEASED)).distinct().order_by("-created_at")
        return JsonResponse({"notes": [{"id": str(n.pk), "reference": n.reference, "sensitivity": n.sensitivity,
            "state": n.state, "version": n.current_version, "assigned": n.staff.filter(pk=request.user.pk).exists(), "reviewer": n.reviewer_id == request.user.pk, "approver": n.approver_id == request.user.pk, "signature_required": n.signature_required, "inbox": n.recipients.filter(pk=request.user.pk).exists() and n.state in RELEASED} for n in notes]})
    if member(request.user).role != "registry":
        raise PermissionDenied
    data = json.loads(request.POST["metadata"])
    data['reviewer'] = int(data['reviewer'])
    data['approver'] = int(data['approver'])
    data['staff'] = [int(value) for value in data.get('staff', [])]
    data['recipients'] = [int(value) for value in data['recipients']]
    recipients = list(Membership.objects.filter(active=True, user__is_active=True, user_id__in=data["recipients"]).values_list("user_id", flat=True))
    if not recipients or len(recipients) != len(set(data["recipients"])):
        raise ValidationError("Select active workspace recipients.")
    staff = set(data.get("staff", [])) | {request.user.pk, data["reviewer"], data["approver"]}
    if Membership.objects.filter(active=True, user__is_active=True, user_id__in=staff).count() != len(staff):
        raise ValidationError("Assigned officers require active membership.")
    if data["approver"] == request.user.pk or data["sensitivity"] not in {"official", "confidential", "restricted"}:
        raise ValidationError("Choose an independent approver and valid sensitivity.")
    reference = data["reference"].strip()
    if not reference or len(reference) > 100 or Note.objects.filter(reference=reference).exists():
        raise ValidationError("A unique reference of up to 100 characters is required.")
    with transaction.atomic():
        note = Note.objects.create(reference=reference, sensitivity=data["sensitivity"], creator=request.user,
            reviewer_id=data["reviewer"], approver_id=data["approver"], signature_required=bool(data.get("signature_required")))
        note.staff.set(staff)
        note.recipients.set(recipients)
        note = revise(note, request.user, data["subject"], data["body"], uploads(request))
        event(note, request.user, "registered")
    return JsonResponse({"id": str(note.pk)}, status=201)

def uploads(request):
    files = request.FILES.getlist("attachments")
    if sum(f.size for f in files) > 10*1024*1024 or len(files) > 20:
        raise ValidationError("Maximum 20 attachments and 10 MB per package.")
    return [(f.name, f.read()) for f in files]

@sensitive_post_parameters()
@secure
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def detail(request, pk):
    note = get_object_or_404(Note, pk=pk)
    if not can_read(note, request.user):
        raise PermissionDenied
    if request.method == "POST":
        action = request.POST["action"]
        if action == "revise":
            revise(note, request.user, request.POST["subject"], request.POST["body"], uploads(request), int(request.POST["version"]))
        elif action == "sign":
            from .signing import sign
            upload = request.FILES.get('signature')
            if not upload or upload.size > 16384:
                raise ValidationError('Upload a detached signature of up to 16 KB.')
            sign(note, request.user, int(request.POST['credential']), upload.read())
        else:
            transition(note, request.user, action, int(request.POST["version"]))
        return JsonResponse({"ok": True})
    package = note.packages.get(version=note.current_version)
    payload = decrypt(package.ciphertext, f"{note.pk}:{package.version}")
    import hashlib
    if hashlib.sha256(payload).hexdigest() != package.digest:
        raise ValidationError("Package integrity verification failed.")
    from .signing import manifest
    import base64
    data = json.loads(payload)
    data['manifest'] = manifest(note).decode()
    signature = note.signatures.filter(version=note.current_version).first()
    data['signature'] = ({'signature_base64': base64.b64encode(bytes(signature.signature)).decode(),
        'certificate_pem': signature.certificate_pem, 'fingerprint': signature.fingerprint,
        'signer_id': signature.signer_id} if signature else None)
    event(note, request.user, "opened")
    response = HttpResponse(json.dumps(data), content_type="application/json")
    response["Content-Disposition"] = 'attachment; filename="secure-package.json"'
    return response

@secure
@require_http_methods(["GET"])
def officers(request):
    return JsonResponse({"officers": list(Membership.objects.filter(active=True, user__is_active=True).values("user_id", "user__username", "role"))})

@secure
@require_http_methods(["GET"])
def audit(request, pk):
    note = get_object_or_404(Note, pk=pk)
    if not can_read(note, request.user) or not note.staff.filter(pk=request.user.pk).exists():
        raise PermissionDenied
    return JsonResponse({"events": list(note.events.order_by("id").values("actor_id", "action", "version", "digest", "created_at")),
        "receipts": list(note.receipts.values("recipient_id", "acknowledged_at"))})

@secure
@require_http_methods(["GET"])
def credentials(request):
    from .models import SigningCertificate
    return JsonResponse({"credentials": list(SigningCertificate.objects.filter(signatory=request.user, active=True).values("id", "label"))})


from django.views.decorators.cache import never_cache

@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def sign_in(request):
    from django.contrib.auth import authenticate, login, logout
    from apps.accounts.security import (clear_staff_mfa_session, create_staff_mfa_challenge,
        audit_security_event)
    if not settings.DEBUG and not request.is_secure():
        return HttpResponse('HTTPS is required.', status=403)
    if request.user.is_authenticated and member(request.user) and session_has_valid_mfa(request, request.user):
        return redirect('correspondence:workspace')
    error = ''
    if request.method == 'POST':
        username = str(request.POST.get('username') or '').strip()
        user = authenticate(request, username=username, password=request.POST.get('password', ''))
        from apps.accounts.views import _staff_login_approval_error
        if user is None or not member(user) or _staff_login_approval_error(user):
            error = 'Sign-in failed. Check your username, password and active correspondence membership.'
            audit_security_event('LOGIN_FAILED', username=username, request=request,
                details={'login_mode': 'correspondence'})
        else:
            login(request, user)
            clear_staff_mfa_session(request, clear_local_code=True)
            try:
                create_staff_mfa_challenge(user, request=request)
            except Exception:
                logout(request)
                error = 'Verification could not be delivered. Contact the platform administrator.'
                audit_security_event('LOGIN_FAILED', user=user, request=request,
                    details={'login_mode': 'correspondence', 'reason': 'mfa_delivery_unavailable'})
            else:
                request.session['staff_mfa_next_url'] = '/correspondence/'
                audit_security_event('LOGIN_SUCCESS', user=user, request=request,
                    details={'login_mode': 'correspondence'})
                return redirect('staff_mfa_verify')
    return render(request, 'correspondence/sign_in.html', {'error': error})
