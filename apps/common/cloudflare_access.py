"""Cloudflare Access JWT validation at the UAT origin, enabled before public exposure."""
from functools import lru_cache
import jwt
from django.conf import settings
from django.http import HttpResponseForbidden

@lru_cache(maxsize=4)
def signing_keys(issuer):
    return jwt.PyJWKClient(issuer + '/cdn-cgi/access/certs', cache_keys=True, lifespan=300, timeout=5)

class CloudflareAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
    def __call__(self, request):
        # Health responses contain no document or user information.
        if request.path in {'/health/live/', '/health/ready/'}:
            return self.get_response(request)
        issuer='https://' + settings.BROWSER_UAT_ACCESS_TEAM + '.cloudflareaccess.com'
        token=request.headers.get('Cf-Access-Jwt-Assertion', '')
        try:
            if not token: raise ValueError('Missing Access token')
            key=signing_keys(issuer).get_signing_key_from_jwt(token).key
            jwt.decode(token,key,algorithms=['RS256'],audience=settings.BROWSER_UAT_ACCESS_AUD,issuer=issuer,
                options={'require':['exp','iss','aud']})
        except Exception:
            response=HttpResponseForbidden('Cloudflare Access authentication is required for this UAT environment.')
            response['Cache-Control']='no-store'
            return response
        return self.get_response(request)
