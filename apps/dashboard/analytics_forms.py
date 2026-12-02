from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from .analytics_models import AnalyticsEvidence, AnalyticsIdentityLink
from .reports import _registry_models_for_office
from .scoped_kpis import _application_queryset


class EvidenceForm(forms.ModelForm):
    identity_checked = forms.BooleanField(required=False, label='I independently checked this person’s identity and supporting evidence')
    subject_model = forms.ChoiceField(required=False)
    class Meta:
        model = AnalyticsEvidence
        exclude = ['scope', 'verified_by', 'created_at', 'withdrawn_at', 'withdrawn_by', 'withdrawal_reason']
        widgets = {field: forms.DateInput(attrs={'type': 'date'}) for field in ['effective_date', 'end_date', 'confirmed_on', 'renewal_due']}

    def __init__(self, scope, *args, **kwargs):
        self.scope = scope
        super().__init__(*args, **kwargs)
        self.models = {model._meta.model_name: model for _, model in _registry_models_for_office(scope)}
        self.fields['subject_model'].choices = [('', 'Not applicable')] + [(model._meta.model_name, label) for label, model in _registry_models_for_office(scope)]
        self.fields['application'].queryset = _application_queryset(scope)
        self.fields['previous_authority'].queryset = AnalyticsEvidence.objects.filter(scope=scope, kind='authority', withdrawn_at__isnull=True)
        for name, field in self.fields.items():
            field.widget.attrs['class'] = 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-control'
        self.fields['effective_date'].help_text = 'Population: census/reference date. Employment: posting start. Authority: effective date.'
        self.fields['confirmed_on'].help_text = 'Date the source or employment was independently checked.'
        self.fields['reference'].help_text = 'Unique private evidence reference. Do not enter sensitive content.'

    def clean(self):
        data = super().clean()
        kind = data.get('kind'); start = data.get('effective_date'); end = data.get('end_date'); confirmed = data.get('confirmed_on')
        if start and end and end < start: self.add_error('end_date', 'End date must not precede the effective date.')
        if confirmed and confirmed > timezone.localdate(): self.add_error('confirmed_on', 'Confirmation cannot be in the future.')
        if start and start > timezone.localdate(): self.add_error('effective_date', 'Observed evidence cannot start in the future. Use Planning for scenarios.')
        if kind in {'authority', 'posting', 'education'}:
            model = self.models.get(data.get('subject_model'))
            if not model or not model.objects.filter(pk=data.get('subject_id')).exists():
                raise ValidationError('Choose an existing registry person in this office. Source rows are not registry people.')
            if not data.get('identity_checked'): self.add_error('identity_checked', 'Independent identity/evidence confirmation is required.')
            subject = model.objects.get(pk=data['subject_id'])
            if not data.get('province'): data['province'] = subject.province or ''
            if not data.get('cadre') and subject.cadre_id: data['cadre'] = subject.cadre.name
        else:
            if data.get('subject_id') or data.get('subject_model'): raise ValidationError('Population and benchmark observations do not identify an individual.')
        for field, maximum in [('fte', 2), ('hours_per_week', 168)]:
            value = data.get(field)
            if value is not None and not 0 <= value <= maximum: self.add_error(field, f'Enter a value between 0 and {maximum}.')
        if kind == 'authority':
            if not end: self.add_error('end_date', 'A verified authority expiry date is required.')
            if not data.get('authority_type'): self.add_error('authority_type', 'Record the authority type.')
            app = data.get('application')
            if app and (app.status != 'approved' or app.content_type_id is None or app.content_type.model != data.get('subject_model') or app.object_id != data.get('subject_id')):
                self.add_error('application', 'Use an approved application for this same person.')
            previous = data.get('previous_authority')
            if previous and (previous.subject_id != data.get('subject_id') or previous.subject_model != data.get('subject_model')):
                self.add_error('previous_authority', 'Previous authority must belong to this same person.')
            if previous and not app: self.add_error('application', 'Link the approved renewal application before recording replacement evidence.')
        if kind == 'posting' and not data.get('facility'): self.add_error('facility', 'A structured facility is required.')
        if kind == 'education':
            if not data.get('institution'): self.add_error('institution', 'Choose the training institution.')
            cohort = data.get('cohort_year')
            if not cohort or not 1900 <= cohort <= timezone.localdate().year: self.add_error('cohort_year', 'Enter a valid graduation cohort year.')
        if kind in {'population', 'benchmark'}:
            if not data.get('province'): self.add_error('province', 'Choose the exact province label used by workforce data.')
            if not data.get('boundary_version'): self.add_error('boundary_version', 'Document the geographic boundary version.')
        if kind == 'population' and not data.get('population'): self.add_error('population', 'A positive documented population is required.')
        if kind == 'benchmark' and (data.get('value') is None or data['value'] < 0): self.add_error('value', 'Enter the approved practitioners-per-10,000 benchmark.')
        if data.get('renewal_due') and start and data['renewal_due'] < start: self.add_error('renewal_due', 'Renewal due date cannot precede the authority start.')
        return data


class IdentityLinkForm(forms.ModelForm):
    subject_model = forms.ChoiceField()
    confirmed = forms.BooleanField(label='I independently verified that the registry entry represents this canonical identity')
    class Meta:
        model = AnalyticsIdentityLink
        fields = ['canonical_key', 'subject_model', 'subject_id', 'proof_reference']
    def __init__(self, scope, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.scope = scope
        self.models = {model._meta.model_name:model for _, model in _registry_models_for_office(scope)}
        self.fields['subject_model'].choices = [(model._meta.model_name,label) for label,model in _registry_models_for_office(scope)]
        self.fields['canonical_key'].help_text = 'Keep the generated UUID for a new identity. Reuse an existing canonical UUID only after confirming the two entries are the same person.'
        for field in self.fields.values(): field.widget.attrs['class'] = 'form-control'
    def clean(self):
        data = super().clean(); model = self.models.get(data.get('subject_model'))
        if not model or not model.objects.filter(pk=data.get('subject_id')).exists(): raise ValidationError('Registry subject must exist in this office.')
        if AnalyticsIdentityLink.objects.filter(scope=self.scope, subject_model=data.get('subject_model'), subject_id=data.get('subject_id'), withdrawn_at__isnull=True).exists():
            raise ValidationError('This subject already has an active identity link. Withdraw it with a reason before correcting it.')
        return data
