from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase
from django.urls import reverse


class DesktopDistributionTests(SimpleTestCase):
    def test_manifest_stays_on_current_origin_and_has_separate_workspaces(self):
        for office, expected in (
            ('medical', '/accounts/medical-board/staff/login/'),
            ('nursing', '/accounts/nursing-council/staff/login/'),
            ('anything', '/'),
        ):
            response = self.client.get(reverse('desktop_manifest'), {'office': office})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'application/manifest+json')
            manifest = response.json()
            self.assertEqual(manifest['start_url'], expected)
            self.assertEqual(manifest['scope'], '/')
            self.assertEqual(manifest['display'], 'standalone')
            self.assertEqual({icon['sizes'] for icon in manifest['icons']}, {'192x192', '512x512'})
            self.assertTrue(all(icon['src'].startswith('/static/') for icon in manifest['icons']))
        self.assertEqual(self.client.post(reverse('desktop_manifest')).status_code, 405)

    def test_worker_does_not_cache_private_content(self):
        response = self.client.get(reverse('desktop_service_worker'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Service-Worker-Allowed'], '/')
        script = response.content.decode()
        self.assertNotIn('caches.', script)
        self.assertNotIn('respondWith', script)

    def test_download_missing_is_explicit_and_built_package_streams(self):
        with TemporaryDirectory() as root, self.settings(BASE_DIR=Path(root)):
            url = reverse('desktop_download')
            self.assertEqual(self.client.get(url).status_code, 404)
            package = Path(root) / 'desktop' / 'dist' / 'PNG-Regulatory-Desktop.zip'
            package.parent.mkdir(parents=True)
            package.write_bytes(b'PK-test-package')
            response = self.client.get(url)
            try:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(b''.join(response.streaming_content), b'PK-test-package')
                self.assertIn('attachment;', response['Content-Disposition'])
                self.assertIn('no-store', response['Cache-Control'])
            finally:
                response.close()
