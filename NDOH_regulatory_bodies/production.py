"""Explicit fail-closed configuration for a production deployment.

Set DJANGO_SETTINGS_MODULE=NDOH_regulatory_bodies.production after supplying
the environment described in docs/PRODUCTION_READINESS.md.
"""
from .settings import *  # noqa: F403,F401

_failures = []
if DEBUG:
    _failures.append('DJANGO_DEBUG must be False')
if not USE_HTTPS or not SECURE_SSL_REDIRECT or not SESSION_COOKIE_SECURE or not CSRF_COOKIE_SECURE:
    _failures.append('HTTPS and secure session/CSRF cookies are required')
if not ALLOWED_HOSTS or '*' in ALLOWED_HOSTS:
    _failures.append('explicit ALLOWED_HOSTS are required; wildcard hosts are forbidden')
if DATABASES['default']['ENGINE'] != 'django.db.backends.postgresql':
    _failures.append('PostgreSQL is required')
if not REQUIRE_STAFF_MFA or not {'admin', 'registrar', 'reviewer'}.issubset(STAFF_MFA_ROLES):
    _failures.append('MFA is required for administrators, registrars and reviewers')
if STAFF_MFA_LOCAL_LAN_CODE_DISPLAY:
    _failures.append('displaying MFA codes in the browser is forbidden in production')
if EMAIL_BACKEND in {
    'django.core.mail.backends.console.EmailBackend',
    'django.core.mail.backends.locmem.EmailBackend',
    'django.core.mail.backends.dummy.EmailBackend',
    'django.core.mail.backends.filebased.EmailBackend',
}:
    _failures.append('a real email delivery backend is required')
if not BACKUP_ROOT:
    _failures.append('BACKUP_ROOT must point to protected backup storage')
if not AUTH_RATE_LIMIT_ENABLED or not CACHE_URL:
    _failures.append('authentication rate limiting and a shared Redis CACHE_URL are required')
if AI_ASSISTANT_RAG_VECTOR_BACKEND == 'chroma':
    _failures.append('use local_json knowledge storage until ChromaDB security advisories have a verified fix')
if _failures:
    raise ImproperlyConfigured('Production configuration rejected: ' + '; '.join(_failures))

FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'standard': {'format': '{asctime} {levelname} {name} {message}', 'style': '{'}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'formatter': 'standard'}},
    'root': {'handlers': ['console'], 'level': 'INFO'},
    'loggers': {'django.request': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False}},
}
