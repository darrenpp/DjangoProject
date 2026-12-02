"""Offline verification; obtain the trusted fingerprint independently from the agency."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa, ec, padding

def verify(bundle, fingerprint):
    signed = bundle['signature']
    if not signed:
        raise ValueError('The package has no digital signature.')
    cert = x509.load_pem_x509_certificate(signed['certificate_pem'].encode())
    if cert.fingerprint(hashes.SHA256()).hex() != fingerprint.lower().replace(':',''):
        raise ValueError('Certificate does not match the independently trusted fingerprint.')
    content = bundle['manifest'].encode()
    manifest = json.loads(content)
    payload = json.dumps({key:bundle[key] for key in ('subject','body','attachments')},sort_keys=True,separators=(',',':')).encode()
    if hashlib.sha256(payload).hexdigest() != manifest['sha256']:
        raise ValueError('Package content or attachments have changed.')
    key = cert.public_key()
    signature = base64.b64decode(signed['signature_base64'], validate=True)
    if isinstance(key,rsa.RSAPublicKey):
        key.verify(signature,content,padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
    elif isinstance(key,ec.EllipticCurvePublicKey):
        key.verify(signature,content,ec.ECDSA(hashes.SHA256()))
    else:
        raise ValueError('Unsupported signing key.')
    return manifest

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle')
    parser.add_argument('--fingerprint',required=True)
    args=parser.parse_args()
    result=verify(json.loads(Path(args.bundle).read_text(encoding='utf-8')),args.fingerprint)
    print(f"Signature and package hash verified: note {result['note']}, version {result['version']}. Confirm agency authority and certificate revocation separately.")
