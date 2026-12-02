import json
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing
import os
import subprocess
import sys
from unittest.mock import patch
from types import SimpleNamespace

from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.core.cache import caches

from apps.accounts.security import get_client_ip
from apps.common.backup import create_backup, verify_backup
from NDOH_regulatory_bodies.health import ready
from apps.accounts.rate_limit import AuthenticationRateLimitMiddleware


class HealthTests(TestCase):
    def test_monitoring_endpoints(self):
        for name in ['health_live', 'health_ready']:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'status': 'ok'})
            self.assertIn('no-store', response['Cache-Control'])
            self.assertEqual(self.client.post(reverse(name)).status_code, 405)

    def test_database_failure_has_no_sensitive_details(self):
        with patch('NDOH_regulatory_bodies.health.connection.cursor', side_effect=OperationalError('secret database details')):
            response = ready(RequestFactory().get('/health/ready/'))
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(b'secret', response.content)

    def test_missing_only_form_bootstrap_preserves_existing_customisations(self):
        from apps.mobile_intake.services.bootstrap import bootstrap_mobile_forms
        from apps.mobile_intake.models import MobileFormSchema
        bootstrap_mobile_forms(missing_only=True)
        schema = MobileFormSchema.objects.first()
        schema.json_schema = {'custom': 'preserve'}
        schema.is_enabled = False
        schema.save()
        result = bootstrap_mobile_forms(missing_only=True)
        schema.refresh_from_db()
        self.assertEqual(schema.json_schema, {'custom': 'preserve'})
        self.assertFalse(schema.is_enabled)
        self.assertEqual(result['updated'], 0)
        self.assertEqual(result['created'], 0)


class ProxyTests(SimpleTestCase):
    def test_untrusted_client_cannot_spoof_ip(self):
        request = RequestFactory().get('/', REMOTE_ADDR='192.0.2.7', HTTP_X_FORWARDED_FOR='198.51.100.1')
        self.assertEqual(get_client_ip(request), '192.0.2.7')

    @override_settings(TRUSTED_PROXY_IPS=['127.0.0.1'])
    def test_proxy_walks_from_right_and_validates_ip(self):
        request = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_FOR='fake,198.51.100.1')
        self.assertEqual(get_client_ip(request), '198.51.100.1')
        request.META['REMOTE_ADDR'] = 'invalid'
        self.assertIsNone(get_client_ip(request))


class BackupTests(SimpleTestCase):
    def test_backup_restore_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / 'source.sqlite3'
            with closing(sqlite3.connect(db)) as connection:
                connection.execute('CREATE TABLE evidence (value TEXT)')
                connection.execute("INSERT INTO evidence VALUES ('preserved')")
                connection.commit()
            media = root / 'media'
            media.mkdir()
            (media / 'evidence.txt').write_text('document', encoding='utf-8')
            private = root / 'private_collections'
            private.mkdir()
            (private / 'signed-page.pdf').write_bytes(b'%PDF collection evidence')
            with override_settings(DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(db)}}, MEDIA_ROOT=media, STATIC_ROOT=root/'staticfiles'):
                backup = create_backup(root/'backups')
                manifest = verify_backup(backup)
                self.assertIn('private_collections.zip', manifest['files'])
                with closing(sqlite3.connect(backup/'database.sqlite3')) as restored:
                    self.assertEqual(restored.execute('SELECT value FROM evidence').fetchone()[0], 'preserved')
                (backup/'media.zip').write_bytes(b'tampered')
                with self.assertRaises(CommandError):
                    verify_backup(backup)
                with self.assertRaises(CommandError):
                    create_backup(media/'public-backups')

    def test_missing_manifest_is_incomplete_backup(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(CommandError):
            verify_backup(tmp)


@override_settings(AUTH_RATE_LIMIT_ENABLED=True, AUTH_RATE_LIMIT_REQUESTS=2, AUTH_RATE_LIMIT_WINDOW_SECONDS=300,
                   CACHES={'authentication': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'auth-limit-tests'}})
class AuthenticationRateLimitTests(SimpleTestCase):
    def setUp(self):
        caches['authentication'].clear()
        self.middleware = AuthenticationRateLimitMiddleware(lambda request: None)
        self.request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='192.0.2.5')
        self.request.resolver_match = SimpleNamespace(url_name='login', view_name='login')

    def call(self):
        return self.middleware.process_view(self.request, None, (), {})

    def test_counts_across_login_and_token_endpoints(self):
        self.assertIsNone(self.call())
        self.request.resolver_match.url_name = 'token_obtain_pair'
        self.assertIsNone(self.call())
        response = self.call()
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response['Retry-After']), 0)

    def test_store_failure_blocks_authentication_only(self):
        with patch('apps.accounts.rate_limit.auth_cache', side_effect=ConnectionError):
            self.assertEqual(self.call().status_code, 503)
            self.request.resolver_match.url_name = 'user_profile'
            self.assertIsNone(self.call())

    def test_other_ips_and_gets_do_not_share_the_limit(self):
        self.call()
        self.call()
        self.request.META['REMOTE_ADDR'] = '192.0.2.6'
        self.assertIsNone(self.call())
        self.request.method = 'GET'
        self.assertIsNone(self.call())


class ProductionConfigurationTests(SimpleTestCase):
    def environment(self):
        return dict(os.environ, DJANGO_SETTINGS_MODULE='NDOH_regulatory_bodies.production',
            PYTHON_DOTENV_DISABLED='1', DJANGO_DEBUG='False', DEBUG='False',
            SECRET_KEY='ProductionConfigTestsOnly-ABCdef1234567890-' * 2,
            ALLOWED_HOSTS='platform.example.test', DATABASE_ENGINE='postgresql',
            DB_NAME='unused', DB_USER='unused', DB_PASSWORD='unused',
            USE_HTTPS='True', SECURE_SSL_REDIRECT='True', SESSION_COOKIE_SECURE='True', CSRF_COOKIE_SECURE='True',
            REQUIRE_STAFF_MFA='True', STAFF_MFA_ROLES='admin,registrar,reviewer',
            STAFF_MFA_LOCAL_LAN_CODE_DISPLAY='False', EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
            BACKUP_ROOT=tempfile.gettempdir(), CACHE_URL='redis://localhost:6379/1',
            AUTH_RATE_LIMIT_ENABLED='True', AI_ASSISTANT_RAG_VECTOR_BACKEND='local_json')

    def check_environment(self, env):
        return subprocess.run([sys.executable, '-c', 'import NDOH_regulatory_bodies.production'],
            env=env, capture_output=True, text=True, timeout=30)

    def test_hardened_configuration_imports_without_services(self):
        result = self.check_environment(self.environment())
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsafe_configuration_is_rejected(self):
        env = self.environment()
        env.update(DJANGO_DEBUG='True', ALLOWED_HOSTS='*', AUTH_RATE_LIMIT_ENABLED='False')
        result = self.check_environment(env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Production configuration rejected', result.stderr)
