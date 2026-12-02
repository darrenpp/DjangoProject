"""Registrar-controlled NC3 certificates using the confirmed Council template."""
from datetime import date
from io import BytesIO
from pathlib import Path
import hashlib
import json

from django import forms
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from apps.dashboard.access import is_nursing_council_staff, can_manage_regulatory_operations, can_access_application_record
from apps.workforce.models import Application, IssuedLicenceDocument, Qualification
from .nursing_council_workflows import audit_action

ASSETS = Path(__file__).resolve().parent.parent / "certificate_templates"
TEMPLATE_VERSION = "confirmed-july-2026"


def _template_bytes():
    """Read the privately provisioned template without exposing its path to users."""
    configured = getattr(settings, "NC3_CERTIFICATE_TEMPLATE_PATH", "")
    path = Path(configured).expanduser() if configured else ASSETS / "nc3_atp_confirmed_background.pdf"
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise ValueError(
            "The approved Council certificate template is unavailable. "
            "Ask the system administrator to provision NC3_CERTIFICATE_TEMPLATE_PATH before preparing or issuing certificates."
        ) from exc
    if not content:
        raise ValueError("The approved Council certificate template is empty. Ask the system administrator to provision a valid PDF.")
    return content


def require_nc3_issuer(user, application):
    if not (is_nursing_council_staff(user) and can_manage_regulatory_operations(user) and can_access_application_record(user, application)):
        raise ValueError("Only an authorised Nursing Council registrar or approved issuing officer may prepare or issue this certificate.")
    if application.form_code != "NC3" or application.status != "approved":
        raise ValueError("An approved NC3 renewal is required before preparing or issuing an ATP certificate.")
    if not application.professional:
        raise ValueError("Link the approved renewal to a verified practitioner first.")


class NC3CertificateForm(forms.Form):
    valid_from = forms.DateField(label="Valid from", widget=forms.DateInput(attrs={"type": "date"}))
    valid_until = forms.DateField(label="Expiry date", widget=forms.DateInput(attrs={"type": "date"}))
    category = forms.CharField(max_length=150, label="Category of registration")
    professional_title = forms.CharField(max_length=100, label="Professional title")
    speciality = forms.CharField(max_length=150, label="Practitioner speciality", help_text="Use N/A when there is no verified speciality.")
    authorisation = forms.BooleanField(label="I have verified these details and validity dates, and authorise use of the Council seal and registrar signature in the confirmed template.")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("valid_from") and cleaned.get("valid_until") and cleaned["valid_until"] <= cleaned["valid_from"]:
            self.add_error("valid_until", "Expiry must be later than the valid-from date.")
        return cleaned


def certificate_initial(application):
    snapshot = (application.payload or {}).get("atp_certificate", {})
    if snapshot:
        return {key: snapshot.get(key, "") for key in ("valid_from", "valid_until", "category", "professional_title", "speciality")}
    professional = application.professional
    payload = application.payload or {}
    from .licence_issuance import _latest_practicing_record
    record = _latest_practicing_record(application)
    categories = {"bachelor": "BACHELOR GENERAL NURSING", "diploma": "DIPLOMA GENERAL NURSING", "certificate": "CERTIFICATE GENERAL NURSING", "nursing_aides": "CERTIFICATE NURSING AIDES"}
    titles = {"registered_nurse": "REGISTERED NURSE", "enrolled_nurse": "ENROLLED NURSE", "nurse_aide": "NURSE AIDE"}
    return {
        "category": payload.get("program_completed") or categories.get(payload.get("qualification_type")) or getattr(professional, "qualification_level", "") or getattr(record, "qualification_name", ""),
        "professional_title": titles.get(payload.get("registration_category")) or getattr(record, "category", "") or "REGISTERED NURSE",
        "speciality": getattr(record, "specialty", "") or "N/A",
        # Require explicit Council dates; do not inherit the legacy year-end calculation.
        "valid_from": "", "valid_until": "",
    }


def _verified_identity(application):
    professional = application.professional
    name = " ".join(filter(None, [getattr(professional, "first_name", ""), getattr(professional, "middle_name", ""), getattr(professional, "last_name", "")]))
    registration = getattr(professional, "registration_no", "")
    if not name or not registration:
        raise ValueError("The linked practitioner must have a verified full name and Council registration number.")
    return name, registration


@transaction.atomic
def prepare_nc3_certificate(application, *, actor, data, request=None):
    application = Application.objects.select_for_update().get(pk=application.pk)
    require_nc3_issuer(actor, application)
    if application.issued_documents.filter(document_type="authority_to_practice").exists():
        raise ValueError("This renewal already has an issued ATP certificate. Reprint the archived certificate; its approved details cannot be changed here.")
    form = NC3CertificateForm(data=data)
    if not form.is_valid():
        raise ValueError(" ".join(f"{field}: {' '.join(errors)}" for field, errors in form.errors.items()))
    name, registration = _verified_identity(application)
    cleaned = form.cleaned_data
    snapshot = {key: value.isoformat() if isinstance(value, date) else value for key, value in cleaned.items() if key != "authorisation"}
    path = reverse("nc3_atp_verify", args=[application.verification_token])
    snapshot.update(full_name=name, registration_number=registration, template_version=TEMPLATE_VERSION,
        prepared_by=actor.pk, prepared_at=timezone.now().isoformat(), verification_url=request.build_absolute_uri(path) if request else path,
        template_sha256=hashlib.sha256(_template_bytes()).hexdigest())
    # Validate actual PDF layout before saving a reviewable draft.
    render_nc3_certificate(snapshot, "DRAFT", preview=True)
    payload = dict(application.payload or {}); payload["atp_certificate"] = snapshot
    application.payload = payload; application.save(update_fields=["payload"])
    audit_action("ATP_CERTIFICATE_PREPARED", application, actor=actor, request=request, new_values={"template_version": TEMPLATE_VERSION, "valid_from": snapshot["valid_from"], "valid_until": snapshot["valid_until"]})
    return application


def certificate_snapshot(application):
    snapshot = (application.payload or {}).get("atp_certificate")
    if not snapshot:
        raise ValueError("Prepare and preview the certificate with explicitly confirmed validity dates before issuance.")
    form = NC3CertificateForm(data={**snapshot, "authorisation": True})
    if not form.is_valid():
        raise ValueError("The certificate draft is incomplete. Prepare it again before issuance.")
    name, registration = _verified_identity(application)
    if snapshot.get("full_name") != name or snapshot.get("registration_number") != registration:
        raise ValueError("Practitioner identity changed after preparation. Prepare a fresh preview before issuance.")
    current_hash = hashlib.sha256(_template_bytes()).hexdigest()
    if snapshot.get("template_sha256") != current_hash:
        raise ValueError("The Council template changed. Prepare a fresh preview before issuance.")
    return snapshot


def render_nc3_certificate(snapshot, number, *, preview=False):
    import fitz
    import qrcode
    template = _template_bytes()
    try:
        doc = fitz.open(stream=template, filetype="pdf")
    except (RuntimeError, ValueError) as exc:
        raise ValueError("The approved Council certificate template is not a readable PDF. Ask the system administrator to replace it.") from exc
    if len(doc) != 1:
        doc.close()
        raise ValueError("The approved Council certificate template must contain exactly one page.")
    page = doc[0]
    def line(rect, text, size=10):
        for font_size in (size, 9, 8, 7):
            if font_size > size: continue
            # Measure before drawing so a failed fit cannot leave partial text.
            if fitz.get_text_length(text, fontname="tibo", fontsize=font_size) <= rect[2]-rect[0]:
                if page.insert_textbox(fitz.Rect(rect), text, fontname="tibo", fontsize=font_size, color=(0,0,0)) >= 0:
                    return
        raise ValueError("Certificate details are too long for the confirmed template. Review the category, name, title or speciality before preparing again.")
    line((43,258,294,273), "REGISTRATION NUMBER: " + snapshot["registration_number"], 9)
    line((295,258,552,273), "AUTHORITY TO PRACTISE NUMBER: " + number, 8)
    line((43,274,552,289), "CATEGORY OF REGISTRATION: " + snapshot["category"].upper(), 10)
    line((43,289,305,304), "FULL NAME: " + snapshot["full_name"].upper(), 9)
    line((307,289,552,304), "PROFESSIONAL TITLE: " + snapshot["professional_title"].upper(), 8)
    line((43,305,552,321), "PRACTITIONER SPECIALITY: " + snapshot["speciality"].upper(), 9)
    start = date.fromisoformat(snapshot["valid_from"]); end = date.fromisoformat(snapshot["valid_until"])
    line((43,350,555,373), f"VALIDITY OF AUTHORITY: {start:%d %B %Y} to Expiry Date: {end:%d %B %Y}", 11)
    if preview:
        page.insert_text((57,642), "DRAFT - NOT VALID FOR PRACTICE", fontsize=26, color=(.75,0,0), fill_opacity=.55)
        page.insert_text((43,767), "PREVIEW ONLY - no certificate number allocated and no document issued.", fontsize=9, color=(.7,0,0))
    else:
        qr=qrcode.make(snapshot["verification_url"]); image=BytesIO(); qr.save(image,format="PNG")
        page.insert_image(fitz.Rect(482,676,551,745),stream=image.getvalue())
        page.insert_text((481,758),"Verify ATP record",fontsize=8)
        page.insert_text((43,767),"Certificate reference: " + number,fontsize=8)
    doc.set_metadata({"title": "ATP Certificate - " + number, "author": "Papua New Guinea Nursing Council"})
    content = doc.tobytes(garbage=4,deflate=True)
    doc.close()
    return content


@transaction.atomic
def issue_nc3_certificate(application, *, issuer, delivery_channel="both", request=None):
    application = Application.objects.select_for_update().get(pk=application.pk)
    require_nc3_issuer(issuer, application)
    existing = application.issued_documents.filter(document_type="authority_to_practice").order_by("issued_at", "pk").first()
    if existing:
        return existing
    snapshot = certificate_snapshot(application)
    if request is not None and request.POST.get("certificate_issue_authorisation") != "on":
        raise ValueError("Confirm registrar authorisation after reviewing the certificate preview.")
    if request is not None and request.POST.get("certificate_draft_version") != snapshot["prepared_at"]:
        raise ValueError("The certificate draft changed. Reopen the current preview before issuing.")
    from .licence_issuance import _issue_application_licence_document
    from .nursing_council_workflows import allocate_atp_number
    application.atp_number = application.atp_number or allocate_atp_number()
    application.save(update_fields=["atp_number"])
    expiry = date.fromisoformat(snapshot["valid_until"])
    application.expiry_date = expiry; application.save(update_fields=["expiry_date"])
    issued = _issue_application_licence_document(application, issuer=issuer, delivery_channel=delivery_channel, request=request)
    issued.notes = json.dumps({"certificate_snapshot": snapshot, "delivery_note": issued.notes}, sort_keys=True)
    issued.save(update_fields=["notes"])
    professional=application.professional
    if hasattr(professional,"license_expiry_date"):
        professional.license_expiry_date=expiry; professional.save(update_fields=["license_expiry_date"])
    if issued.practicing_record:
        record=issued.practicing_record
        raw=dict(record.raw_payload or {}); raw["atp_certificate"]=snapshot; raw["atp_number"]=issued.document_number
        record.raw_payload=raw; record.save(update_fields=["raw_payload"])
    audit_action("ATP_CERTIFICATE_FINALISED", application, actor=issuer, request=request, new_values={"document_number": issued.document_number,"template_version":TEMPLATE_VERSION,"valid_from":snapshot["valid_from"],"valid_until":snapshot["valid_until"]})
    return issued
