"""Envelope encryption: AES-256-GCM data key wrapped by Vault Transit.
The managed wrapping key never leaves Vault. Rotate Vault keys without losing
old versions. Token is read from a mounted secret, never from the database.
"""
import base64
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlparse, quote
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def b64(value):
    return base64.b64encode(value).decode('ascii')

class VaultTransitProvider:
    @sensitive_variables()
    def _request(self, action, payload):
        address = getattr(settings, 'CORRESPONDENCE_VAULT_URL', '')
        key = getattr(settings, 'CORRESPONDENCE_VAULT_KEY', '')
        secret = getattr(settings, 'CORRESPONDENCE_VAULT_TOKEN_FILE', '')
        if urlparse(address).scheme != 'https' or not key or not secret:
            raise ImproperlyConfigured('Configure HTTPS Vault, managed key and mounted token file.')
        try:
            token = Path(secret).read_text().strip()
            request = Request(f"{address.rstrip('/')}/v1/transit/{action}/{quote(key, safe='')}",
                data=json.dumps(payload).encode(), headers={'X-Vault-Token': token, 'Content-Type': 'application/json'})
            with urlopen(request, timeout=15) as response:
                return json.load(response)['data']
        except Exception:
            raise ImproperlyConfigured('Managed key service is unavailable.') from None

    @sensitive_variables()
    def encrypt(self, data, *, context):
        key = AESGCM.generate_key(bit_length=256)
        wrapped = self._request('encrypt', {'plaintext': b64(key)})['ciphertext']
        nonce = os.urandom(12)
        cipher = AESGCM(key).encrypt(nonce, data, context.encode())
        return json.dumps({'format': 1, 'wrapped_key': wrapped, 'nonce': b64(nonce), 'ciphertext': b64(cipher)}).encode()

    @sensitive_variables()
    def decrypt(self, data, *, context):
        envelope = json.loads(data)
        if envelope['format'] != 1:
            raise ValueError('Unsupported ciphertext format')
        key = base64.b64decode(self._request('decrypt', {'ciphertext': envelope['wrapped_key']})['plaintext'])
        return AESGCM(key).decrypt(base64.b64decode(envelope['nonce']), base64.b64decode(envelope['ciphertext']), context.encode())
