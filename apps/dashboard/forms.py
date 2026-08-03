from django import forms

from .models import AssistantFeedback, Receipt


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
            'receipt_image': forms.ClearableFileInput(attrs={'class': 'form-control-file'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Payment details or notes'}),
            'application': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        application_queryset = kwargs.pop('application_queryset', None)
        super().__init__(*args, **kwargs)
        if application_queryset is not None:
            self.fields['application'].queryset = application_queryset
        self.fields['application'].required = False
