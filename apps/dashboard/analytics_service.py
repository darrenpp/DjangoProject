"""Versioned metric definitions and scoped, aggregate-only analytics."""
import hashlib
import json
import math
from collections.abc import Mapping
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from .analytics_models import AnalyticsEvidence, AnalyticsSnapshot, AnalyticsIdentityLink
from .reports import _registry_models_for_office, _report_activity_queryset
from .scoped_kpis import _application_queryset
from .review_queries import receipts_for_scope
from apps.workforce.models import MedicalImportReviewRow, NursingImportReviewRow, ApplicationStatusHistory, MedicalCaseEvent

VERSION = 'analytics-1.1'
TABS = ['all_data', 'overview', 'licensing', 'renewals', 'workflow', 'geography', 'education', 'payments', 'quality', 'reports', 'planning', 'explore']
FILTERS = ['year', 'province', 'cadre', 'as_of', 'facility', 'institution', 'authority_type', 'lifecycle_snapshot', 'recorded_layer', 'recorded_stage']
DEFINITIONS = {
 'source_rows': 'Source observations; repeated people and historical records may occur.',
 'registry_entries': 'Registry entries across model categories, not independently resolved unique people.',
 'current_authorities': 'Distinct people with recorded authority evidence effective and not expired at the reference date, status current or restricted.',
 'practising_people': 'Distinct people with dated employment evidence, confirmed within 365 days, plus current recorded authority evidence. Not total national headcount.',
 'pending_applications': 'Applications submitted in the selected year and still pending today; not historical pending stock.',
 'review_pending': 'Selected source observations currently awaiting review; review does not approve a licence.',
 'activity_rows': 'Historical imported activity rows; never interpreted as distinct people.',
 'renewal_rate': 'Eligible authorities due in the selected cohort with an approved linked replacement by the due date / eligible authorities due. Distinct authority cycles, not people.',
 'workflow': 'Current queue age uses today. Decision duration uses recorded decision events. Both exclude future submissions.',
 'payments': 'Completed receipt amounts are operational receipt evidence, not audited net revenue. Refunds/reversals are not inferred.',
 'geography': 'Population rate uses verified practice evidence and the latest recorded denominator no later than reference date. Different reference years are disclosed.',
}


def clean_filters(data):
    if not isinstance(data, Mapping): raise ValidationError('Filters must be an object.')
    values = {k: str(data.get(k, '')).strip() for k in FILTERS}
    values['lifecycle_snapshot'] = values['lifecycle_snapshot'] or 'latest'
    if values['recorded_layer'] not in {'','operational','lifecycle','archive','review','screening'} or len(values['recorded_stage'])>120: raise ValidationError('Invalid recorded dataset selection.')
    if values['lifecycle_snapshot'] not in {'latest','all'} and (not values['lifecycle_snapshot'].isdigit() or len(values['lifecycle_snapshot'])>18): raise ValidationError('Invalid lifecycle snapshot.')
    if values['year'] and (len(values['year']) != 4 or not values['year'].isdigit() or not 1900 <= int(values['year']) <= timezone.localdate().year + 1):
        raise ValidationError('Year must be a four-digit reporting year.')
    try:
        as_of = date.fromisoformat(values['as_of']) if values['as_of'] else timezone.localdate()
    except ValueError:
        raise ValidationError('Reference date must use YYYY-MM-DD.') from None
    if as_of > timezone.localdate():
        raise ValidationError('Use Planning for future dates; observed dashboards cannot use a future reference date.')
    values['as_of'] = as_of.isoformat()
    for k in ['province', 'cadre']:
        if len(values[k]) > 150: raise ValidationError('Filter value too long.')
    for key in ['facility', 'institution']:
        if values[key] and (len(values[key]) > 18 or not values[key].isdigit() or int(values[key]) < 1): raise ValidationError('Invalid facility or institution ID.')
    if len(values['authority_type']) > 60: raise ValidationError('Authority type filter too long.')
    return values


def grouped(qs, field):
    return [{'label': row[field] or 'Unknown / not captured', 'filter_value': row[field] if row[field] is not None else '', 'value': row['n']}
            for row in qs.order_by().values(field).annotate(n=Count('pk')).order_by('-n', field)]


def bars(counter):
    return [{'label': str(label or 'Unknown / not captured'), 'value': value} for label, value in sorted(counter.items(), key=lambda p: (-p[1], str(p[0])))]


def reviews(scope):
    if scope == 'medical':
        return MedicalImportReviewRow.objects.filter(batch__status='completed', batch__source_kind__startswith='medical')
    return NursingImportReviewRow.objects.filter(batch__status='completed', batch__source_kind__startswith='nursing_').exclude(
        imported_record__batch__source_kind__startswith='medical').exclude(imported_record__target_model__in=['medicaldoctor', 'communityhealthworker', 'other'])


def datasets(scope, filters):
    """A dimension is either applied or explicitly disables an incompatible dataset."""
    year, province, cadre = filters['year'], filters['province'], filters['cadre']
    records = _report_activity_queryset(scope)
    if scope == 'medical':
        from apps.workforce.models import PracticingLicenseRecord
        records = PracticingLicenseRecord.objects.filter(Q(target_model__in=['medicaldoctor', 'communityhealthworker']) | Q(target_model='other', batch__source_kind__startswith='medical')).exclude(batch__source_kind__startswith='nursing')
    records = records.filter(batch__status='completed')
    source = reviews(scope)
    apps = _application_queryset(scope).filter(submitted_date__lte=timezone.localdate())
    receipts = receipts_for_scope(scope)
    evidence = AnalyticsEvidence.objects.filter(scope=scope, withdrawn_at__isnull=True, confirmed_on__lte=filters['as_of'])
    facility, institution, authority_type = filters['facility'], filters['institution'], filters['authority_type']
    if facility:
        from apps.workforce.models import Facility
        records = records.filter(workplace_address=Facility.objects.filter(pk=facility).values_list('name', flat=True).first() or '__unknown_facility__')
    if institution:
        from apps.workforce.models import TrainingInstitution
        records = records.filter(institution_name=TrainingInstitution.objects.filter(pk=institution).values_list('name', flat=True).first() or '__unknown_institution__')
    if authority_type: records = records.none()
    subjects = Q(pk__in=[])
    evidence_subjects = Q(pk__in=[])
    registry = []
    for label, model in _registry_models_for_office(scope):
        qs = model.objects.all()
        if province: qs = qs.filter(Q(province='') | Q(province__isnull=True)) if province == '__missing__' else qs.filter(province=province)
        if cadre: qs = qs.filter(cadre__isnull=True) if cadre == '__missing__' else qs.filter(cadre__name=cadre)
        person_evidence = evidence.filter(subject_model=model._meta.model_name, effective_date__lte=filters['as_of'])
        if facility: qs = qs.filter(pk__in=person_evidence.filter(kind='posting', facility_id=facility).filter(Q(end_date__isnull=True) | Q(end_date__gte=filters['as_of'])).values('subject_id'))
        if institution: qs = qs.filter(pk__in=person_evidence.filter(kind='education', institution_id=institution).values('subject_id'))
        if authority_type: qs = qs.filter(pk__in=person_evidence.filter(kind='authority', authority_type=authority_type).values('subject_id'))
        registry.append({'label': label, 'value': qs.count()})
        ct = ContentType.objects.get_for_model(model)
        subjects |= Q(content_type=ct, object_id__in=qs.values('pk'))
        evidence_subjects |= Q(subject_model=model._meta.model_name, subject_id__in=qs.values('pk'))
    if facility or institution or authority_type:
        evidence = evidence.filter(evidence_subjects | Q(kind__in=['population', 'benchmark']))
        source = source.none()
    if province or cadre or facility or institution or authority_type:
        apps = apps.filter(subjects)
        receipts = receipts.filter(application__in=apps)
    if year:
        records = records.filter(record_year=int(year))
        source = source.filter(**{('source_year' if scope == 'medical' else 'cycle_year'): int(year)})
        apps = apps.filter(submitted_date__year=int(year))
        receipts = receipts.filter(Q(receipt_date__year=int(year)) | Q(receipt_date__isnull=True, transaction_date__year=int(year)))
    if province:
        records = records.filter(Q(province='') | Q(province__isnull=True)) if province == '__missing__' else records.filter(province=province)
        source = source.none()  # Source review schemas do not contain a verified province.
        evidence = evidence.filter(province='') if province == '__missing__' else evidence.filter(province=province)
    if cadre:
        selected_cadre = '' if cadre == '__missing__' else cadre
        records = records.filter(category=selected_cadre)
        source = source.filter(**{('category' if scope == 'medical' else 'cadre'): selected_cadre})
        evidence = evidence.filter(Q(cadre=selected_cadre) | Q(kind='population'))
    if authority_type: evidence = evidence.filter(~Q(kind='authority') | Q(authority_type=authority_type))
    return records, source, apps, receipts, evidence, registry


def percentile(values, proportion):
    return sorted(values)[max(0, math.ceil(len(values) * proportion) - 1)] if values else None


def build(scope, filters):
    filters = clean_filters(filters)
    records, source, apps, receipts, evidence, registry = datasets(scope, filters)
    today = timezone.localdate(); as_of = date.fromisoformat(filters['as_of'])
    year = int(filters['year']) if filters['year'] else as_of.year
    gender = Counter(); ages_registry = Counter()
    for _, model in _registry_models_for_office(scope):
        people = model.objects.all()
        if filters['province']: people = people.filter(Q(province='') | Q(province__isnull=True)) if filters['province'] == '__missing__' else people.filter(province=filters['province'])
        if filters['cadre']: people = people.filter(cadre__isnull=True) if filters['cadre'] == '__missing__' else people.filter(cadre__name=filters['cadre'])
        # Demographic coverage is current registry stock, not historic person state.
        if any(filters[k] for k in ['facility', 'institution', 'authority_type']):
            matching = evidence.filter(subject_model=model._meta.model_name, subject_id__isnull=False)
            people = people.filter(pk__in=matching.values('subject_id'))
        for sex, dob in people.values_list('gender', 'date_of_birth').iterator():
            label = {'m':'Male', 'male':'Male', 'f':'Female', 'female':'Female'}.get(str(sex or '').lower(), 'Unknown / other recorded value')
            gender[label] += 1
            if not dob or dob > as_of: band = 'Age unknown'
            else:
                age = as_of.year-dob.year-((as_of.month, as_of.day) < (dob.month, dob.day))
                band = 'Under 25' if age < 25 else '25–34' if age < 35 else '35–44' if age < 45 else '45–54' if age < 55 else '55–64' if age < 65 else '65+'
            ages_registry[band] += 1
    authorities = list(evidence.filter(kind='authority', effective_date__lte=as_of).order_by('effective_date', 'pk'))
    live = [e for e in authorities if e.end_date and e.end_date >= as_of and e.authority_status in {'current', 'restricted'}]
    identity_links = {(row.subject_model, row.subject_id): str(row.canonical_key) for row in AnalyticsIdentityLink.objects.filter(scope=scope, withdrawn_at__isnull=True)}
    identity = lambda e: identity_links.get((e.subject_model, e.subject_id), (e.subject_model, e.subject_id))
    live_people = {identity(e) for e in live}
    postings = list(evidence.filter(kind='posting', effective_date__lte=as_of, confirmed_on__lte=as_of).filter(Q(end_date__isnull=True) | Q(end_date__gte=as_of)).select_related('facility'))
    recent = [e for e in postings if (as_of - e.confirmed_on).days <= 365 and identity(e) in live_people]
    practising = {identity(e) for e in recent}
    person_locations = defaultdict(set)
    for e in recent: person_locations[identity(e)].add(e.province or 'Unknown / not captured')
    geographic = Counter(next(iter(v)) for v in person_locations.values() if len(v) == 1)
    multiple_locations = sum(len(v) > 1 for v in person_locations.values())
    due = list(evidence.filter(kind='authority', renewal_eligible=True, renewal_due__year=year))
    # Replacement links are explicit: never match renewals by name or payment.
    replacements = AnalyticsEvidence.objects.filter(scope=scope, kind='authority', withdrawn_at__isnull=True, confirmed_on__lte=as_of, effective_date__lte=as_of, previous_authority_id__in=[e.pk for e in due], application__status='approved').select_related('application', 'previous_authority')
    on_time = {e.previous_authority_id for e in replacements if e.application.approved_date and e.previous_authority.renewal_due and e.application.approved_date <= e.previous_authority.renewal_due}
    matured = [e for e in due if e.renewal_due <= as_of]
    matured_ids = {e.pk for e in matured}
    eligible_due = len(matured)
    renewal_rate = round(len(on_time & matured_ids) * 100 / eligible_due, 1) if eligible_due else None
    expiry = Counter()
    for e in authorities:
        if not e.end_date: expiry['Expiry unknown'] += 1; continue
        days = (e.end_date - as_of).days
        expiry['Expired' if days < 0 else 'Due 0–30 days' if days <= 30 else 'Due 31–60 days' if days <= 60 else 'Due 61–90 days' if days <= 90 else 'Beyond 90 days'] += 1
    states = grouped(apps, 'status')
    import calendar
    cutoff = today if year == today.year else date(year, 12, 31)
    previous_cutoff = date(year-1, cutoff.month, min(cutoff.day, calendar.monthrange(year-1, cutoff.month)[1]))
    previous_apps = datasets(scope, {**filters, 'year': str(year-1)})[2]
    period_comparison = {'selected_period_end': cutoff.isoformat(), 'previous_period_end': previous_cutoff.isoformat(),
                         'selected_submissions': apps.filter(submitted_date__year=year, submitted_date__lte=cutoff).count(),
                         'previous_submissions': previous_apps.filter(submitted_date__lte=previous_cutoff).count(),
                         'definition': 'Matched calendar reporting periods for application submissions. Current application status is not historical queue stock.'}
    from django.db.models.functions import TruncMonth
    application_months = [{'label': row['month'].strftime('%Y-%m'), 'value': row['n']} for row in apps.order_by().annotate(month=TruncMonth('submitted_date')).values('month').annotate(n=Count('pk')).order_by('month')]
    month_counts = {row['label']: row['value'] for row in application_months}
    previous_months = []; cursor = today.replace(day=1)
    for _ in range(6):
        cursor = (cursor-timedelta(days=1)).replace(day=1); previous_months.append(cursor.strftime('%Y-%m'))
    workload = None
    if all(month in month_counts for month in previous_months):
        values = [month_counts[month] for month in previous_months]
        workload = {'monthly_baseline': round(sum(values)/6, 1), 'observed_low': min(values), 'observed_high': max(values),
                    'months': sorted(previous_months), 'method': 'Mean of six consecutive completed months with recorded submissions. Observed range is not a confidence interval; assumes unchanged intake and capture coverage.'}
    pending = list(apps.filter(status='pending').values_list('submitted_date', flat=True))
    ages = [(today - value).days for value in pending]
    age_bands = Counter('0–7 days' if n <= 7 else '8–30 days' if n <= 30 else '31–90 days' if n <= 90 else 'Over 90 days' for n in ages)
    durations = [(approved - submitted).days for submitted, approved in apps.filter(status='approved', approved_date__isnull=False).values_list('submitted_date', 'approved_date') if approved >= submitted]
    # Actual event paths, not an illustrative funnel.
    transitions = Counter(); stage_days = defaultdict(list)
    if scope == 'medical':
        events = MedicalCaseEvent.objects.filter(case__application__in=apps).order_by('case_id', 'created_at', 'pk').values('case_id', 'from_state', 'to_state', 'created_at')
        last = {}
        for event in events.iterator():
            transitions[(event['from_state'], event['to_state'])] += 1
            if event['case_id'] in last:
                stage_days[event['from_state']].append((event['created_at'] - last[event['case_id']]).total_seconds() / 86400)
            last[event['case_id']] = event['created_at']
    else:
        for row in ApplicationStatusHistory.objects.filter(application__in=apps).values('old_status', 'new_status').annotate(n=Count('pk')):
            transitions[(row['old_status'], row['new_status'])] = row['n']
    trend = grouped(records.exclude(record_year__isnull=True), 'record_year')
    review_status = grouped(source, 'status')
    duplicate_status = 'duplicate' if scope == 'medical' else 'duplicate_skipped'
    missing = []
    for field, label in [('full_name', 'Name'), ('registration_no' if scope == 'nursing' else 'practitioner_number', 'Identifier')]:
        missing.append({'label': label, 'value': source.filter(**{field: ''}).count()})
    if scope == 'medical':
        for field, label in [('date_of_birth', 'Date of birth'), ('gender', 'Gender'), ('nationality', 'Nationality'), ('email', 'Email'), ('employer', 'Employer')]:
            missing.append({'label': label, 'value': source.filter(Q(**{field: ''}) if field != 'date_of_birth' else Q(date_of_birth__isnull=True)).count()})
    source_unavailable = any(filters[key] for key in ['province', 'facility', 'institution', 'authority_type'])
    source_count = None if source_unavailable else source.count()
    cadence = 'category' if scope == 'medical' else 'cadre'
    import_cadres = grouped(source, cadence)
    issues = Counter()
    if scope == 'medical':
        for row in source.values_list('issues', flat=True).iterator(): issues.update(row)
    else:
        for label, count in source.order_by().values_list('review_reason').annotate(n=Count('pk')): issues[label or 'Unspecified'] += count
    completed = receipts.filter(status='completed')
    from django.db.models import Sum
    total_amount = completed.aggregate(value=Sum('amount'))['value']
    populations = {}
    for p in evidence.filter(kind='population', effective_date__lte=as_of).order_by('effective_date', 'pk'):
        populations[p.province] = p
    rates = []
    from .management.commands.seed_offline_map_coordinates import PNG_PROVINCE_CENTROIDS
    for province, count in sorted(geographic.items()):
        p = populations.get(province)
        rates.append({'province': province, 'people': count, 'population': p.population if p else None,
                      'per_10000': round(count / p.population * 10000, 2) if p and p.population else None,
                      'population_year': p.effective_date.year if p else None, 'boundary': p.boundary_version if p else '',
                      'reference': p.reference if p else None,
                      'centre': PNG_PROVINCE_CENTROIDS.get(province.lower()) or PNG_PROVINCE_CENTROIDS.get(province.lower() + ' province')})
    cohorts = Counter(); progression = Counter()
    for e in evidence.filter(kind='education', effective_date__lte=as_of):
        cohorts[e.cohort_year or e.effective_date.year] += 1
        if identity(e) in live_people: progression[e.cohort_year or e.effective_date.year] += 1
    stage = [{'label': key, 'median_days': round(median(vals), 1), 'p90_days': round(percentile(vals, .9), 1), 'observations': len(vals)} for key, vals in stage_days.items()]
    options_records = _report_activity_queryset(scope)
    from apps.workforce.models import Facility, TrainingInstitution
    metrics = {'source_rows': source_count, 'registry_entries': sum(r['value'] for r in registry), 'current_authorities': len(live_people),
               'practising_people': len(practising), 'pending_applications': len(pending), 'review_pending': None if source_unavailable else source.filter(status='under_review').count(),
               'duplicates': None if source_unavailable else source.filter(status=duplicate_status).count(), 'activity_rows': None if filters['authority_type'] else records.count(), 'renewals_due': eligible_due,
               'renewal_rate': renewal_rate, 'overdue_renewals': len(matured_ids - {e.previous_authority_id for e in replacements if e.application.approved_date and e.application.approved_date <= as_of}),
               'approved_receipt_amount': str(total_amount or 0), 'pending_receipts': receipts.filter(status='pending').count(),
               'median_decision_days': median(durations) if durations else None, 'p90_decision_days': percentile(durations, .9)}
    warnings = ['Registry categories, source observations and activity rows overlap. Never add them to infer workforce size.',
                'Person metrics deduplicate explicitly confirmed identity links; unlinked registry model/ID pairs remain separate and may still overlap. Identity reconciliation does not merge legal records.',
                'Year filters select source cycle / activity year, application submission year and receipt date year. Registry entry counts are current stock, not historical stock.',
                'Authority, employment and population panels use the reference date; workflow and review panels show current status of the selected cohort.',
                'Practice evidence covers only recorded, independently checked observations; zero does not prove absence of staff.',
                'Education charts count evidence records, not unique graduates across institutions.']
    if source_unavailable: warnings.append('Source-review metrics are unavailable with province, facility, institution or verified authority-type filters: these dimensions are not independently established on review rows.')
    if filters['province'] or filters['cadre']: warnings.append('Applications and receipts require a linked registry subject matching these dimensions; unlinked records are excluded.')
    if filters['facility'] or filters['institution']: warnings.append('Person-based panels require explicit posting/education evidence. Imported activity uses exact facility/institution source labels and may be incomplete.')
    if multiple_locations: warnings.append(f'{multiple_locations} practising people have multiple provincial postings and are excluded from province rates pending allocation.')
    result = {'version': VERSION, 'scope': scope, 'filters': filters, 'generated_at': timezone.now().isoformat(), 'metrics': metrics,
            'definitions': DEFINITIONS, 'warnings': warnings, 'registry': registry, 'activity_types': grouped(records, 'record_type'),
            'activity_trend': sorted(trend, key=lambda r: r['label']), 'cadres': grouped(records, 'category'), 'provinces': grouped(records, 'province'),
            'review_status': review_status, 'import_cadres': import_cadres, 'missing': missing, 'issues': bars(issues),
            'applications': states, 'application_forms': grouped(apps, 'form_code'), 'application_months': application_months, 'queue_age': bars(age_bands), 'expiry': bars(expiry),
            'gender': bars(gender), 'age_bands': bars(ages_registry), 'workload_baseline': workload, 'period_comparison': period_comparison,
            'insights': [f"{len(pending)} selected applications are pending today.", f"{len(live_people)} distinct registry identities have current authority evidence at the reference date.",
                         'Data completeness affects interpretation. These statements summarize recorded aggregates; they are not regulatory decisions.'],
            'authority_types': bars(Counter(e.authority_type for e in live)), 'authority_status': bars(Counter(e.authority_status for e in authorities)),
            'renewal_cohorts': bars(Counter(e.renewal_due.strftime('%Y-%m') for e in due)),
            'transitions': [{'from': a, 'to': b, 'value': count} for (a, b), count in transitions.items()], 'stage_duration': stage,
            'receipts': grouped(receipts, 'status'), 'receipt_linkage': grouped(receipts, 'payer_match_confidence'),
            'rates': rates, 'posting_fte': str(sum(e.fte or 0 for e in recent)), 'posting_fte_unknown': sum(e.fte is None for e in recent),
            'cohorts': [{'label': str(k), 'value': v, 'current_authority': progression[k]} for k, v in sorted(cohorts.items())],
            'quality_batches': [{'label': str(row['batch_id']), 'value': row['n']} for row in source.order_by().values('batch_id').annotate(n=Count('pk')).order_by('batch_id')],
            'options': {'province': sorted(set(options_records.exclude(province='').values_list('province', flat=True)) | set(AnalyticsEvidence.objects.filter(scope=scope).exclude(province='').values_list('province', flat=True))),
                        'cadre': sorted(set(options_records.exclude(category='').values_list('category', flat=True)) | set(AnalyticsEvidence.objects.filter(scope=scope).exclude(cadre='').values_list('cadre', flat=True))),
                        'facility': list(Facility.objects.order_by('name').values('id', 'name')),
                        'institution': list(TrainingInstitution.objects.order_by('name').values('id', 'name')),
                        'authority_type': list(AnalyticsEvidence.objects.filter(scope=scope, kind='authority', withdrawn_at__isnull=True).order_by('authority_type').values_list('authority_type', flat=True).distinct())},
            'links': {'review': reverse('medical_import_review' if scope == 'medical' else 'nursing_import_review'),
                      'map': reverse('workforce_map') + '?office=' + scope,
                      'workflow': reverse('medical_case_queue') if scope == 'medical' else reverse('review_centre') + '?scope=nursing'},
            'benchmarks': [{'province': e.province, 'cadre': e.cadre, 'per_10000': str(e.value), 'reference': e.reference} for e in evidence.filter(kind='benchmark', effective_date__lte=as_of).filter(Q(end_date__isnull=True) | Q(end_date__gte=as_of))]}
    from .recorded_analytics import build_recorded
    result['recorded_data'] = build_recorded(scope,filters,records,source)
    result['recorded_data']['catalog'] += [
        {'label':'Live registry model entries','value':metrics['registry_entries'],'dataset':'','note':'Current registry categories; not the size of the imported database.'},
        {'label':'Applications','value':apps.count(),'dataset':'applications','note':'Application transactions; may refer to imported/registered people.'},
        {'label':'Receipt records','value':receipts.count(),'dataset':'receipts','note':'Receipt transactions, including pending and failed rows.'},
        {'label':'Checked analytics evidence','value':evidence.count(),'dataset':'evidence','note':'Independently checked observations, separate from imported sources.'}]
    for key in ['province','cadre']:
        series='provinces' if key=='province' else 'cadres'
        labels={r['label'] for item in result['recorded_data']['layers'].values() for r in item[series] if r.get('filter_value') not in ['',None]}
        result['options'][key]=sorted(set(result['options'][key])|labels)
    return result


def snapshot(user, scope, name, payload):
    # Payloads contain aggregate outputs only, not record names or identifiers.
    from copy import deepcopy
    payload=deepcopy(payload)
    selected=payload.get('recorded_data',{}).get('selected_snapshot')
    if selected and payload['filters'].get('lifecycle_snapshot')=='latest': payload['filters']['lifecycle_snapshot']=str(selected['id'])
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return AnalyticsSnapshot.objects.create(owner=user, scope=scope, name=name[:100], payload=payload, checksum=hashlib.sha256(encoded.encode()).hexdigest())


def suppressed_release(payload, minimum):
    """Conservative whole-output suppression, avoiding differencing of linked tables."""
    counts = [v for v in payload['metrics'].values() if isinstance(v, int) and not isinstance(v, bool)]
    # Public publication only exposes a fixed overview. No dimensions, raw filters,
    # source names, links, rates, or alternate queries can reconstruct cells.
    if any(0 < value < minimum for value in counts):
        return {'version': payload['version'], 'scope': payload['scope'], 'generated_at': payload['generated_at'], 'suppressed': True,
                'message': 'Overview withheld because a count is below the approved disclosure threshold.'}
    permitted = ['source_rows', 'registry_entries', 'current_authorities', 'practising_people', 'activity_rows']
    # Coarsen all released counts; an internal snapshot is never a public API.
    return {'version': payload['version'], 'scope': payload['scope'], 'generated_at': payload['generated_at'],
            'reference_date': payload['filters']['as_of'], 'reporting_year': payload['filters']['year'],
            'note': 'Source observations and registry categories overlap. Recorded evidence is not a complete national workforce count.',
            'definitions': {k: payload['definitions'][k] for k in permitted if k in payload['definitions']},
            'rounded_to': minimum, 'metrics': {k: int(round(payload['metrics'][k] / minimum) * minimum) for k in permitted}}
