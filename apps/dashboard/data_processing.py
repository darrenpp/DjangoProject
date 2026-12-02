"""Read-only, office-scoped data-processing visualisation."""
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Max
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache
from django.urls import reverse
from .institution_lists import _scope
from .reports import _registry_models_for_office, _report_activity_queryset
from apps.workforce.models import DataImportBatch, NursingImportReviewRow
from apps.workforce.medical_models import MedicalImportReviewRow


def processing_metrics(scope):
    registry = [{'label': label, 'count': model.objects.count()} for label, model in _registry_models_for_office(scope)]
    if scope == 'nursing':
        reviews = NursingImportReviewRow.objects.filter(batch__status='completed', batch__source_kind__startswith='nursing_').exclude(
            imported_record__batch__source_kind__startswith='medical').exclude(
            imported_record__target_model__in=['medicaldoctor', 'communityhealthworker', 'other'])
        waiting = Q(status='under_review')
        duplicates = Q(status='duplicate_skipped')
        cleared = Q(status='cleared')
    else:
        reviews = MedicalImportReviewRow.objects.filter(batch__status='completed', batch__source_kind__startswith='medical')
        waiting = Q(status='under_review')
        duplicates = Q(status='duplicate')
        cleared = Q(status='accepted')
    totals = reviews.aggregate(source_rows=Count('pk'), awaiting_review=Count('pk', filter=waiting),
                               duplicates=Count('pk', filter=duplicates), reviewed=Count('pk', filter=cleared))
    batches = DataImportBatch.objects.filter(status='completed', source_kind__startswith=scope + '_')
    return {'scope': scope, 'label': 'Nursing Council' if scope == 'nursing' else 'Medical Board',
            'registry_entries': sum(row['count'] for row in registry), 'registry_categories': registry,
            'activity_rows': _report_activity_queryset(scope).count(), **totals,
            'completed_batches': batches.count(), 'last_import': batches.aggregate(value=Max('completed_at'))['value'],
            'extracted_at': timezone.now(),
            'definitions': 'Registry entries, historical activity and review source rows overlap and must not be added together. Registry entries are not a verified unique workforce headcount. Review completion does not approve a licence.'}


@login_required
@never_cache
@require_GET
def data_processing_visualization(request):
    scope = _scope(request.user, request.GET.get('scope'))
    from .access import can_manage_regulatory_operations, is_system_admin
    return render(request, 'dashboard/data_processing_visualization.html', {
        'processing_scope': scope, 'processing_metrics': processing_metrics(scope),
        'processing_can_switch': getattr(request.user, 'role', '') == 'admin',
        'analytics_config': {'scope': scope, 'user': request.user.pk, 'canCapture': can_manage_regulatory_operations(request.user),
                             'canRelease': is_system_admin(request.user), 'base': reverse('analytics_metrics').rsplit('metrics/', 1)[0]},
    })


@login_required
@never_cache
@require_GET
def data_processing_metrics(request):
    scope = _scope(request.user, request.GET.get('scope'))
    return JsonResponse(processing_metrics(scope))
