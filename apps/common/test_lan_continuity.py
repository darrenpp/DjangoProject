from io import StringIO
from unittest.mock import patch
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from apps.dashboard.models import PlatformConnectivityState
from apps.dashboard.platform_resilience import current_platform_status, process_sync_outbox, CONNECTIVITY_CACHE_KEY

class LanContinuityTests(TestCase):
    def tearDown(self):
        cache.delete(CONNECTIVITY_CACHE_KEY)

    def test_home_includes_graduand_licensing_and_dedicated_correspondence_portals(self):
        response=self.client.get('/home/')
        self.assertContains(response,'Secure Correspondence')
        self.assertContains(response,'href="/correspondence/sign-in/"')
        self.assertContains(response,'Graduand Portal')
        self.assertContains(response,'href="/accounts/graduand/login/"')
        self.assertNotContains(response,'cdn.jsdelivr.net')

    @override_settings(PLATFORM_DEPLOYMENT_MODE='offline_lan', PLATFORM_FORCE_OFFLINE=False)
    def test_lan_mode_overrides_persisted_online_state(self):
        PlatformConnectivityState.objects.update_or_create(key='platform',defaults={'mode':'online'})
        status=current_platform_status(use_cache=False)
        self.assertFalse(status['is_online'])
        self.assertTrue(status['is_offline_lan'])

    @override_settings(PLATFORM_DEPLOYMENT_MODE='offline_lan', PLATFORM_FORCE_OFFLINE=False)
    @patch('apps.dashboard.platform_resilience._dispatch_outbox_item')
    def test_lan_mode_overrides_stale_cache_and_does_not_send_outbox(self, send):
        cache.set(CONNECTIVITY_CACHE_KEY,{'mode':'online','is_online':True,'is_offline_lan':False,'auto_sync_enabled':True})
        self.assertFalse(current_platform_status()['is_online'])
        result=process_sync_outbox(refresh_connectivity=False)
        self.assertEqual(result['processed'],0)
        send.assert_not_called()

    def test_outage_check_is_read_only_and_reports_missing_keys(self):
        output=StringIO()
        with override_settings(CORRESPONDENCE_VAULT_URL='',CORRESPONDENCE_VAULT_KEY='',CORRESPONDENCE_VAULT_TOKEN_FILE=''):
            call_command('check_outage_readiness',stdout=output)
        import json
        self.assertFalse(json.loads(output.getvalue())['checks']['managed_encryption_configured'])
