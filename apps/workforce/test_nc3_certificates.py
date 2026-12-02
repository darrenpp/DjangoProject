from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.workforce.models import Application, IssuedLicenceDocument, NursingProfessional
from apps.workforce.services.nc3_certificates import prepare_nc3_certificate, render_nc3_certificate, certificate_snapshot
from apps.workforce.services.licence_issuance import issue_application_licence_document


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NC3CertificateTests(TestCase):
    def setUp(self):
        import fitz
        self.template_directory = TemporaryDirectory()
        self.addCleanup(self.template_directory.cleanup)
        self.template_path = Path(self.template_directory.name) / "synthetic-background.pdf"
        with fitz.open() as template:
            page = template.new_page(width=595, height=842)
            page.insert_text((43, 100), "SYNTHETIC TEST TEMPLATE - NO OFFICIAL SIGNATURE OR SEAL")
            page.insert_text((43, 140), "CONDITIONS OF PRACTICE")
            page.insert_text((43, 180), "REGULATORY NOTICE")
            template.save(self.template_path)
        template_settings = self.settings(NC3_CERTIFICATE_TEMPLATE_PATH=self.template_path)
        template_settings.enable()
        self.addCleanup(template_settings.disable)
        self.registrar=get_user_model().objects.create_user(username="certificate-registrar",role="registrar",department="Nursing Council",role_approved=True,system_admin_approved=True)
        self.professional=NursingProfessional.objects.create(first_name="Maria",last_name="Kalo",registration_no="DGN-12345",email="maria@example.com",is_active=True)
        self.application=Application.objects.create(form_code="NC3",status="approved",content_type=ContentType.objects.get_for_model(self.professional),object_id=self.professional.pk,expiry_date=date(2026,12,31))
        self.data=dict(valid_from="2026-03-01",valid_until="2028-03-31",category="Diploma General Nursing",professional_title="Registered Nurse",speciality="N/A",authorisation="on")
        mail.outbox=[]

    def prepare(self):
        self.application=prepare_nc3_certificate(self.application,actor=self.registrar,data=self.data)
        return self.application

    def test_configured_template_preview_has_watermark_no_sample_identity_or_number_allocation(self):
        import fitz
        application=self.prepare()
        data=render_nc3_certificate(certificate_snapshot(application),"DRAFT",preview=True)
        with fitz.open(stream=data,filetype="pdf") as doc:
            self.assertEqual(len(doc),1)
            text=doc[0].get_text()
            self.assertEqual(len(doc[0].get_images()),0)
        for text_value in ("MARIA KALO","DGN-12345","31 March 2028","DRAFT - NOT VALID FOR PRACTICE","CONDITIONS OF PRACTICE","REGULATORY NOTICE","SYNTHETIC TEST TEMPLATE"):
            self.assertIn(text_value,text)
        self.assertNotIn("JANET STEVEN",text)
        self.assertNotIn("DGN 6398",text)
        self.assertFalse(application.atp_number)
        self.assertFalse(IssuedLicenceDocument.objects.exists())
        self.assertEqual(len(mail.outbox),0)
        self.assertEqual(application.expiry_date,date(2026,12,31))

    def test_pending_and_unauthorised_preparation_blocked(self):
        self.application.status="pending"; self.application.save(update_fields=["status"])
        with self.assertRaises(ValueError): self.prepare()
        self.application.status="approved"; self.application.save(update_fields=["status"])
        medical=get_user_model().objects.create_user(username="medical-issuer",role="registrar",department="Medical Board",role_approved=True,system_admin_approved=True)
        with self.assertRaises(ValueError): prepare_nc3_certificate(self.application,actor=medical,data=self.data)

    def test_validity_and_explicit_preparation_required(self):
        with self.assertRaises(ValueError): issue_application_licence_document(self.application,issuer=self.registrar,delivery_channel="email")
        self.data["valid_until"]="2026-02-01"
        with self.assertRaises(ValueError): self.prepare()
        self.assertFalse(IssuedLicenceDocument.objects.exists())

    def test_final_issuance_is_idempotent_and_preserves_explicit_validity(self):
        import fitz
        self.prepare()
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media,PRIVATE_COLLECTION_ROOT=Path(media)/"private"):
            issued=issue_application_licence_document(self.application,issuer=self.registrar,delivery_channel="email")
            self.application.refresh_from_db(); self.professional.refresh_from_db()
            self.assertTrue(issued.file.name.startswith("nc3_atp_certificates/"))
            self.assertFalse((Path(media)/issued.file.name).exists())
            self.assertEqual(issued.document_number,self.application.atp_number)
            self.assertEqual(self.application.expiry_date,date(2028,3,31))
            self.assertEqual(self.professional.license_expiry_date,date(2028,3,31))
            with issued.file.open('rb') as f: content=f.read()
            with fitz.open(stream=content,filetype='pdf') as doc:
                text=doc[0].get_text()
                self.assertIn(issued.document_number,text)
                self.assertNotIn('DRAFT - NOT VALID',text)
                self.assertGreaterEqual(len(doc[0].get_images()),1)
            again=issue_application_licence_document(self.application,issuer=self.registrar,delivery_channel="email")
            self.assertEqual(issued.pk,again.pk)
            self.assertEqual(IssuedLicenceDocument.objects.count(),1)
            self.assertEqual(len(mail.outbox),1)
            self.assertIn("31 Mar 2028",mail.outbox[0].body)
            with self.assertRaises(ValueError): self.prepare()

    def test_identity_changes_invalidate_draft(self):
        self.prepare(); self.professional.last_name="Changed"; self.professional.save(update_fields=["last_name"])
        self.application.refresh_from_db()
        with self.assertRaises(ValueError): certificate_snapshot(self.application)

    def test_routes_preview_protected_file_and_public_verification(self):
        self.assertEqual(self.client.get(reverse("nc3_certificate_prepare",args=[self.application.pk])).status_code,302)
        self.client.force_login(self.registrar)
        response=self.client.post(reverse("nc3_certificate_prepare",args=[self.application.pk]),self.data)
        self.assertEqual(response.status_code,302)
        response=self.client.get(reverse("nc3_certificate_preview_pdf",args=[self.application.pk]))
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.content.startswith(b"%PDF"))
        token_url=reverse("nc3_atp_verify",args=[self.application.verification_token])
        self.assertEqual(self.client.get(token_url).status_code,404)
        self.application.refresh_from_db()
        snapshot=certificate_snapshot(self.application)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media,PRIVATE_COLLECTION_ROOT=Path(media)/"private"):
            missing_auth=self.client.post(reverse("application_issue_document",args=[self.application.pk]),{"delivery_channel":"email"})
            self.assertEqual(missing_auth.status_code,302)
            self.assertFalse(IssuedLicenceDocument.objects.exists())
            self.client.post(reverse("application_issue_document",args=[self.application.pk]),{"delivery_channel":"email","certificate_issue_authorisation":"on","certificate_draft_version":snapshot["prepared_at"]})
            issued=IssuedLicenceDocument.objects.get()
            file_response = self.client.get(reverse("nc3_certificate_file", args=[issued.pk]))
            try:
                self.assertEqual(file_response.status_code, 200)
                self.assertTrue(b"".join(file_response.streaming_content).startswith(b"%PDF"))
            finally:
                file_response.close()
            self.client.logout()
            self.assertEqual(self.client.get(reverse("nc3_certificate_file",args=[issued.pk])).status_code,302)
            verification=self.client.get(token_url)
            self.assertEqual(verification.status_code,200)
            self.assertContains(verification,"DGN-12345")
            self.assertNotContains(verification,"maria@example.com")

    def test_stale_preview_cannot_be_issued(self):
        from django.test import RequestFactory
        self.prepare()
        request=RequestFactory().post('/',{"certificate_issue_authorisation":"on","certificate_draft_version":"stale"})
        with self.assertRaises(ValueError): issue_application_licence_document(self.application,issuer=self.registrar,delivery_channel="email",request=request)
        self.assertFalse(IssuedLicenceDocument.objects.exists())

    def test_missing_template_blocks_preparation_without_creating_a_draft(self):
        with self.settings(NC3_CERTIFICATE_TEMPLATE_PATH=Path(self.template_directory.name) / "missing.pdf"):
            with self.assertRaisesMessage(ValueError, "template is unavailable"):
                self.prepare()
        self.application.refresh_from_db()
        self.assertNotIn("atp_certificate", self.application.payload or {})
        self.assertFalse(self.application.atp_number)
        self.assertFalse(IssuedLicenceDocument.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_replaced_template_invalidates_prepared_draft_before_number_allocation(self):
        import fitz
        self.prepare()
        with fitz.open() as replacement:
            replacement.new_page(width=595, height=842).insert_text((43, 100), "REPLACEMENT SYNTHETIC TEMPLATE")
            replacement.save(self.template_path)
        with self.assertRaisesMessage(ValueError, "Council template changed"):
            issue_application_licence_document(self.application, issuer=self.registrar, delivery_channel="email")
        self.application.refresh_from_db()
        self.assertFalse(self.application.atp_number)
        self.assertFalse(IssuedLicenceDocument.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_template_blocks_preparation(self):
        self.template_path.write_bytes(b"not a PDF")
        with self.assertRaisesMessage(ValueError, "not a readable PDF"):
            self.prepare()
        self.application.refresh_from_db()
        self.assertNotIn("atp_certificate", self.application.payload or {})
        self.assertFalse(IssuedLicenceDocument.objects.exists())
