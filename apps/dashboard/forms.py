from datetime import datetime, time

from django import forms
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import AssistantFeedback, Receipt
from apps.workforce.models import ATPLicenceCollectionRegister, PracticingLicenseRecord


class AssistantFeedbackExpertReviewForm(forms.ModelForm):
    publish_to_knowledge = forms.BooleanField(
        required=False,
        initial=True,
        label='Publish this approved answer to the Staff AI knowledge library',
    )

    class Meta:
        model = AssistantFeedback
        fields = [
            'redacted_question',
            'redacted_feedback',
            'approved_answer',
            'authoritative_source_label',
            'authoritative_source_url',
            'reviewer_notes',
            'review_status',
        ]
        widgets = {
            'redacted_question': forms.Textarea(attrs={'rows': 3}),
            'redacted_feedback': forms.Textarea(attrs={'rows': 2}),
            'approved_answer': forms.Textarea(attrs={'rows': 6}),
            'reviewer_notes': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and not self.is_bound and not self.instance.redacted_question:
            self.fields['redacted_question'].initial = self.instance.original_question
        for field in self.fields.values():
            field.widget.attrs['class'] = (
                'form-check-input' if isinstance(field.widget, forms.CheckboxInput)
                else 'form-control'
            )


class ReceiptSubmissionForm(forms.ModelForm):
    class Meta:
        model = Receipt
        fields = [
            'official_receipt_no',
            'amount',
            'payment_method',
            'receipt_date',
            'receipt_image',
            'description',
            'application',
        ]
        widgets = {
            'official_receipt_no': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Official receipt number'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'payment_method': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Cash, bank deposit, online, etc.'}),
            'receipt_date': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}),
            'receipt_image': forms.ClearableFileInput(attrs={
                'class': 'form-control-file',
                'accept': '.pdf,image/jpeg,image/png,image/tiff',
            }),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Payment details or notes'}),
            'application': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        application_queryset = kwargs.pop('application_queryset', None)
        super().__init__(*args, **kwargs)
        if application_queryset is not None:
            self.fields['application'].queryset = application_queryset
        self.fields['application'].required = False
        self.fields['receipt_image'].label = 'Receipt evidence (PDF or image)'
        self.fields['receipt_image'].help_text = 'PDF, JPG, PNG, and TIFF files are accepted.'


class MedicalBoardATPReceiptForm(forms.ModelForm):
    """Staff-only receipt capture for a Medical Board practitioner's ATP."""

    receipt_date = forms.DateField(
        required=True,
        label='Payment date',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )

    class Meta:
        model = Receipt
        fields = [
            'official_receipt_no',
            'amount',
            'receipt_date',
            'payment_method',
            'atp_number',
            'practitioner_number',
            'receipt_image',
            'description',
        ]
        widgets = {
            'official_receipt_no': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Treasury or official receipt number',
            }),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'payment_method': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Cash, bank deposit, EFT, etc.',
            }),
            'atp_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'ATP number or reference'}),
            'practitioner_number': forms.TextInput(attrs={'class': 'form-control'}),
            'receipt_image': forms.ClearableFileInput(attrs={
                'class': 'form-control-file',
                'accept': '.pdf,image/jpeg,image/png,image/tiff',
            }),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, practitioner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['official_receipt_no'].required = True
        self.fields['amount'].required = True
        self.fields['receipt_image'].required = False
        self.fields['receipt_image'].label = 'Receipt evidence (PDF or image, optional)'
        self.fields['receipt_image'].help_text = 'PDF, JPG, PNG, and TIFF files are accepted.'
        if practitioner and not self.is_bound:
            self.fields['practitioner_number'].initial = (
                getattr(practitioner, 'registration_no', '')
                or getattr(practitioner, 'registration_number', '')
            )
            self.fields['description'].initial = (
                f'Medical Board ATP payment for {practitioner.first_name} {practitioner.last_name}.'
            )

    def clean_receipt_date(self):
        receipt_date = self.cleaned_data['receipt_date']
        value = datetime.combine(receipt_date, time.min)
        return timezone.make_aware(value) if settings.USE_TZ else value


class ATPLicenceCollectionRegisterForm(forms.ModelForm):
    """Staff entry form that mirrors the Nursing Council paper register book."""

    RECORD_PICKER_LIMIT = 80

    class Meta:
        model = ATPLicenceCollectionRegister
        fields = [
            "practicing_record",
            "receipt",
            "applicant_name",
            "hospital_clinic_or_institution",
            "collected_by",
            "collector_contact_details",
            "applicant_signature",
            "date_collected",
            "pngnc_office_signature",
            "collection_evidence",
            "notes",
        ]
        widgets = {
            "practicing_record": forms.Select(attrs={
                "class": "form-control atp-record-picker",
                "size": "8",
                "data-atp-record-picker": "true",
            }),
            "receipt": forms.Select(attrs={"class": "form-control"}),
            "applicant_name": forms.TextInput(attrs={"class": "form-control"}),
            "hospital_clinic_or_institution": forms.TextInput(attrs={"class": "form-control"}),
            "collected_by": forms.TextInput(attrs={"class": "form-control"}),
            "collector_contact_details": forms.TextInput(attrs={"class": "form-control"}),
            "applicant_signature": forms.TextInput(attrs={"class": "form-control"}),
            "date_collected": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "pngnc_office_signature": forms.TextInput(attrs={"class": "form-control"}),
            "collection_evidence": forms.ClearableFileInput(attrs={
                "class": "form-control-file",
                "accept": ".pdf,image/jpeg,image/png,image/tiff",
            }),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def __init__(self, *args, receipt_queryset=None, record_search="", **kwargs):
        super().__init__(*args, **kwargs)
        practicing_records = PracticingLicenseRecord.objects.filter(
            record_type="practicing_license",
            target_model__in={"nursingprofessional", "midwife", "nurseaide", "healthstudent"},
        )
        if self.instance and self.instance.pk:
            practicing_records = practicing_records.filter(
                Q(atp_collection_register_entry__isnull=True)
                | Q(pk=self.instance.practicing_record_id)
            )
        else:
            practicing_records = practicing_records.filter(atp_collection_register_entry__isnull=True)
        selected_record_id = None
        selected_value = None
        if self.is_bound:
            selected_value = self.data.get(self.add_prefix("practicing_record"))
        elif self.instance and self.instance.pk:
            selected_value = self.instance.practicing_record_id
        else:
            selected_value = self.initial.get("practicing_record")
        try:
            selected_record_id = int(selected_value)
        except (TypeError, ValueError):
            selected_record_id = None

        self.record_search = " ".join(str(record_search or "").split())
        filtered_records = practicing_records
        if self.record_search:
            search_filter = (
                Q(full_name__icontains=self.record_search)
                | Q(registration_no__icontains=self.record_search)
                | Q(practitioner_number__icontains=self.record_search)
                | Q(workplace_address__icontains=self.record_search)
                | Q(institution_name__icontains=self.record_search)
                | Q(source_sheet_name__icontains=self.record_search)
            )
            if self.record_search.isdigit():
                search_filter |= Q(record_year=int(self.record_search))
            filtered_records = filtered_records.filter(search_filter)

        ordered_records = filtered_records.order_by("-record_year", "full_name", "pk")
        self.record_total_matches = ordered_records.count()
        picker_ids = list(ordered_records.values_list("pk", flat=True)[:self.RECORD_PICKER_LIMIT])
        if selected_record_id and selected_record_id not in picker_ids:
            picker_ids.append(selected_record_id)
        self.record_has_more_results = self.record_total_matches > self.RECORD_PICKER_LIMIT
        self.record_picker_limit = self.RECORD_PICKER_LIMIT
        self.fields["practicing_record"].queryset = practicing_records.filter(pk__in=picker_ids).order_by("-record_year", "full_name", "pk")
        self.fields["practicing_record"].label = "Issued ATP / practising licence record"
        self.fields["practicing_record"].empty_label = "Search or choose an issued ATP record"
        self.fields["practicing_record"].help_text = (
            "Search by applicant name, registration number, practitioner number, facility, institute, source sheet, or year. "
            "Only Nursing Council ATP/practising licence records not already collected are shown."
        )
        self.fields["practicing_record"].label_from_instance = lambda record: (
            f"{record.full_name} - {record.registration_no or record.practitioner_number or 'No registration'} "
            f"({record.record_year or 'No year'}) - {record.workplace_address or record.institution_name or record.source_sheet_name or 'No facility'}"
        )
        self.fields["receipt"].required = False
        self.fields["receipt"].queryset = receipt_queryset if receipt_queryset is not None else Receipt.objects.none()
        self.fields["receipt"].label = "Related ATP payment receipt (optional)"
        self.fields["collection_evidence"].label = "Signed register page or collection evidence (optional)"
        self.fields["collection_evidence"].help_text = "PDF, JPG, PNG, and TIFF files are accepted."

    def clean_practicing_record(self):
        record = self.cleaned_data["practicing_record"]
        if record.record_type != "practicing_license" or record.target_model not in {
            "nursingprofessional", "midwife", "nurseaide", "healthstudent",
        }:
            raise forms.ValidationError("Select an active Nursing Council ATP/practising licence record.")
        return record
