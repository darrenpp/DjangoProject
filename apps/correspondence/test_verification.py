import base64
import copy
import hashlib
import json
from datetime import timedelta
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from django.test import SimpleTestCase
from django.utils import timezone
from tools.verify_correspondence_bundle import verify

class IndependentVerificationTests(SimpleTestCase):
    def setUp(self):
        key=ec.generate_private_key(ec.SECP256R1())
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Test agency signer')])
        now=timezone.now()
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1)).sign(key,hashes.SHA256()))
        payload={'subject':'Synthetic subject','body':'Synthetic content','attachments':[{'name':'test.txt','data':base64.b64encode(b'evidence').decode()}]}
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        manifest=json.dumps({'note':'test-uuid','version':1,'sha256':digest},sort_keys=True,separators=(',',':'))
        self.fingerprint=cert.fingerprint(hashes.SHA256()).hex()
        self.bundle=dict(payload,manifest=manifest,signature={'signature_base64':base64.b64encode(key.sign(manifest.encode(),ec.ECDSA(hashes.SHA256()))).decode(),
            'certificate_pem':cert.public_bytes(serialization.Encoding.PEM).decode()})
    def test_valid_signature_and_package(self):
        self.assertEqual(verify(self.bundle,self.fingerprint)['version'],1)
    def test_changed_attachment_is_rejected(self):
        changed=copy.deepcopy(self.bundle);changed['attachments'][0]['data']='Y2hhbmdlZA=='
        with self.assertRaises(ValueError):verify(changed,self.fingerprint)
    def test_untrusted_certificate_is_rejected(self):
        with self.assertRaises(ValueError):verify(self.bundle,'00'*32)
