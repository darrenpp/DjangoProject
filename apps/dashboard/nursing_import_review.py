"""Staff-only view of recent Nursing Council imports awaiting reconciliation."""

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.dashboard.access import is_nursing_council_staff
from apps.workforce.models import DataImportBatch, NursingImportReviewRow


def nursing_import_review_notice():
    rows = NursingImportReviewRow.objects.all()
    counts = rows.aggregate(
        pending=Count('pk', filter=Q(status='under_review')),
        staged=Count('pk', filter=Q(status='under_review', imported_record__isnull=True)),
        linked=Count('pk', filter=Q(status='under_review', imported_record__isnull=False)),
        duplicates=Count('pk', filter=Q(status='duplicate_skipped')),
    )
    latest = rows.select_related('batch').order_by('-batch__started_at').first()
    return {'nursing_import_review_notice': {
        **counts, 'latest_batch': latest.batch if latest else None,
    }}


@login_required
@require_GET
def nursing_import_review(request):
    if not is_nursing_council_staff(request.user):
        raise Http404('Nursing Council import review not available')
    rows = NursingImportReviewRow.objects.select_related('batch', 'imported_record')
    batches = DataImportBatch.objects.filter(nursing_review_rows__isnull=False).distinct()
    selected_batch = request.GET.get('batch', '')
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', 'under_review')
    placement = request.GET.get('placement', '')
    if selected_batch:
        if not selected_batch.isdecimal():
            raise Http404('Invalid batch')
        rows = rows.filter(batch_id=int(selected_batch))
    if status in dict(NursingImportReviewRow.STATUS_CHOICES):
        rows = rows.filter(status=status)
    elif status != 'all':
        raise Http404('Invalid review status')
    if placement == 'staged':
        rows = rows.filter(imported_record__isnull=True).exclude(status='duplicate_skipped')
    elif placement == 'linked':
        rows = rows.filter(imported_record__isnull=False)
    if query:
        rows = rows.filter(Q(full_name__icontains=query) | Q(registration_no__icontains=query) | Q(review_reason__icontains=query))
    page = Paginator(rows, 25).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    context = {
        **nursing_import_review_notice(), 'page': page, 'batches': batches,
        'selected_batch': selected_batch, 'query': query, 'selected_status': status,
        'selected_placement': placement, 'page_query': params.urlencode(),
        'status_options': NursingImportReviewRow.STATUS_CHOICES,
    }
    return render(request, 'dashboard/nursing_import_review.html', context)
