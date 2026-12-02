import time
from types import SimpleNamespace
from unittest.mock import patch
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.http import HttpResponse
from django.test import SimpleTestCase, RequestFactory, override_settings
from apps.common.cloudflare_access import CloudflareAccessMiddleware

@override_settings(BROWSER_UAT_ACCESS_TEAM='agency',BROWSER_UAT_ACCESS_AUD='uat-audience')
class CloudflareAccessTests(SimpleTestCase):
    def setUp(self):
        self.factory=RequestFactory()
        self.middleware=CloudflareAccessMiddleware(lambda request:HttpResponse('authorised'))
        self.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    def token(self,**updates):
        payload={'exp':int(time.time())+60,'iss':'https://agency.cloudflareaccess.com','aud':'uat-audience'}
        payload.update(updates)
        return jwt.encode(payload,self.key,algorithm='RS256')
    def test_missing_access_header_is_denied_without_network(self):
        with patch('apps.common.cloudflare_access.signing_keys') as keys:
            self.assertEqual(self.middleware(self.factory.get('/')).status_code,403)
            keys.assert_not_called()
    def test_valid_token_is_accepted(self):
        with patch('apps.common.cloudflare_access.signing_keys') as keys:
            keys.return_value.get_signing_key_from_jwt.return_value=SimpleNamespace(key=self.key.public_key())
            self.assertEqual(self.middleware(self.factory.get('/',HTTP_CF_ACCESS_JWT_ASSERTION=self.token())).status_code,200)
    def test_wrong_audience_expired_or_forged_tokens_are_rejected(self):
        with patch('apps.common.cloudflare_access.signing_keys') as keys:
            keys.return_value.get_signing_key_from_jwt.return_value=SimpleNamespace(key=self.key.public_key())
            for token in (self.token(aud='different-app'),self.token(exp=int(time.time())-60),'forged'):
                self.assertEqual(self.middleware(self.factory.get('/',HTTP_CF_ACCESS_JWT_ASSERTION=token)).status_code,403)
    def test_health_only_bypasses_access(self):
        self.assertEqual(self.middleware(self.factory.get('/health/ready/')).status_code,200)
        self.assertEqual(self.middleware(self.factory.get('/admin/')).status_code,403)
