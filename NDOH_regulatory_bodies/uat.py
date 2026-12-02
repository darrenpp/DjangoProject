"""Private UAT: isolated data and password login, never production settings."""
from .settings import *  # noqa: F403,F401

if DEBUG or not USE_HTTPS or '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('UAT requires DEBUG=False, HTTPS and explicit hosts.')
if (
    DATABASES['default']['ENGINE'] != 'django.db.backends.postgresql'
    or DATABASES['default']['HOST'] != 'uat-db'
    or DATABASES['default']['NAME'] != 'regulatory_uat'
):
    raise ImproperlyConfigured('UAT must use the separate regulatory_uat database on uat-db.')
if not AUTH_RATE_LIMIT_ENABLED or CACHE_URL != 'redis://uat-redis:6379/1':
    raise ImproperlyConfigured('UAT requires its own authentication cache.')

PLATFORM_IS_UAT = True
REQUIRE_STAFF_MFA = False
STAFF_MFA_LOCAL_LAN_CODE_DISPLAY = False
SESSION_COOKIE_NAME = 'uat_sessionid'
CSRF_COOKIE_NAME = 'uat_csrftoken'
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
EMAIL_FILE_PATH = '/app/media/.uat-mail'
EMAIL_HOST_USER = ''
EMAIL_HOST_PASSWORD = ''
DEFAULT_FROM_EMAIL = 'uat@regulatory.example.test'
PRIVATE_COLLECTION_ROOT = BASE_DIR / 'private_collections'
PLATFORM_AUTO_SYNC_ENABLED = False
PLATFORM_SYNC_REMOTE_URL = ''
PLATFORM_SYNC_API_KEY = ''
AI_ASSISTANT_EXTERNAL_ENABLED = False
AI_GOOGLE_ADK_ENABLED = False
AI_IMPORT_CLEANSING_EXTERNAL_ENABLED = False
AI_REDIS_WORKER_ENABLED = False
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700

TEMPLATES[0]['OPTIONS']['context_processors'].append(
    'NDOH_regulatory_bodies.context_processors.uat_environment'
)
