import csv
import io
import json
from datetime import date, timedelta
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from .access import can_manage_regulatory_operations, is_system_admin
from .institution_lists import _scope
from .analytics_models import AnalyticsEvidence, AnalyticsSavedView, AnalyticsSnapshot, AnalyticsAlert, AnalyticsRelease, AnalyticsIdentityLink
from .analytics_forms import EvidenceForm, IdentityLinkForm
from .analytics_service import build, clean_filters, datasets, snapshot, suppressed_release, TABS
from .recorded_analytics import scoped_recorded_sets, filter_recorded_stage
from apps.workforce.models import AuditLog


def scoped(view):
    @login_required
    @never_cache
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        request.analytics_scope = _scope(request.user, request.GET.get('scope') or request.POST.get('scope'))
        try: return view(request, *args, **kwargs)
        except ValidationError as error: return JsonResponse({'error': '; '.join(error.messages)}, status=400)
    return wrapped


def body(request):
    try:
        value = json.loads(request.body or '{}')
        if not isinstance(value, dict): raise ValueError
        return value
    except (ValueError, UnicodeDecodeError): raise ValidationError('Expected a JSON object.') from None


def identifier(value):
    raw = str(value)
    if not raw.isdecimal() or len(raw) > 18 or int(raw) < 1: raise ValidationError('Invalid record identifier.')
    return int(raw)


def audit(user, action, obj, details=None):
    AuditLog.objects.create(actor=user, action=action, entity_type=type(obj).__name__, entity_id=str(obj.pk), new_values_json=details or {})


@scoped
@require_GET
def metrics(request):
    return JsonResponse(build(request.analytics_scope, request.GET))


@scoped
@require_http_methods(['GET', 'POST'])
def saved_views(request):
    scope = request.analytics_scope
    if request.method == 'POST':
        data = body(request)
        if data.get('delete'):
            obj = get_object_or_404(AnalyticsSavedView, pk=identifier(data['delete']), owner=request.user, scope=scope)
            audit(request.user, 'analytics_view_delete', obj); obj.delete()
        else:
            name = str(data.get('name', '')).strip()
            if not name or len(name) > 100: raise ValidationError('Name is required (up to 100 characters).')
            if not isinstance(data.get('filters', {}), dict): raise ValidationError('Invalid filters.')
            filters = clean_filters(data.get('filters', {})); tab = data.get('tab', 'overview')
            if any(key in data and not isinstance(data[key], bool) for key in ['scheduled', 'rolling_as_of']): raise ValidationError('Schedule options must be true or false.')
            if tab not in TABS: raise ValidationError('Unknown tab.')
            configuration = data.get('configuration', {})
            approved_series = {'cadres', 'provinces', 'activity_types', 'activity_trend', 'review_status', 'application_forms', 'applications', 'authority_types', 'expiry', 'receipt_linkage', 'quality_batches'}
            if not isinstance(configuration, dict) or configuration.get('chart_type', 'bar') not in {'bar', 'line'} or configuration.get('explore_key', 'cadres') not in approved_series:
                raise ValidationError('Unsupported saved chart configuration.')
            widgets = configuration.get('widgets', [])
            if not isinstance(widgets, list) or len(widgets) > 12 or any(not isinstance(w, dict) or w.get('series') not in approved_series or w.get('type') not in {'bar','line'} for w in widgets):
                raise ValidationError('Use up to 12 charts from approved datasets.')
            configuration = {**{k:configuration[k] for k in ['chart_type','explore_key'] if k in configuration}, 'widgets': [{'series':w['series'],'type':w['type']} for w in widgets]}
            metric = data.get('alert_metric', '')
            if metric not in {'', 'review_pending', 'pending_applications', 'overdue_renewals', 'pending_receipts'}: raise ValidationError('Unsupported alert metric.')
            threshold = data.get('alert_threshold')
            if metric and (not str(threshold).isdigit() or int(threshold) > 10000000): raise ValidationError('Alert threshold must be a nonnegative integer.')
            obj, _ = AnalyticsSavedView.objects.update_or_create(owner=request.user, scope=scope, name=name,
                defaults={'filters': filters, 'tab': tab, 'configuration': configuration, 'rolling_as_of': bool(data.get('rolling_as_of', True)), 'scheduled': bool(data.get('scheduled')), 'alert_metric': metric,
                          'alert_threshold': int(threshold) if metric else None})
            audit(request.user, 'analytics_view_save', obj, {'scope': scope, 'filters': filters})
    return JsonResponse({'views': list(AnalyticsSavedView.objects.filter(owner=request.user, scope=scope).order_by('name').values('id', 'name', 'filters', 'tab', 'configuration', 'scheduled', 'rolling_as_of', 'alert_metric', 'alert_threshold'))})


@scoped
@require_http_methods(['GET', 'POST'])
def snapshots(request):
    if request.method == 'POST':
        data = body(request)
        payload = build(request.analytics_scope, data.get('filters', {}))
        obj = snapshot(request.user, request.analytics_scope, str(data.get('name') or 'Analytics snapshot'), payload)
        audit(request.user, 'analytics_snapshot', obj, {'checksum': obj.checksum})
    return JsonResponse({'snapshots': list(AnalyticsSnapshot.objects.filter(owner=request.user, scope=request.analytics_scope).order_by('-created_at').values('id', 'name', 'checksum', 'created_at')[:50]),
                         'alerts': list(AnalyticsAlert.objects.filter(view__owner=request.user, view__scope=request.analytics_scope).order_by('-created_at').values('id', 'metric', 'observed', 'threshold', 'created_at')[:30])})


@scoped
@require_GET
def snapshot_detail(request, pk):
    obj = get_object_or_404(AnalyticsSnapshot, pk=pk, owner=request.user, scope=request.analytics_scope)
    return JsonResponse({'snapshot_id': obj.pk, 'checksum': obj.checksum, 'payload': obj.payload})


def safe_cell(value):
    if isinstance(value, (dict, list)): value = json.dumps(value, ensure_ascii=True)
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')): return "'" + value
    return value


def export_rows(payload):
    rows = [['Analytics version', payload['version']], ['Office', payload['scope']], ['Generated', payload['generated_at']],
            ['Filters', payload['filters']], ['Section', 'Label / field', 'Value']]
    for name, value in payload['metrics'].items(): rows.append(['metrics', name, value])
    for name, value in payload['definitions'].items(): rows.append(['definition', name, value])
    for warning in payload['warnings']: rows.append(['coverage', warning])
    recorded=payload.get('recorded_data',{})
    if recorded.get('selected_snapshot'): rows.append(['Lifecycle snapshot',recorded['selected_snapshot']])
    for note in recorded.get('notes',[]): rows.append(['Recorded-data interpretation',note])
    for row in recorded.get('catalog',[]): rows.append(['Recorded dataset inventory',row['label'],row['value'],row['note']])
    for name, series in recorded.get('layers',{}).items():
        rows.append(['Recorded layer',name,'Total',series['total']])
        for field, values in series.items():
            if isinstance(values,list):
                for row in values: rows.append([name,field,row.get('label',''),row.get('value')])
    for name, series in payload.items():
        if isinstance(series, list):
            for row in series:
                if isinstance(row, dict): rows.append([name, row.get('label', row.get('province', '')), row])
    return [[safe_cell(value) for value in row] for row in rows]


@scoped
@require_GET
def export(request, output):
    if request.GET.get('snapshot'):
        obj = get_object_or_404(AnalyticsSnapshot, pk=identifier(request.GET['snapshot']), owner=request.user, scope=request.analytics_scope)
        payload = obj.payload; checksum = obj.checksum
    else:
        payload = build(request.analytics_scope, request.GET); checksum = 'live-unsaved'
    rows = export_rows(payload); rows.insert(3, ['Snapshot SHA256', checksum])
    if output == 'csv':
        buffer = io.StringIO(newline=''); csv.writer(buffer).writerows(rows)
        response = HttpResponse('\ufeff' + buffer.getvalue(), content_type='text/csv; charset=utf-8')
    elif output == 'xlsx':
        from openpyxl import Workbook
        workbook = Workbook(); sheet = workbook.active; sheet.title = 'Analytics'
        for row in rows: sheet.append(row)
        sheet.freeze_panes = 'A6'; sheet.column_dimensions['A'].width = 28; sheet.column_dimensions['B'].width = 40; sheet.column_dimensions['C'].width = 85
        buffer = io.BytesIO(); workbook.save(buffer)
        response = HttpResponse(buffer.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    elif output == 'pdf':
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        from xml.sax.saxutils import escape
        buffer = io.BytesIO(); styles = getSampleStyleSheet(); story = [Paragraph('Regulatory Analytics', styles['Title'])]
        for row in rows:
            story += [Paragraph(escape(' | '.join(str(v) for v in row)).replace('\n', '<br/>'), styles['BodyText']), Spacer(1, 5)]
        SimpleDocTemplate(buffer).build(story)
        response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    else: raise Http404
    response['Content-Disposition'] = f'attachment; filename="{request.analytics_scope}-analytics.{output}"'
    AuditLog.objects.create(actor=request.user, action='analytics_export', entity_type='Analytics', entity_id=request.analytics_scope,
                            new_values_json={'format': output, 'filters': payload['filters'], 'checksum': checksum})
    return response


@scoped
@require_GET
def drill(request):
    filters = clean_filters(request.GET)
    records, sources, applications, receipts, evidence, _ = datasets(request.analytics_scope, filters)
    kind = request.GET.get('dataset', 'sources')
    choices = {'sources': sources, 'activity': records, 'applications': applications, 'receipts': receipts, 'evidence': evidence}
    facts,archives,screening,index,_,_=scoped_recorded_sets(request.analytics_scope,filters,records,sources)
    choices['archive']=archives
    if request.analytics_scope=='nursing': choices.update(lifecycle=facts,screening=screening,index=index)
    if kind not in choices: raise Http404
    qs = choices[kind]
    layer_name={'activity':'operational','sources':'review','lifecycle':'lifecycle','archive':'archive','screening':'screening'}.get(kind)
    if layer_name: qs=filter_recorded_stage(qs,layer_name,filters)
    dimension = request.GET.get('dimension', ''); value = request.GET.get('value', '')
    allowed = {'sources': {'status', 'category' if request.analytics_scope == 'medical' else 'cadre'},
               'activity': {'category', 'province', 'record_type', 'record_year'}, 'applications': {'status', 'form_code'},
               'receipts': {'status', 'payer_match_confidence'}, 'evidence': {'kind', 'province', 'cadre'},
               'lifecycle':{'cycle_year','lifecycle_stage','sex','cadre','province','institution','facility','record_quality'},
               'archive':{'archive_status','archive_reason','province','cadre'},'screening':{'review_status','province','institution'},'index':{'identity_confidence','latest_province'}}
    if dimension:
        if dimension not in allowed[kind]: raise ValidationError('Unsupported drill-through dimension.')
        if dimension in {'record_year','cycle_year'}:
            if not value: qs=qs.filter(**{dimension+'__isnull':True})
            elif len(value)!=4 or not value.isdigit(): raise ValidationError('Invalid recorded year.')
            else: qs=qs.filter(**{dimension:int(value)})
        else: qs = qs.filter(**{dimension: value})
    condition = request.GET.get('condition', '')
    if condition:
        if kind != 'evidence' or condition not in {'current_authority', 'practising'}: raise ValidationError('Unsupported evidence condition.')
        from django.db.models import Q
        as_of = date.fromisoformat(filters['as_of'])
        current = evidence.filter(kind='authority', effective_date__lte=as_of, end_date__gte=as_of, authority_status__in=['current', 'restricted'])
        if condition == 'current_authority': qs = qs.filter(pk__in=current.values('pk'))
        else:
            links = {(e.subject_model, e.subject_id):str(e.canonical_key) for e in AnalyticsIdentityLink.objects.filter(scope=request.analytics_scope, withdrawn_at__isnull=True)}
            key = lambda e: links.get((e.subject_model, e.subject_id), (e.subject_model, e.subject_id))
            active = {key(e) for e in current}
            postings = qs.filter(kind='posting', effective_date__lte=as_of, confirmed_on__gte=as_of-timedelta(days=365)).filter(Q(end_date__isnull=True) | Q(end_date__gte=as_of))
            qs = qs.filter(pk__in=[e.pk for e in postings if key(e) in active])
    page = Paginator(qs.order_by('-pk'), 30).get_page(request.GET.get('page'))
    rows = []
    for obj in page:
        name = getattr(obj, 'full_name', None) or getattr(obj, 'representative_name', None) or getattr(obj, 'source_label', None) or getattr(obj, 'reference', None) or getattr(obj, 'receipt_number', None) or f'Record {obj.pk}'
        row = {'id': obj.pk, 'label': name, 'status': getattr(obj, 'status', getattr(obj, 'record_type', getattr(obj, 'lifecycle_stage', getattr(obj, 'archive_status', getattr(obj, 'review_status', getattr(obj, 'kind', '')))))), 'url': ''}
        if kind == 'sources' and request.analytics_scope == 'medical': row['url'] = reverse('medical_import_review_detail', args=[obj.pk])
        if kind == 'applications': row['url'] = reverse('application_detail', args=[obj.pk])
        rows.append(row)
    params = request.GET.copy(); params.pop('page', None)
    return render(request, 'dashboard/analytics_drill.html', {'rows': rows, 'page': page, 'filters': filters, 'scope': request.analytics_scope, 'dataset': kind, 'query': params.urlencode()})


@scoped
@require_http_methods(['GET', 'POST'])
def capture(request):
    if not can_manage_regulatory_operations(request.user): raise PermissionDenied
    form = EvidenceForm(request.analytics_scope, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False); obj.scope = request.analytics_scope; obj.verified_by = request.user
            obj.full_clean(); obj.save(); audit(request.user, 'analytics_evidence', obj, {'kind': obj.kind, 'reference': obj.reference, 'scope': obj.scope})
        return redirect(request.path + '?scope=' + request.analytics_scope + '&saved=1')
    rows = AnalyticsEvidence.objects.filter(scope=request.analytics_scope).order_by('-created_at')[:50]
    return render(request, 'dashboard/analytics_capture.html', {'form': form, 'scope': request.analytics_scope, 'rows': rows})


@scoped
@require_http_methods(['GET', 'POST'])
def identities(request):
    if not can_manage_regulatory_operations(request.user): raise PermissionDenied
    if request.method == 'POST' and request.POST.get('withdraw'):
        reason = request.POST.get('reason', '').strip()
        if not reason: raise ValidationError('A correction reason is required.')
        with transaction.atomic():
            obj = get_object_or_404(AnalyticsIdentityLink.objects.select_for_update(), pk=identifier(request.POST['withdraw']), scope=request.analytics_scope, withdrawn_at__isnull=True)
            obj.withdrawn_at = timezone.now(); obj.withdrawal_reason = reason[:255]; obj.save()
            audit(request.user, 'analytics_identity_withdraw', obj, {'reason': reason[:255]})
        return redirect(request.path + '?scope=' + request.analytics_scope)
    form = IdentityLinkForm(request.analytics_scope, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False); obj.scope = request.analytics_scope; obj.verified_by = request.user; obj.full_clean(); obj.save()
        audit(request.user, 'analytics_identity_link', obj, {'reference': obj.proof_reference})
        return redirect(request.path + '?scope=' + request.analytics_scope)
    return render(request, 'dashboard/analytics_identities.html', {'form': form, 'scope': request.analytics_scope,
                   'rows': AnalyticsIdentityLink.objects.filter(scope=request.analytics_scope).order_by('-created_at')[:100]})


@scoped
@require_POST
def withdraw(request, pk):
    if not can_manage_regulatory_operations(request.user): raise PermissionDenied
    reason = request.POST.get('reason', '').strip()
    if not reason: raise ValidationError('A withdrawal/correction reason is required.')
    with transaction.atomic():
        obj = get_object_or_404(AnalyticsEvidence.objects.select_for_update(), pk=pk, scope=request.analytics_scope, withdrawn_at__isnull=True)
        obj.withdrawn_at = timezone.now(); obj.withdrawn_by = request.user; obj.withdrawal_reason = reason[:255]; obj.save()
        audit(request.user, 'analytics_evidence_withdraw', obj, {'reason': reason[:255]})
    return redirect('analytics_capture')


@scoped
@require_POST
def release(request, pk):
    if not is_system_admin(request.user): raise PermissionDenied
    obj = get_object_or_404(AnalyticsSnapshot, pk=pk, owner=request.user, scope=request.analytics_scope)
    reference = request.POST.get('reference', '').strip(); minimum = request.POST.get('minimum', '5')
    if not reference or len(reference) > 255 or not minimum.isdigit() or not 5 <= int(minimum) <= 100:
        raise ValidationError('Approval reference and disclosure threshold from 5 to 100 are required.')
    if any(obj.payload['filters'].get(key) for key in ['province', 'cadre', 'facility', 'institution', 'authority_type']): raise ValidationError('Only office-wide snapshots can be considered for release.')
    public_payload = suppressed_release(obj.payload, int(minimum))
    released = AnalyticsRelease.objects.create(snapshot=obj, approved_by=request.user, approval_reference=reference, minimum_cell=int(minimum), payload=public_payload)
    audit(request.user, 'analytics_release_prepare', released, {'reference': reference, 'snapshot_checksum': obj.checksum})
    response = JsonResponse(public_payload)
    response['Content-Disposition'] = 'attachment; filename="approved-aggregate-release.json"'
    return response
