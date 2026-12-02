"""Providers must use managed keys, retain key identifiers, and authenticate ciphertext.
No plaintext or development-key fallback is permitted.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

def provider():
    path = getattr(settings, "CORRESPONDENCE_KEY_PROVIDER", "")
    if not path:
        raise ImproperlyConfigured("Configure a managed correspondence encryption provider.")
    return import_string(path)()

def encrypt(data, context):
    return provider().encrypt(data, context=context)

def decrypt(data, context):
    return provider().decrypt(bytes(data), context=context)
