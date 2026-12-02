import base64
import json
from datetime import timedelta
from unittest.mock import patch
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.x509.oid import NameOID
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings, Client
from django.utils import timezone
from .models import Membership, Note, Package, Event, Receipt, SigningCertificate
from .services import revise, transition, can_read
from .signing import sign, manifest
from .providers import VaultTransitProvider

class HTTPSClient(Client):
    def generic(self, *args, **kwargs):
        kwargs['secure'] = True
        return super().generic(*args, **kwargs)

class CorrespondenceTests(TestCase):
    def setUp(self):
        self.client = HTTPSClient()
        U = get_user_model()
        self.registry = U.objects.create_user(username='registry', role='registrar')
        self.reviewer = U.objects.create_user(username='review', role='reviewer')
        self.approver = U.objects.create_user(username='approve', role='registrar')
        self.recipient = U.objects.create_user(username='recipient')
        self.outsider = U.objects.create_superuser(username='unassigned_admin', password='pass', email='admin@example.test')
        self.signer = U.objects.create_user(username='signer')
        for user, role in [(self.registry,'registry'), (self.reviewer,'officer'), (self.approver,'officer'), (self.recipient,'officer'), (self.signer,'signatory')]:
            Membership.objects.create(user=user, role=role)
        self.note = Note.objects.create(reference='DEP-001', sensitivity='restricted', creator=self.registry, reviewer=self.reviewer, approver=self.approver)
        self.note.staff.set([self.registry,self.reviewer,self.approver,self.signer])
        self.note.recipients.add(self.recipient)
        # Test-only provider through patched boundary, no production plaintext fallback.
        self.enc_patcher = patch('apps.correspondence.crypto.encrypt', side_effect=lambda data, context: b'cipher:'+base64.b64encode(data))
        self.enc = self.enc_patcher.start()
        self.dec = patch('apps.correspondence.views.decrypt', side_effect=lambda data, context:base64.b64decode(bytes(data)[7:])).start()
        self.addCleanup(patch.stopall)
        self.note = revise(self.note,self.registry,'Sensitive subject','Restricted body',[('brief.txt',b'secret evidence')])

    def approve(self):
        self.note = transition(self.note,self.registry,'submit',self.note.current_version)
        self.note = transition(self.note,self.reviewer,'review',self.note.current_version)
        self.note = transition(self.note,self.approver,'approve',self.note.current_version)

    def login(self,user,mfa=True):
        self.client.defaults['wsgi.url_scheme']='https'
        self.client.force_login(user)
        if mfa:
            session=self.client.session
            session['staff_mfa_verified_user_id']=user.pk
            session['staff_mfa_verified_at']=timezone.now().isoformat()
            session.save()

    def test_independent_membership_and_assignment(self):
        self.assertFalse(can_read(self.note,self.outsider))
        Membership.objects.create(user=self.outsider,role='registry')
        self.assertFalse(can_read(self.note,self.outsider))
        self.login(self.outsider)
        self.assertEqual(self.client.get(f'/correspondence/api/{self.note.pk}/').status_code,403)
        self.assertEqual(self.client.get('/correspondence/api/').json()['notes'],[])

    def test_mfa_mandatory_even_when_staff_setting_disabled(self):
        from apps.accounts.security import staff_mfa_required
        with override_settings(REQUIRE_STAFF_MFA=False):
            self.assertTrue(staff_mfa_required(self.recipient))
        self.login(self.registry,False)
        response=self.client.get('/correspondence/api/')
        self.assertIn(response.status_code,[302,403])

    def test_recipient_cannot_read_draft_then_receives_and_acknowledges(self):
        self.assertFalse(can_read(self.note,self.recipient))
        self.approve()
        self.note=transition(self.note,self.registry,'dispatch',1)
        self.assertTrue(can_read(self.note,self.recipient))
        self.note=transition(self.note,self.recipient,'acknowledge',1)
        self.note=transition(self.note,self.recipient,'acknowledge',1)
        self.assertEqual(Receipt.objects.count(),1)
        self.assertEqual(Event.objects.filter(action='acknowledged').count(),1)
        self.note=transition(self.note,self.registry,'archive',1)
        self.assertEqual(self.note.state,'archived')
        from apps.notifications.models import Notification
        notification=Notification.objects.get(user=self.recipient)
        self.assertNotIn('Sensitive',notification.subject+notification.message)
        self.assertNotIn('DEP-001',notification.message)

    def test_attachment_revision_resets_approval_and_preserves_version(self):
        self.approve()
        previous=self.note.approved_digest
        self.note=revise(self.note,self.registry,'Sensitive subject','Restricted body',[('brief.txt',b'changed')],1)
        self.assertEqual(self.note.state,'draft')
        self.assertEqual(self.note.approved_digest,'')
        self.assertEqual(self.note.packages.count(),2)
        self.assertNotEqual(previous,self.note.packages.get(version=2).digest)
        with self.assertRaises(ValidationError):transition(self.note,self.registry,'dispatch',2)

    def test_stale_approval_rejected(self):
        self.note=transition(self.note,self.registry,'submit',1)
        self.note=transition(self.note,self.reviewer,'review',1)
        self.note=revise(self.note,self.registry,'Updated','New body',[],1)
        self.note=transition(self.note,self.registry,'submit',2)
        self.note=transition(self.note,self.reviewer,'review',2)
        with self.assertRaises(ValidationError):transition(self.note,self.approver,'approve',1)

    def test_wrong_officer_and_bypassing_review_rejected(self):
        with self.assertRaises(ValidationError):transition(self.note,self.registry,'approve',1)
        self.note=transition(self.note,self.registry,'submit',1)
        with self.assertRaises(ValidationError):transition(self.note,self.registry,'review',1)

    def test_released_package_cannot_be_modified(self):
        self.approve();self.note=transition(self.note,self.registry,'dispatch',1)
        with self.assertRaises(PermissionDenied):revise(self.note,self.registry,'Changed','Changed',[],1)

    def test_external_dispatch_is_blocked(self):
        self.approve();self.note.kind='diplomatic';self.note.save()
        with self.assertRaises(ValidationError):transition(self.note,self.registry,'dispatch',1)

    def test_package_views_and_audit_are_private(self):
        self.login(self.registry)
        response=self.client.get(f'/correspondence/api/{self.note.pk}/')
        self.assertEqual(response.status_code,200,response.content)
        self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual(json.loads(response.content)['attachments'][0]['name'],'brief.txt')
        self.login(self.recipient)
        self.assertEqual(self.client.get(f'/correspondence/api/{self.note.pk}/audit/').status_code,403)

    def test_vault_envelope_authenticates_package_context(self):
        provider=VaultTransitProvider()
        key=None
        def vault(action,payload):
            nonlocal key
            if action=='encrypt':key=payload['plaintext'];return {'ciphertext':'vault:v1:wrapped'}
            return {'plaintext':key}
        with patch.object(provider,'_request',side_effect=vault):
            encrypted=provider.encrypt(b'confidential',context='note:1')
            self.assertNotIn(b'confidential',encrypted)
            self.assertEqual(provider.decrypt(encrypted,context='note:1'),b'confidential')
            from cryptography.exceptions import InvalidTag
            with self.assertRaises(InvalidTag):provider.decrypt(encrypted,context='note:2')

    def test_signed_package_verifies_and_revoked_certificate_blocks_dispatch(self):
        self.note.signature_required=True;self.note.save();self.approve()
        self.assertEqual(self.note.state,'signature')
        with self.assertRaises(ValidationError):transition(self.note,self.registry,'dispatch',1)
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Approved departmental signer')])
        now=timezone.now()
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=2))
            .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=True,key_encipherment=False,data_encipherment=False,key_agreement=False,key_cert_sign=False,crl_sign=False,encipher_only=None,decipher_only=None),critical=True)
            .sign(key,hashes.SHA256()))
        credential=SigningCertificate.objects.create(signatory=self.signer,label='Agency approved test certificate',certificate_pem=cert.public_bytes(serialization.Encoding.PEM).decode())
        signature=key.sign(manifest(self.note),padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
        with self.assertRaises(ValidationError):sign(self.note,self.signer,credential.pk,b'altered')
        sign(self.note,self.signer,credential.pk,signature)
        self.note.refresh_from_db();self.assertEqual(self.note.state,'approved')
        credential.active=False;credential.save()
        with self.assertRaises(ValidationError):transition(self.note,self.registry,'dispatch',1)

    @override_settings(CORRESPONDENCE_KEY_PROVIDER='')
    def test_missing_encryption_rolls_back_package_change(self):
        self.enc_patcher.stop()
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaises(ImproperlyConfigured):revise(self.note,self.registry,'Changed','Changed',[],1)
        self.assertEqual(Package.objects.count(),1)

    def test_registration_is_atomic_and_registry_only(self):
        self.login(self.registry)
        metadata={'reference':'DEP-002','sensitivity':'confidential','reviewer':self.reviewer.pk,'approver':self.approver.pk,
            'staff':[],'recipients':[self.recipient.pk],'subject':'Private subject','body':'Private text'}
        response=self.client.post('/correspondence/api/',{'metadata':json.dumps(metadata)})
        self.assertEqual(response.status_code,201,response.content)
        note=Note.objects.get(reference='DEP-002')
        self.assertEqual(note.current_version,1)
        self.assertFalse(can_read(note,self.recipient))
        self.login(self.reviewer)
        self.assertEqual(self.client.post('/correspondence/api/',{'metadata':json.dumps(metadata)}).status_code,403)

    def test_csrf_protects_mutations(self):
        from django.test import Client
        self.client=HTTPSClient(enforce_csrf_checks=True)
        self.login(self.registry)
        response=self.client.post(f'/correspondence/api/{self.note.pk}/',{'action':'submit','version':1})
        self.assertIn(response.status_code,[302,403])
        self.note.refresh_from_db()
        self.assertEqual(self.note.state,'draft')

    def test_membership_revocation_removes_download_access(self):
        self.approve();self.note=transition(self.note,self.registry,'dispatch',1)
        self.login(self.recipient)
        Membership.objects.filter(user=self.recipient).update(active=False)
        self.assertEqual(self.client.get(f'/correspondence/api/{self.note.pk}/').status_code,403)

    def test_backup_never_writes_plaintext(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'correspondence.enc'
            call_command('backup_correspondence',str(path))
            content=path.read_bytes()
            self.assertTrue(content.startswith(b'cipher:'))
            self.assertNotIn(b'DEP-001',content)
            self.assertNotIn(b'Sensitive subject',content)

    def prepare_sign_in(self, user):
        user.email='pilot@example.test'
        user.set_password('Pilot-pass-test-123')
        user.save()
        return {'username':user.username,'password':'Pilot-pass-test-123'}

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_dedicated_sign_in_accepts_viewer_member_and_completes_verification(self):
        import re
        from django.core import mail
        credentials=self.prepare_sign_in(self.recipient)
        response=self.client.post('/correspondence/sign-in/?next=https://untrusted.invalid/',credentials)
        self.assertRedirects(response,'/accounts/mfa/verify/',fetch_redirect_response=False)
        self.assertEqual(self.client.session['staff_mfa_next_url'],'/correspondence/')
        code=re.search(r'is (\d{6})\.',mail.outbox[-1].body).group(1)
        response=self.client.post('/accounts/mfa/verify/',{'code':code})
        self.assertRedirects(response,'/correspondence/',fetch_redirect_response=False)
        self.assertEqual(self.client.get('/correspondence/').status_code,200)
        self.assertFalse(self.recipient.is_staff)

    def test_dedicated_sign_in_rejects_nonmember(self):
        credentials=self.prepare_sign_in(self.outsider)
        response=self.client.post('/correspondence/sign-in/',credentials)
        self.assertContains(response,'Sign-in failed.')
        self.assertNotIn('_auth_user_id',self.client.session)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    @patch('apps.accounts.security.create_staff_mfa_challenge',side_effect=OSError('unavailable'))
    def test_dedicated_sign_in_fails_closed_when_verification_unavailable(self, challenge):
        response=self.client.post('/correspondence/sign-in/',self.prepare_sign_in(self.recipient))
        self.assertContains(response,'Verification could not be delivered.')
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_workspace_redirects_anonymous_users_to_dedicated_sign_in(self):
        self.assertRedirects(self.client.get('/correspondence/'),'/correspondence/sign-in/',fetch_redirect_response=False)
        from apps.accounts.rate_limit import AUTH_VIEWS
        self.assertIn('correspondence_sign_in',AUTH_VIEWS)

    def test_dedicated_sign_in_requires_csrf(self):
        self.client=HTTPSClient(enforce_csrf_checks=True)
        response=self.client.post('/correspondence/sign-in/',self.prepare_sign_in(self.recipient),HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code,403)
        self.assertNotIn('_auth_user_id',self.client.session)
