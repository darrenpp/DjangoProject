from django import forms
from pathlib import Path

from apps.accounts.models import User
from apps.documents.models import DocumentVersion
from apps.workforce.profile_updates import ProfessionalProfileUpdateRequestForm
from django.utils import timezone

from .ai_pipeline import evaluate_import_readiness
from .models import OCRCorrection, OCRDocument
from .scoping import (
    GLOBAL_FORM_TYPE_CHOICES,
    allowed_form_type_values,
    allowed_regulatory_body_values,
    body_scopes_from_document_scopes,
    coerce_classification_for_scope,
    form_type_choices_for_body_scopes,
    primary_body_scope,
    regulatory_body_choices_for_document_scopes,
)


ALLOWED_OCR_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}


class OCRImportForm(forms.Form):
    pdf_file = forms.FileField(label="PDF or Image File")
    document_version = forms.ModelChoiceField(
        queryset=DocumentVersion.objects.select_related("document").order_by("-uploaded_at"),
        required=False,
        empty_label="Process as standalone OCR file",
    )

    def __init__(self, *args, **kwargs):
        office_scope = kwargs.pop("office_scope", "")
        visible_scopes = kwargs.pop("visible_scopes", None)
        super().__init__(*args, **kwargs)
        queryset = DocumentVersion.objects.select_related("document").order_by("-uploaded_at")
        if visible_scopes:
            queryset = queryset.filter(document__office_scope__in=visible_scopes)
        if office_scope:
            queryset = queryset.filter(document__office_scope=office_scope)
        self.fields["document_version"].queryset = queryset[:200]
        self.fields["pdf_file"].widget.attrs.update({
            "class": "form-control-file",
            "accept": ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp",
        })
        self.fields["document_version"].widget.attrs.update({"class": "form-control"})

    def clean_pdf_file(self):
        upload = self.cleaned_data["pdf_file"]
        extension = Path(upload.name or "").suffix.lower()
        if extension not in ALLOWED_OCR_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_OCR_EXTENSIONS))
            raise forms.ValidationError(f"Upload a supported OCR file type: {allowed}.")
        return upload


class OCRStructuredReviewForm(forms.Form):
    form_type = forms.ChoiceField(
        choices=GLOBAL_FORM_TYPE_CHOICES,
    )
    regulatory_body = forms.ChoiceField(choices=OCRDocument.REGULATORY_BODY_CHOICES)
    review_status = forms.ChoiceField(choices=OCRDocument.REVIEW_STATUS_CHOICES)
    approve_for_training = forms.BooleanField(
        required=False,
        label="Registrar approval: include these verified corrections in the versioned training dataset",
    )
    applicant_name = forms.CharField(max_length=255, required=False)
    first_name = forms.CharField(max_length=100, required=False)
    last_name = forms.CharField(max_length=100, required=False)
    date_of_birth = forms.CharField(max_length=30, required=False, help_text="Use YYYY-MM-DD where known.")
    gender = forms.CharField(max_length=30, required=False)
    nationality = forms.CharField(max_length=100, required=False)
    contact_number = forms.CharField(max_length=50, required=False)
    email_address = forms.EmailField(required=False)
    registration_number = forms.CharField(max_length=100, required=False)
    practitioner_number = forms.CharField(max_length=100, required=False)
    licence_number = forms.CharField(max_length=100, required=False)
    employer_name = forms.CharField(max_length=255, required=False)
    place_of_work = forms.CharField(max_length=255, required=False)
    occupation = forms.CharField(max_length=150, required=False)
    province = forms.CharField(max_length=100, required=False)
    postal_address = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    STRUCTURED_FIELD_NAMES = (
        "applicant_name", "first_name", "last_name", "date_of_birth", "gender",
        "nationality", "contact_number", "email_address", "registration_number",
        "practitioner_number", "licence_number", "employer_name", "place_of_work",
        "occupation", "province", "postal_address",
    )

    def __init__(self, *args, ocr_document=None, **kwargs):
        self.ocr_document = ocr_document
        self.reviewer = kwargs.pop("reviewer", None)
        self.allow_training_approval = kwargs.pop("allow_training_approval", False)
        self.visible_scopes = kwargs.pop("visible_scopes", None)
        self.office_scope = kwargs.pop("office_scope", "")
        self.body_scopes = body_scopes_from_document_scopes(self.visible_scopes)
        if self.office_scope in {"nursing", "medical"}:
            self.body_scopes = [self.office_scope]
        trusted_scope = self.office_scope or primary_body_scope(self.visible_scopes)
        if ocr_document is not None and not args and "data" not in kwargs:
            initial = dict(ocr_document.extracted_fields or {})
            form_type, regulatory_body = coerce_classification_for_scope(
                ocr_document.form_type,
                ocr_document.regulatory_body,
                trusted_scope,
            )
            initial.update({
                "form_type": form_type,
                "regulatory_body": regulatory_body,
                "review_status": ocr_document.review_status,
            })
            kwargs["initial"] = initial
        super().__init__(*args, **kwargs)
        self.fields["form_type"].choices = form_type_choices_for_body_scopes(self.body_scopes)
        self.fields["regulatory_body"].choices = regulatory_body_choices_for_document_scopes(
            self.body_scopes or self.visible_scopes
        )
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"
        self.fields["approve_for_training"].widget.attrs["class"] = "form-check-input"
        if ocr_document is not None:
            for field_name in self.STRUCTURED_FIELD_NAMES:
                confidence = round(float((ocr_document.field_confidences or {}).get(field_name, 0)) * 100)
                field = self.fields[field_name]
                existing_help = str(field.help_text or "").strip()
                confidence_help = f"AI confidence: {confidence}%. Verify against the original scan."
                field.help_text = f"{existing_help} {confidence_help}".strip()
                if confidence < 92:
                    field.widget.attrs["class"] += " border-warning bg-warning-subtle"
                    field.widget.attrs["data-low-confidence"] = "true"
        if not self.allow_training_approval:
            self.fields["approve_for_training"].disabled = True
            self.fields["approve_for_training"].help_text = "Only a registrar or administrator can approve training examples."

    def clean_form_type(self):
        value = self.cleaned_data["form_type"]
        if value not in allowed_form_type_values(self.body_scopes):
            raise forms.ValidationError("This form type is not available in your regulatory office scope.")
        return value

    def clean_regulatory_body(self):
        value = self.cleaned_data["regulatory_body"]
        allowed_values = allowed_regulatory_body_values(self.body_scopes or self.visible_scopes)
        if value not in allowed_values:
            raise forms.ValidationError("This regulatory body is not available in your current portal scope.")
        return value

    def save(self):
        if self.ocr_document is None:
            raise ValueError("An OCR document is required.")
        before_values = {
            "form_type": self.ocr_document.form_type,
            "regulatory_body": self.ocr_document.regulatory_body,
            **dict(self.ocr_document.extracted_fields or {}),
        }
        extracted_fields = {
            name: self.cleaned_data.get(name, "")
            for name in self.STRUCTURED_FIELD_NAMES
            if self.cleaned_data.get(name)
        }
        self.ocr_document.extracted_fields = extracted_fields
        self.ocr_document.form_type = self.cleaned_data["form_type"]
        self.ocr_document.regulatory_body = self.cleaned_data["regulatory_body"]
        self.ocr_document.review_status = self.cleaned_data["review_status"]
        self.ocr_document.applicant_name = extracted_fields.get("applicant_name", "")
        self.ocr_document.registration_number = extracted_fields.get("registration_number", "")
        self.ocr_document.practitioner_number = extracted_fields.get("practitioner_number", "")
        corrected_values = {
            "form_type": self.ocr_document.form_type,
            "regulatory_body": self.ocr_document.regulatory_body,
            **extracted_fields,
        }
        changed_fields = sorted(
            key for key in set(before_values) | set(corrected_values)
            if before_values.get(key, "") != corrected_values.get(key, "")
        )
        field_confidences = dict(self.ocr_document.field_confidences or {})
        if self.ocr_document.review_status == "corrected":
            for field_name in extracted_fields:
                field_confidences[field_name] = 1.0
        self.ocr_document.field_confidences = field_confidences
        readiness = evaluate_import_readiness(
            self.ocr_document.form_type,
            extracted_fields,
            field_confidences,
            self.ocr_document.review_status,
        )
        self.ocr_document.import_ready = readiness["ready"]
        metadata = dict(self.ocr_document.extracted_metadata or {})
        metadata["import_readiness"] = readiness
        self.ocr_document.extracted_metadata = metadata
        self.ocr_document.save(update_fields=[
            "extracted_fields", "form_type", "regulatory_body", "review_status",
            "applicant_name", "registration_number", "practitioner_number",
            "field_confidences", "import_ready", "extracted_metadata",
        ])
        if changed_fields or self.ocr_document.review_status == "corrected":
            approved = bool(
                self.allow_training_approval
                and self.cleaned_data.get("approve_for_training")
                and self.ocr_document.review_status == "corrected"
            )
            OCRCorrection.objects.create(
                ocr_document=self.ocr_document,
                corrected_by=self.reviewer,
                before_values=before_values,
                corrected_values=corrected_values,
                changed_fields=changed_fields,
                approved_for_training=approved,
                approved_by=self.reviewer if approved else None,
                approved_at=timezone.now() if approved else None,
            )
        return self.ocr_document


class OCRProfileUpdateProposalForm(ProfessionalProfileUpdateRequestForm):
    """Stage OCR values for review; never apply them directly to a registry record."""

    account = forms.ModelChoiceField(
        queryset=User.objects.none(),
        label="Existing linked account and professional record",
        help_text="Only a strong OCR match is offered. The official record remains unchanged until a registrar approves the staged update.",
    )

    def __init__(self, *args, account_matches=(), initial=None, **kwargs):
        proposed_changes = dict(initial or {})
        super().__init__(*args, initial=proposed_changes, **kwargs)
        self.fields["update_type"].choices = [
            ("contact", "Contact details"),
            ("workplace", "Current workplace"),
            ("qualification", "Qualification or specialist credential"),
        ]
        matches_by_id = {match.account.pk: match for match in account_matches}
        self.fields["account"].queryset = User.objects.filter(pk__in=matches_by_id).order_by("username")
        self.fields["account"].label_from_instance = lambda account: (
            f"{account.get_full_name()} ({account.username}) — {matches_by_id[account.pk].method}"
        )
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")

        if "update_type" not in proposed_changes:
            if any(key in proposed_changes for key in ("primary_phone", "email", "province")):
                self.fields["update_type"].initial = "contact"
            elif any(key in proposed_changes for key in ("employer_name", "workplace_name", "position_title")):
                self.fields["update_type"].initial = "workplace"
            elif "qualification_name" in proposed_changes:
                self.fields["update_type"].initial = "qualification"
