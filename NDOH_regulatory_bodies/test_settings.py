"""Repeatable isolated tests; never use a developer's live database or mail service."""
import os

os.environ['PYTHON_DOTENV_DISABLED'] = '1'
os.environ['DJANGO_DEBUG'] = 'True'
os.environ['DATABASE_ENGINE'] = os.environ.get('TEST_DATABASE_ENGINE', 'sqlite')
os.environ['REQUIRE_STAFF_MFA'] = 'False'

from .settings import *  # noqa: F403,F401,E402

if DATABASE_ENGINE == 'sqlite':
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
elif os.environ.get('TEST_DATABASE_NAME'):
    DATABASES['default']['TEST'] = {'NAME': os.environ['TEST_DATABASE_NAME']}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
USE_HTTPS = False
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
AI_ASSISTANT_EXTERNAL_ENABLED = False
AI_ASSISTANT_RAG_ENABLED = False
AI_GOOGLE_ADK_ENABLED = False
AUTH_RATE_LIMIT_ENABLED = False
CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
    'authentication': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'test-authentication'},
}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
