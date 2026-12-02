"""Shared-cache protection for password, MFA, registration and token endpoints."""
import time
from django.conf import settings
from django.core.cache import caches
from django.http import JsonResponse
from django.utils.crypto import salted_hmac
from django.utils.deprecation import MiddlewareMixin

from .security import get_client_ip


AUTH_VIEWS = {
    'graduand_portal_login', 'public_graduand_account_register',
    'correspondence_sign_in',
    'login', 'applicant_login', 'staff_login', 'nursing_portal_login', 'medical_board_portal_login',
    'nursing_staff_login', 'medical_board_staff_login', 'board_login',
    'staff_mfa_verify', 'staff_mfa_resend', 'password_reset', 'password_reset_confirm',
    'local_password_reset_request', 'local_password_reset_complete', 'token_obtain_pair', 'token_refresh',
    'public_register', 'public_nursing_account_register', 'public_medical_board_account_register',
    'register', 'staff_register', 'board_register', 'mobile_v1_login', 'mobile_v1_account_register',
}


def auth_cache():
    return caches['authentication']


class AuthenticationRateLimitMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        if not getattr(settings, 'AUTH_RATE_LIMIT_ENABLED', False) or request.method != 'POST':
            return None
        match = request.resolver_match
        if not match or (match.url_name not in AUTH_VIEWS and match.view_name != 'admin:login'):
            return None
        window = max(1, settings.AUTH_RATE_LIMIT_WINDOW_SECONDS)
        limit = max(1, settings.AUTH_RATE_LIMIT_REQUESTS)
        now = int(time.time())
        address = get_client_ip(request) or 'unknown'
        identity = salted_hmac('authentication-rate-limit', address).hexdigest()
        key = f'auth-limit:{now // window}:{identity}'
        try:
            cache = auth_cache()
            if cache.add(key, 1, timeout=window + 1):
                count = 1
            else:
                count = cache.incr(key)
        except Exception:
            # A missing shared store must not silently disable brute-force protection.
            response = JsonResponse({'detail': 'Sign-in protection is temporarily unavailable. Please retry shortly.'}, status=503)
            response['Retry-After'] = '30'
            response['Cache-Control'] = 'no-store'
            return response
        if count > limit:
            response = JsonResponse({'detail': 'Too many authentication requests. Please wait before trying again.'}, status=429)
            response['Retry-After'] = str(window - now % window)
            response['Cache-Control'] = 'no-store'
            return response
        return None
