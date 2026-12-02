from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.security import get_client_ip
from apps.workforce.models import (
    AuditLog, LicenceCollectionRegister, LicenceCollectionSequence,
    NURSING_IMPORT_TARGET_MODELS, PracticingLicenseRecord,
)
from .access import can_manage_regulatory_operations, is_nursing_council_staff


REGISTER_LABELS = dict(LicenceCollectionRegister.REGISTER_TYPES)


def eligible_records(register_type):
    records = PracticingLicenseRecord.objects.filter(target_model__in=NURSING_IMPORT_TARGET_MODELS)
    if register_type == 'overseas':
        return records.filter(record_type__in=['full_approved', 'provisional', 'temporary'], applicant_type__iexact='overseas')
    return records.filter(record_type={'full': 'full_approved', 'provisional': 'provisional', 'temporary': 'temporary'}[register_type])


class LicenceCollectionForm(forms.ModelForm):
    issued_confirmed = forms.BooleanField(label='I confirm this certificate has already been issued and this entry records its collection.')

    class Meta:
        model = LicenceCollectionRegister
        fields = ['practicing_record', 'applicant_name', 'hospital_clinic_or_institution',
                  'certificate_number', 'date_submitted', 'date_screened', 'collected_by',
                  'collector_contact_details', 'applicant_signature', 'date_collected',
                  'pngnc_office_signature', 'collection_evidence', 'notes']

    def __init__(self, *args, register_type, record_search='', **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.register_type = register_type
        records = eligible_records(register_type)
        if record_search:
            match = (Q(full_name__icontains=record_search) | Q(registration_no__icontains=record_search)
                                     | Q(practitioner_number__icontains=record_search) | Q(workplace_address__icontains=record_search)
                                     | Q(institution_name__icontains=record_search) | Q(source_sheet_name__icontains=record_search))
            if record_search.isdigit():
                match |= Q(record_year=int(record_search))
            records = records.filter(match)
        self.record_total_matches = records.count()
        ids = list(records.order_by('-record_year', 'full_name').values_list('pk', flat=True)[:80])
        selected = self.data.get('practicing_record') if self.is_bound else self.initial.get('practicing_record', self.instance.practicing_record_id)
        if str(selected or '').isdigit():
            ids.append(int(selected))
        field = self.fields['practicing_record']
        field.queryset = eligible_records(register_type).filter(pk__in=ids).order_by('-record_year', 'full_name')
        field.label = 'Linked licence record (optional)'
        field.empty_label = 'Paper-issued certificate / no linked record'
        field.label_from_instance = lambda r: f'{r.full_name} — {r.registration_no or r.practitioner_number} ({r.record_year or "No year"})'
        field.help_text = 'Search above to find a record. For a paper-issued certificate, enter the applicant and certificate details below.'
        for name, field in self.fields.items():
            field.widget.attrs['class'] = 'form-check-input' if name == 'issued_confirmed' else 'form-control'
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'})
        self.fields['notes'].widget.attrs['rows'] = 3
        self.fields['collection_evidence'].widget = forms.FileInput(attrs={'class': 'form-control', 'accept': '.pdf,.jpg,.jpeg,.png,.tif,.tiff'})
        self.fields['collection_evidence'].help_text = 'Signed page, optional; PDF or image, maximum 10 MB. Names above are signature references, not captured handwritten signatures.'

    def clean_collection_evidence(self):
        evidence = self.cleaned_data.get('collection_evidence')
        if evidence and evidence.size > 10 * 1024 * 1024:
            raise forms.ValidationError('Evidence must be 10 MB or smaller.')
        return evidence

    def clean(self):
        data = super().clean()
        collected = data.get('date_collected')
        if collected:
            if collected > timezone.localdate():
                self.add_error('date_collected', 'Collection date cannot be in the future.')
            for field in ['date_submitted', 'date_screened']:
                if data.get(field) and data[field] > collected:
                    self.add_error(field, 'This date cannot be after collection.')
            year = self.instance.register_year if self.instance.pk else collected.year
            duplicates = LicenceCollectionRegister.objects.filter(
                register_type=self.instance.register_type, register_year=year,
                certificate_number=data.get('certificate_number', '').strip().upper(),
            ).exclude(pk=self.instance.pk)
            if duplicates.exists():
                self.add_error('certificate_number', 'This certificate already has a collection entry in this register year. Edit that entry instead.')
        if data.get('certificate_number'):
            data['certificate_number'] = data['certificate_number'].strip().upper()
        return data


@login_required
def licence_collection_register(request, register_type, entry_id=None):
    if not is_nursing_council_staff(request.user):
        return HttpResponseForbidden('Nursing Council staff access is required.')
    if register_type not in REGISTER_LABELS:
        raise Http404
    entries = LicenceCollectionRegister.objects.filter(register_type=register_type).select_related('practicing_record')
    entry = get_object_or_404(entries, pk=entry_id) if entry_id else None
    can_manage = can_manage_regulatory_operations(request.user)
    record_query = (request.POST.get('_record_search', '') if request.method == 'POST' else request.GET.get('record_q', '')).strip()
    initial = {}
    selected = request.GET.get('record', '')
    if not entry and selected.isdigit():
        record = eligible_records(register_type).filter(pk=int(selected)).first()
        if record:
            initial = dict(practicing_record=record.pk, applicant_name=record.full_name,
                           certificate_number=record.registration_no or record.practitioner_number,
                           hospital_clinic_or_institution=record.workplace_address or record.institution_name,
                           collected_by=record.full_name)
    form = LicenceCollectionForm(request.POST if request.method == 'POST' else None,
                                 request.FILES if request.method == 'POST' else None,
                                 instance=entry, initial=initial, register_type=register_type, record_search=record_query)
    if request.method == 'POST':
        if not can_manage:
            return HttpResponseForbidden('Your account has view-only access to this register.')
        if form.is_valid():
            try:
                with transaction.atomic():
                    item = form.save(commit=False)
                    is_new = item.pk is None
                    if is_new:
                        item.register_year = item.date_collected.year
                        sequence, _ = LicenceCollectionSequence.objects.get_or_create(register_type=register_type, register_year=item.register_year)
                        sequence = LicenceCollectionSequence.objects.select_for_update().get(pk=sequence.pk)
                        sequence.last_number += 1
                        sequence.save(update_fields=['last_number'])
                        item.entry_number = sequence.last_number
                        item.created_by = request.user
                    item.save()
                    AuditLog.objects.create(actor=request.user,
                        action='LICENCE_COLLECTION_REGISTERED' if is_new else 'LICENCE_COLLECTION_UPDATED',
                        entity_type='LicenceCollectionRegister', entity_id=str(item.pk),
                        new_values_json={'register_type': register_type, 'register_year': item.register_year,
                                         'entry_number': item.entry_number, 'certificate_number': item.certificate_number,
                                         'date_collected': item.date_collected.isoformat(), 'issued_confirmed': True},
                        ip_address=get_client_ip(request) or None, user_agent=request.META.get('HTTP_USER_AGENT', ''))
            except IntegrityError:
                form.add_error(None, 'This certificate may already have been collected. Refresh the register and check its entries before trying again.')
            else:
                messages.success(request, f'{REGISTER_LABELS[register_type]} collection entry {item.register_year}-{item.entry_number} saved.')
                return redirect('licence_collection_register', register_type=register_type)
    query = request.GET.get('q', '').strip()
    if query:
        entries = entries.filter(Q(applicant_name__icontains=query) | Q(certificate_number__icontains=query)
                                 | Q(collected_by__icontains=query) | Q(hospital_clinic_or_institution__icontains=query))
    page = Paginator(entries, 50).get_page(request.GET.get('page'))
    return render(request, 'dashboard/licence_collection_register.html', {
        'form': form, 'entries': entries if request.GET.get('print') == '1' else page,
        'page_obj': page, 'print_mode': request.GET.get('print') == '1', 'editing_entry': entry,
        'can_manage_register': can_manage, 'search_query': query, 'record_query': record_query,
        'register_type': register_type, 'register_label': REGISTER_LABELS[register_type],
        'register_url': reverse('licence_collection_register', args=[register_type]),
    })


@login_required
def licence_collection_evidence(request, entry_id):
    if not is_nursing_council_staff(request.user):
        return HttpResponseForbidden('Nursing Council staff access is required.')
    entry = get_object_or_404(LicenceCollectionRegister, pk=entry_id)
    if not entry.collection_evidence:
        raise Http404
    try:
        response = FileResponse(entry.collection_evidence.open('rb'), as_attachment=True,
                                filename=entry.collection_evidence.name.rsplit('/', 1)[-1])
    except FileNotFoundError:
        raise Http404
    response['Cache-Control'] = 'private, no-store'
    return response
