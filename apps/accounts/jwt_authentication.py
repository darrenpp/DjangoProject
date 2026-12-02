"""Low-level JWT MFA guards safe to load from DRF's settings bootstrap."""

from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

from .security import (
    audit_security_event,
    create_staff_mfa_challenge,
    staff_mfa_required,
    staff_mfa_timeout_seconds,
    verify_staff_mfa_code,
)


MFA_USER_ID_CLAIM = "mfa_verified_user_id"
MFA_VERIFIED_AT_CLAIM = "mfa_verified_at"


def staff_account_is_api_approved(user):
    """Keep pending staff accounts out of every JWT-authenticated API."""

    approval_roles = set(getattr(user, "STAFF_LOGIN_APPROVAL_ROLES", ()))
    if getattr(user, "role", "") not in approval_roles:
        return True
    return bool(getattr(user, "has_required_staff_login_approvals", lambda: False)())


def _parse_mfa_verified_at(value):
    verified_at = parse_datetime(str(value or ""))
    if verified_at is None:
        return None
    if timezone.is_naive(verified_at):
        verified_at = timezone.make_aware(verified_at, timezone.get_current_timezone())
    return verified_at


def token_has_current_staff_mfa(token, user):
    """Validate a token's MFA proof with the same lifetime as web sessions."""

    if not staff_mfa_required(user):
        return True
    if str(token.get(MFA_USER_ID_CLAIM, "")) != str(user.pk):
        return False
    verified_at = _parse_mfa_verified_at(token.get(MFA_VERIFIED_AT_CLAIM))
    if verified_at is None:
        return False
    now = timezone.now()
    timeout = timedelta(seconds=staff_mfa_timeout_seconds())
    return verified_at <= now and now - verified_at < timeout


def issue_mfa_aware_token_pair(user, *, verified_at=None):
    """Issue a pair and stamp a time-bounded MFA proof for staff roles."""

    if not staff_account_is_api_approved(user):
        raise ValueError("Staff account approval is required before API tokens can be issued.")
    refresh = RefreshToken.for_user(user)
    if staff_mfa_required(user):
        verified_at = verified_at or timezone.now()
        refresh[MFA_USER_ID_CLAIM] = user.pk
        refresh[MFA_VERIFIED_AT_CLAIM] = verified_at.isoformat()
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


def require_approved_staff_account(user, *, request=None):
    if staff_account_is_api_approved(user):
        return
    audit_security_event(
        "API_TOKEN_DENIED",
        user=user,
        request=request,
        details={"reason": "staff_account_not_approved"},
    )
    raise AuthenticationFailed(
        "This staff account is awaiting the required approvals.",
        code="staff_account_not_approved",
    )


def require_or_verify_staff_mfa(user, mfa_code, *, request=None):
    """Require an emailed code on the first password-based token request."""

    if not staff_mfa_required(user):
        return None
    code = str(mfa_code or "").strip()
    if not code:
        try:
            create_staff_mfa_challenge(user, request=request)
        except Exception:
            raise AuthenticationFailed(
                "A security verification code could not be delivered. Contact the System Admin.",
                code="mfa_delivery_failed",
            )
        raise AuthenticationFailed(
            "A security verification code has been sent to your registered email. Submit it as mfa_code.",
            code="mfa_code_required",
        )

    verified, message = verify_staff_mfa_code(user, code, request=request)
    if not verified:
        raise AuthenticationFailed(message, code="mfa_verification_failed")
    return timezone.now()


class MFAAwareJWTAuthentication(JWTAuthentication):
    """Reject staff JWTs with no current MFA claim or no current approval."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        require_approved_staff_account(user)
        if not token_has_current_staff_mfa(validated_token, user):
            raise AuthenticationFailed(
                "This staff API token requires a current MFA verification.",
                code="mfa_required",
            )
        return user
