"""JWT token request/refresh views guarded by staff approval and MFA."""

from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .jwt_authentication import (
    issue_mfa_aware_token_pair,
    require_approved_staff_account,
    require_or_verify_staff_mfa,
    token_has_current_staff_mfa,
)


class MFAAwareTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Password token exchange that requires approval and current staff MFA."""

    mfa_code = serializers.CharField(required=False, write_only=True, trim_whitespace=True)

    def validate(self, attrs):
        data = super().validate(attrs)
        request = self.context.get("request")
        require_approved_staff_account(self.user, request=request)
        verified_at = require_or_verify_staff_mfa(self.user, attrs.get("mfa_code"), request=request)
        if verified_at is not None:
            return issue_mfa_aware_token_pair(self.user, verified_at=verified_at)
        return data


class MFAAwareTokenRefreshSerializer(TokenRefreshSerializer):
    """Prevent an expired or unapproved staff refresh token from renewing."""

    def validate(self, attrs):
        refresh = RefreshToken(attrs["refresh"])
        user_id = refresh.get(api_settings.USER_ID_CLAIM)
        lookup = {api_settings.USER_ID_FIELD: user_id}
        try:
            user = get_user_model().objects.get(**lookup)
        except (get_user_model().DoesNotExist, TypeError, ValueError):
            raise AuthenticationFailed("The token user is no longer available.", code="token_user_not_found")
        require_approved_staff_account(user, request=self.context.get("request"))
        if not token_has_current_staff_mfa(refresh, user):
            raise AuthenticationFailed(
                "This staff API token requires a current MFA verification.",
                code="mfa_required",
            )
        return super().validate(attrs)


class MFAAwareTokenObtainPairView(TokenObtainPairView):
    serializer_class = MFAAwareTokenObtainPairSerializer


class MFAAwareTokenRefreshView(TokenRefreshView):
    serializer_class = MFAAwareTokenRefreshSerializer
