"""Isolated browser UAT; never points at live host databases or storage."""
from .settings import *  # noqa: F403,F401
if DEBUG or not USE_HTTPS or '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('Browser UAT requires HTTPS, DEBUG=False and explicit hosts.')
if DATABASES['default']['HOST'] != 'browser-db' or DATABASES['default']['NAME'] != 'regulatory_browser_uat':
    raise ImproperlyConfigured('Browser UAT must use its own browser-db database.')
if not AUTH_RATE_LIMIT_ENABLED or CACHE_URL != 'redis://browser-redis:6379/1':
    raise ImproperlyConfigured('Browser UAT requires its own authentication cache.')
PLATFORM_IS_UAT = True
REQUIRE_STAFF_MFA = False  # Isolated synthetic UAT; correspondence still requires MFA.
STAFF_MFA_LOCAL_LAN_CODE_DISPLAY = False
SESSION_COOKIE_NAME = 'browser_uat_sessionid'
CSRF_COOKIE_NAME = 'browser_uat_csrftoken'
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
PRIVATE_COLLECTION_ROOT = BASE_DIR / 'private_collections'
PLATFORM_AUTO_SYNC_ENABLED = False
PLATFORM_SYNC_REMOTE_URL = ''
AI_ASSISTANT_EXTERNAL_ENABLED = False
AI_GOOGLE_ADK_ENABLED = False
AI_IMPORT_CLEANSING_EXTERNAL_ENABLED = False
AI_REDIS_WORKER_ENABLED = False
TEMPLATES[0]['OPTIONS']['context_processors'].append('NDOH_regulatory_bodies.context_processors.uat_environment')
BROWSER_UAT_ACCESS_REQUIRED = os.environ.get('BROWSER_UAT_ACCESS_REQUIRED', 'false').lower() == 'true'
BROWSER_UAT_ACCESS_TEAM = os.environ.get('BROWSER_UAT_ACCESS_TEAM', '')
BROWSER_UAT_ACCESS_AUD = os.environ.get('BROWSER_UAT_ACCESS_AUD', '')
if BROWSER_UAT_ACCESS_REQUIRED:
    import re
    if not re.fullmatch(r'[a-z0-9-]+', BROWSER_UAT_ACCESS_TEAM) or not BROWSER_UAT_ACCESS_AUD:
        raise ImproperlyConfigured('Configure the Cloudflare Access team and application audience before publishing.')
    MIDDLEWARE.insert(2, 'apps.common.cloudflare_access.CloudflareAccessMiddleware')
