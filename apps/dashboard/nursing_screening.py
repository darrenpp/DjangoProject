"""Staff UI for the Nursing Council screening register and controlled intake."""
from collections import Counter
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import uuid

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET
from openpyxl import Workbook

from apps.dashboard.access import can_manage_regulatory_operations, is_nursing_council_staff
from apps.workforce.collection_storage import CollectionEvidenceStorage
from apps.workforce.models import (
    Application, AuditLog, DataImportBatch, NursingImportReviewRow, NursingProfessional,
    NursingScreeningCase, NursingScreeningDocument, NursingScreeningPayment,
)
from apps.workforce.services.nursing_screening import (
    FIELDS, MAX_BYTES, SOURCE_KIND, accept_case, audit, case_key, core_issues, matching_candidates,
    merge_payment, payment_issues, provisional_key, receipt_key, stage_workbook, verify_payment,
)


def denied(request, *, write=False):
    if not is_nursing_council_staff(request.user):
        return HttpResponseForbidden('Nursing Council staff access is required.')
    if write and not can_manage_regulatory_operations(request.user):
        return HttpResponseForbidden('Your account has view-only access to screening records.')
    return None


def dress(form):
    for field in form.fields.values():
        field.widget.attrs.setdefault('class', 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-control')
        if isinstance(field, forms.DateField):
            field.widget = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'})


class UploadForm(forms.Form):
    workbook = forms.FileField(label='Screening workbook (.xlsx)')
    cycle_date = forms.DateField(label='Screening batch / reporting date', initial=timezone.localdate)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        dress(self)

    def clean_workbook(self):
        value = self.cleaned_data['workbook']
        if Path(value.name).suffix.lower() != '.xlsx' or value.size > MAX_BYTES:
            raise forms.ValidationError('Use an .xlsx workbook no larger than 15 MB.')
        return value


class CaseForm(forms.ModelForm):
    version = forms.CharField(widget=forms.HiddenInput, required=False)
    nc2 = forms.ChoiceField(choices=[('', 'Not recorded'), ('Yes', 'Yes'), ('No', 'No'), ('Pending', 'Pending')], required=False)
    nc6 = forms.ChoiceField(choices=[('', 'Not recorded'), ('Yes', 'Yes'), ('No', 'No'), ('Pending', 'Pending')], required=False)
    provisional = forms.ChoiceField(label='Provisional certificate copy', choices=[('', 'Not recorded'), ('Yes', 'Yes'), ('No', 'No'), ('Pending', 'Pending')], required=False)
    supervisor = forms.ChoiceField(label='Supervisor letter', choices=[('', 'Not recorded'), ('Yes', 'Yes'), ('No', 'No'), ('Pending', 'Pending')], required=False)

    class Meta:
        model = NursingScreeningCase
        fields = ['cycle_date', 'full_name', 'provisional_number', 'country', 'date_of_birth', 'sex', 'mobile', 'email',
                  'residential_address', 'province', 'employer_address', 'institution', 'qualification', 'graduation_year',
                  'screening_comment', 'on_approved_list', 'recorded_total', 'review_status', 'review_notes', 'follow_up_date']
        labels = {'on_approved_list': 'On source approved list (not a licence decision)', 'recorded_total': 'Combined source payment (PGK)'}
        widgets = {k: forms.Textarea(attrs={'rows': 2}) for k in ['residential_address', 'employer_address', 'screening_comment', 'review_notes']}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['review_status'].choices = NursingScreeningCase.REVIEW_STATES[:3]
        self.fields['sex'].widget = forms.Select(choices=[('', 'Not recorded'), ('Female', 'Female'), ('Male', 'Male'), ('Other', 'Other'), ('Unknown', 'Unknown')])
        for field in ['nc2', 'nc6', 'provisional', 'supervisor']:
            self.fields[field].initial = self.instance.checklist.get(field, '')
        if self.instance.pk:
            self.fields['version'].initial = self.instance.updated_at.isoformat()
            self.fields['cycle_date'].disabled = True
        dress(self)

    def clean(self):
        data = super().clean()
        if data.get('recorded_total') is not None and data['recorded_total'] < 0:
            self.add_error('recorded_total', 'Amount cannot be negative.')
        if self.instance.pk and data.get('version') != self.instance.updated_at.isoformat():
            raise forms.ValidationError('This case changed while you were editing. Reload it before saving.')
        if data.get('review_status') == 'ready' and not data.get('review_notes', '').strip():
            self.add_error('review_notes', 'Record the review findings before marking ready.')
        if data.get('graduation_year') and not 1950 <= data['graduation_year'] <= data.get('cycle_date', timezone.localdate()).year:
            self.add_error('graduation_year', 'Enter a graduation year no later than the reporting year.')
        return data


class AcceptForm(forms.Form):
    professional = forms.ModelChoiceField(queryset=NursingProfessional.objects.none(), required=False, label='Existing applicant profile')
    application = forms.ModelChoiceField(queryset=Application.objects.none(), required=False, label='Existing NC2 application (if any)')
    notes = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), label='Identity and acceptance review notes')
    confirm = forms.BooleanField(label='I have checked the applicant identity and source evidence. This links a pending application and does not issue a licence.')

    def __init__(self, *args, candidates, **kwargs):
        super().__init__(*args, **kwargs)
        ids = [v['professional'].pk for v in candidates]
        self.fields['professional'].queryset = NursingProfessional.objects.filter(pk__in=ids)
        self.fields['professional'].empty_label = 'Create a new inactive applicant profile (only if no existing matches)'
        self.fields['application'].queryset = Application.objects.filter(form_code='NC2', content_type__model='nursingprofessional', object_id__in=ids)
        dress(self)


class EvidenceForm(forms.ModelForm):
    class Meta:
        model = NursingScreeningDocument
        fields = ['kind', 'file', 'notes']
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        dress(self)

    def clean_file(self):
        value = self.cleaned_data['file']
        if value.size > 10 * 1024 * 1024:
            raise forms.ValidationError('Evidence must be 10 MB or smaller.')
        return value


class PaymentForm(forms.ModelForm):
    class Meta:
        model = NursingScreeningPayment
        fields = ['kind', 'reference', 'payment_date', 'amount', 'notes', 'evidence']
        widgets = {'notes': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, case, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['evidence'].queryset = case.documents.filter(kind='receipt')
        dress(self)

    def clean_amount(self):
        value = self.cleaned_data['amount']
        if value is not None and value <= 0:
            raise forms.ValidationError('Enter the positive amount shown on this physical receipt.')
        return value

    def clean_payment_date(self):
        value = self.cleaned_data['payment_date']
        if value and value > timezone.localdate():
            raise forms.ValidationError('Receipt date cannot be in the future.')
        return value


def filtered_cases(params):
    qs = NursingScreeningCase.objects.exclude(review_status='duplicate')
    for param, field in [('batch', 'import_rows__batch_id'), ('status', 'review_status'), ('province', 'province'),
                         ('institution', 'institution'), ('sex', 'sex')]:
        value = params.get(param, '').strip()
        if value and (param != 'batch' or value.isdigit()):
            qs = qs.filter(**{field: value})
    if params.get('approved') in ('yes', 'no', 'unknown'):
        qs = qs.filter(on_approved_list={'yes': True, 'no': False, 'unknown': None}[params['approved']])
    if params.get('year', '').isdigit():
        year = int(params['year'])
        qs = qs.filter(cycle_date__year=year) if 1900 <= year <= 2100 else qs.none()
    if params.get('q', '').strip():
        q = params['q'].strip()
        qs = qs.filter(Q(full_name__icontains=q) | Q(provisional_number__icontains=q) | Q(screening_comment__icontains=q))
    if params.get('quality') == 'follow_up':
        qs = qs.exclude(screening_comment__iexact='Full license recommended')
    elif params.get('quality') == 'core':
        qs = qs.exclude(issues=[])
    # A batch can contain repeated source rows for the same case.
    return NursingScreeningCase.objects.filter(pk__in=qs.values('pk')).select_related('application', 'source_batch')


@login_required
@require_GET
def screening_register(request):
    if (response := denied(request)) is not None:
        return response
    cases = filtered_cases(request.GET)
    stats = cases.aggregate(total=Count('pk'), approved=Count('pk', filter=Q(on_approved_list=True)),
        not_approved=Count('pk', filter=Q(on_approved_list=False)),
        follow_up=Count('pk', filter=~Q(screening_comment__iexact='Full license recommended')),
        core=Count('pk', filter=~Q(issues=[])), accepted=Count('pk', filter=Q(application__isnull=False)),
        recorded=Sum('recorded_total'))
    payments = NursingScreeningPayment.objects.filter(case__in=cases, superseded_by__isnull=True)
    stats['verified'] = payments.filter(receipt__status='completed').aggregate(n=Sum('receipt__amount'))['n'] or Decimal('0')
    stats['unallocated'] = payments.filter(amount__isnull=True).count()
    stats['missing_reference'] = payments.filter(reference_key='').count()
    stats['invalid_date'] = payments.filter(payment_date__isnull=True).count()
    repeated = NursingScreeningPayment.objects.filter(superseded_by__isnull=True).exclude(case__review_status='duplicate').exclude(reference_key='').values('reference_key').annotate(n=Count('pk')).filter(n__gt=1).values('reference_key')
    stats['duplicate_references'] = payments.filter(reference_key__in=repeated).count()
    stats['recorded'] = stats['recorded'] or Decimal('0')
    if request.GET.get('export') == 'xlsx':
        return export_register(cases)
    groups = []
    for field, label in [('province', 'Residential province'), ('institution', 'Training institution'), ('sex', 'Sex'), ('graduation_year', 'Graduation year')]:
        values = list(cases.values(field).annotate(total=Count('pk')).order_by('-total', field)[:8])
        maximum = max((v['total'] for v in values), default=1)
        groups.append({'title': label, 'rows': [{'label': v[field] or 'Not recorded', 'total': v['total'], 'width': round(v['total']/maximum*100)} for v in values]})
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'dashboard/nursing_screening_register.html', {
        'cases': Paginator(cases, 25).get_page(request.GET.get('page')), 'stats': stats, 'groups': groups,
        'batches': DataImportBatch.objects.filter(source_kind=SOURCE_KIND)[:100], 'filters': request.GET,
        'states': NursingScreeningCase.REVIEW_STATES[:4], 'page_query': params.urlencode(),
        'provinces': NursingScreeningCase.objects.exclude(province='').values_list('province', flat=True).distinct().order_by('province'),
        'can_manage': can_manage_regulatory_operations(request.user),
    })


def export_register(cases):
    wb = Workbook()
    sheet = wb.active
    sheet.title = 'Screening register'
    headers = ['Case', 'Reporting date', 'Name', 'Provisional number', 'Institution', 'Qualification', 'Graduation year',
               'Province', 'Sex', 'Source approved list', 'Screening comment', 'Review status', 'Recorded PGK', 'Application ID']
    sheet.append(headers)
    for case in cases:
        values = [case.label, case.cycle_date, case.full_name, case.provisional_number, case.institution, case.qualification,
                  case.graduation_year, case.province, case.sex, 'Not recorded' if case.on_approved_list is None else 'Yes' if case.on_approved_list else 'No',
                  case.screening_comment, case.get_review_status_display(), case.recorded_total, case.application_id]
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'  # Treat source text as text, including leading =, + or @.
    sheet.freeze_panes = 'C2'
    sheet.auto_filter.ref = sheet.dimensions
    from openpyxl.styles import Font, PatternFill
    for cell in sheet[1]:
        cell.font = Font(color='FFFFFF', bold=True)
        cell.fill = PatternFill('solid', fgColor='12304A')
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = 25
    stream = BytesIO()
    wb.save(stream)
    return HttpResponse(stream.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': 'attachment; filename="Nursing_Full_Licence_Screening.xlsx"'})


@login_required
def screening_upload(request):
    if (response := denied(request, write=True)) is not None:
        return response
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        try:
            uploaded = form.cleaned_data['workbook']
            batch, created = stage_workbook(uploaded.read(), uploaded.name, cycle_date=form.cleaned_data['cycle_date'], actor=request.user)
            messages.success(request, 'Workbook staged for review. No licences or verified payments were created.' if created else 'This workbook is already staged; showing its existing batch.')
            return redirect('nursing_screening_batch', batch_id=batch.pk)
        except (ValueError, IntegrityError) as exc:
            form.add_error(None, str(exc) if isinstance(exc, ValueError) else 'This upload conflicts with an existing import. Reload the register and review that batch.')
    return render(request, 'dashboard/nursing_screening_form.html', {'form': form, 'title': 'Import full licence screening workbook',
        'description': 'Upload the September screening workbook or the generated dashboard. Import creates a review batch, preserves original rows and flags changed re-uploads. Choose the reporting date for this batch.', 'submit_label': 'Upload and preview review batch'})


@login_required
def screening_batch(request, batch_id):
    if (response := denied(request)) is not None:
        return response
    batch = get_object_or_404(DataImportBatch, pk=batch_id, source_kind=SOURCE_KIND)
    rows = batch.nursing_review_rows.select_related('screening_case').order_by('source_row')
    return render(request, 'dashboard/nursing_screening_batch.html', {'batch': batch,
        'rows': Paginator(rows, 50).get_page(request.GET.get('page')), 'can_manage': can_manage_regulatory_operations(request.user)})


@login_required
@require_GET
def screening_source(request, batch_id):
    if (response := denied(request)) is not None:
        return response
    batch = get_object_or_404(DataImportBatch, pk=batch_id, source_kind=SOURCE_KIND)
    path = Path(batch.source_file_path).resolve()
    root = Path(CollectionEvidenceStorage().location).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise Http404
    return FileResponse(path.open('rb'), as_attachment=True, filename=batch.source_file_name)


@login_required
def screening_edit(request, case_id=None):
    if (response := denied(request, write=True)) is not None:
        return response
    with transaction.atomic():
        case = get_object_or_404(NursingScreeningCase.objects.select_for_update(), pk=case_id) if case_id else NursingScreeningCase()
        if case.application_id or case.review_status == 'duplicate':
            messages.error(request, 'This case is already linked or excluded. Use the application workflow to update an accepted record.')
            return redirect('nursing_screening_detail', case_id=case.pk)
        before = {f: getattr(case, f) for f in FIELDS} if case.pk else {}
        form = CaseForm(request.POST or None, instance=case)
        if request.method == 'POST' and form.is_valid():
            item = form.save(commit=False)
            item.checklist = {f: form.cleaned_data.get(f, '') for f in ['nc2', 'nc6', 'provisional', 'supervisor']}
            item.provisional_key = provisional_key(item.provisional_number)
            item.issues = core_issues(item)
            if item.review_status == 'ready' and item.issues:
                form.add_error(None, 'Resolve the core-data issues before marking ready: ' + ' '.join(item.issues))
            else:
                if not item.pk:
                    item.case_key = case_key(form.cleaned_data, item.cycle_date)
                    item.created_by = request.user
                    if NursingScreeningCase.objects.filter(case_key=item.case_key).exists():
                        form.add_error(None, 'This applicant already has a screening case in this reporting month.')
                if not form.errors:
                    item.reviewed_by = request.user
                    item.reviewed_at = timezone.now()
                    item.save()
                    audit('SCREENING_CASE_EDITED' if case_id else 'SCREENING_CASE_CREATED', item, request.user,
                          old=before, new={f: getattr(item, f) for f in FIELDS} | {'review_status': item.review_status, 'review_notes': item.review_notes})
                    messages.success(request, 'Screening record saved.')
                    return redirect('nursing_screening_detail', case_id=item.pk)
    return render(request, 'dashboard/nursing_screening_form.html', {'form': form, 'title': 'Edit screening record' if case_id else 'New screening application',
        'description': 'Capture the application and source checklist. Source approved-list membership and checklist Yes values do not confirm a licence decision or document verification.', 'submit_label': 'Save screening record'})


@login_required
def screening_detail(request, case_id):
    if (response := denied(request, write=request.method == 'POST')) is not None:
        return response
    case = get_object_or_404(NursingScreeningCase.objects.select_related('application', 'source_batch'), pk=case_id)
    candidates = matching_candidates(case)
    accept_form = AcceptForm(request.POST if request.POST.get('action') == 'accept' else None, candidates=candidates)
    evidence_form = EvidenceForm(request.POST if request.POST.get('action') == 'evidence' else None, request.FILES or None)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'accept' and accept_form.is_valid():
                app = accept_case(case.pk, actor=request.user, professional=accept_form.cleaned_data['professional'],
                    existing_application=accept_form.cleaned_data['application'], notes=accept_form.cleaned_data['notes'], confirm=accept_form.cleaned_data['confirm'])
                messages.success(request, f'Linked to NC2 application #{app.pk}. Licence approval and issuance remain separate.')
                return redirect('nursing_screening_detail', case_id=case.pk)
            if action == 'evidence' and evidence_form.is_valid():
                item = evidence_form.save(commit=False)
                item.case, item.uploaded_by = case, request.user
                item.save()
                audit('SCREENING_EVIDENCE_ADDED', case, request.user, new={'document_id': item.pk, 'kind': item.kind})
                messages.success(request, 'Evidence attached to this screening application.')
                return redirect('nursing_screening_detail', case_id=case.pk)
            if action == 'resolve_source':
                row = get_object_or_404(case.import_rows, pk=request.POST.get('row_id'))
                notes = request.POST.get('notes', '').strip()
                if not notes:
                    raise ValueError('Explain how the changed source was reviewed and which corrections were retained.')
                row.status = 'cleared'
                row.review_reason = 'Source discrepancy reviewed: ' + notes
                row.save(update_fields=['status', 'review_reason'])
                audit('SCREENING_SOURCE_REVIEWED', case, request.user, new={'review_row': row.pk, 'notes': notes})
                messages.success(request, 'Source review recorded. Source values have been retained for audit.')
                return redirect('nursing_screening_detail', case_id=case.pk)
            if action == 'duplicate':
                with transaction.atomic():
                    case = NursingScreeningCase.objects.select_for_update().get(pk=case.pk)
                    target = get_object_or_404(NursingScreeningCase, pk=request.POST.get('duplicate_of'))
                    notes = request.POST.get('notes', '').strip()
                    if case.application_id or case.pk == target.pk or target.review_status == 'duplicate' or not notes:
                        raise ValueError('Choose an active retained case and record the reason. Linked applications cannot be excluded here.')
                    case.duplicate_of = target
                    case.review_status = 'duplicate'
                    case.review_notes = notes
                    case.save()
                    case.import_rows.update(status='duplicate_skipped')
                    audit('SCREENING_DUPLICATE_EXCLUDED', case, request.user, new={'retained_case': target.pk, 'notes': notes})
                return redirect('nursing_screening_detail', case_id=case.pk)
        except (ValueError, IntegrityError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else 'An existing record conflicts with this change; review it before retrying.')
    payments = list(case.payments.select_related('receipt', 'superseded_by'))
    for payment in payments:
        payment.review_issues = payment_issues(payment)
    alternatives = NursingScreeningCase.objects.filter(provisional_key=case.provisional_key).exclude(pk=case.pk).exclude(review_status='duplicate') if case.provisional_key else NursingScreeningCase.objects.none()
    return render(request, 'dashboard/nursing_screening_detail.html', {
        'case': case, 'payments': payments, 'candidates': candidates, 'accept_form': accept_form, 'evidence_form': evidence_form,
        'documents': case.documents.all(), 'source_rows': case.import_rows.select_related('batch'), 'alternatives': alternatives,
        'history': AuditLog.objects.filter(entity_type='NursingScreeningCase', entity_id=str(case.pk))[:30],
        'can_manage': can_manage_regulatory_operations(request.user),
    })


@login_required
def screening_payment(request, case_id, payment_id=None):
    if (response := denied(request, write=True)) is not None:
        return response
    case = get_object_or_404(NursingScreeningCase, pk=case_id)
    payment = get_object_or_404(case.payments, pk=payment_id) if payment_id else NursingScreeningPayment(case=case)
    if payment.receipt_id or payment.superseded_by_id or case.review_status == 'duplicate':
        messages.error(request, 'Verified or merged payments are retained as audit records and cannot be edited here.')
        return redirect('nursing_screening_detail', case_id=case.pk)
    form = PaymentForm(request.POST or None, instance=payment, case=case)
    if request.method == 'POST':
        try:
            if request.POST.get('action') == 'merge':
                if not payment.pk or not request.POST.get('target', '').isdigit():
                    raise ValueError('Select a retained payment reference.')
                merge_payment(payment.pk, int(request.POST['target']), actor=request.user, notes=request.POST.get('merge_notes', ''))
                messages.success(request, 'References reconciled. Enter the actual combined amount and date on the retained row.')
                return redirect('nursing_screening_detail', case_id=case.pk)
            if form.is_valid():
                with transaction.atomic():
                    if payment.pk:
                        locked = NursingScreeningPayment.objects.select_for_update().get(pk=payment.pk)
                        if locked.receipt_id or locked.superseded_by_id:
                            raise ValueError('This payment was verified or merged by another officer. Reload the case.')
                    item = form.save(commit=False)
                    item.reference_key = receipt_key(item.reference)
                    item.save()
                    audit('SCREENING_PAYMENT_EDITED', item, request.user, new={'reference': item.reference, 'amount': item.amount, 'notes': item.notes})
                    if request.POST.get('action') == 'verify':
                        verify_payment(item.pk, actor=request.user, confirm=request.POST.get('confirm') == 'on')
                messages.success(request, 'Receipt verified and linked to the application.' if request.POST.get('action') == 'verify' else 'Payment evidence saved for review.')
                return redirect('nursing_screening_detail', case_id=case.pk)
        except (ValueError, IntegrityError) as exc:
            form.add_error(None, str(exc) if isinstance(exc, ValueError) else 'The receipt number is already in use. Reconcile the existing receipt.')
    return render(request, 'dashboard/nursing_screening_payment.html', {'form': form, 'case': case, 'payment': payment,
        'merge_targets': case.payments.filter(receipt__isnull=True, superseded_by__isnull=True).exclude(pk=payment.pk),
        'issues': payment_issues(payment) if payment.pk else []})


@login_required
@require_GET
def screening_evidence(request, document_id):
    if (response := denied(request)) is not None:
        return response
    document = get_object_or_404(NursingScreeningDocument, pk=document_id)
    return FileResponse(document.file.open('rb'), as_attachment=True, filename=Path(document.file.name).name)
