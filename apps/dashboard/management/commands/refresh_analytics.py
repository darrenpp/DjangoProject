"""Run from a daily local scheduler; no external notifications or data uploads."""
from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.dashboard.analytics_models import AnalyticsSavedView, AnalyticsSnapshot, AnalyticsAlert
from apps.dashboard.analytics_service import build, snapshot
from apps.dashboard.analytics_views import audit
from apps.dashboard.institution_lists import _scope
from django.http import Http404


class Command(BaseCommand):
    help = 'Capture daily owner-scoped analytics snapshots and internal threshold alerts for scheduled saved views.'
    def handle(self, *args, **options):
        count = 0
        for view in AnalyticsSavedView.objects.filter(scheduled=True).select_related('owner').iterator():
            user = view.owner
            if not user.is_active or not user.has_required_staff_login_approvals(): continue
            try:
                if _scope(user, view.scope) != view.scope: continue
            except Http404: continue
            name = f'Scheduled view #{view.pk}: {view.name}'[:100]
            if AnalyticsSnapshot.objects.filter(owner=user, scope=view.scope, name=name, created_at__date=timezone.localdate()).exists(): continue
            try:
                filters = {**view.filters, **({'as_of': ''} if view.rolling_as_of else {})}
                payload = build(view.scope, filters)
                obj = snapshot(user, view.scope, name, payload)
                metric = payload['metrics'].get(view.alert_metric)
                if isinstance(metric, int) and view.alert_threshold is not None and metric > view.alert_threshold:
                    AnalyticsAlert.objects.create(view=view, snapshot=obj, metric=view.alert_metric, observed=metric, threshold=view.alert_threshold)
                audit(user, 'analytics_scheduled_snapshot', obj, {'view_id': view.pk, 'checksum': obj.checksum})
                count += 1
            except Exception as exc:
                self.stderr.write(f'View #{view.pk}: refresh failed ({type(exc).__name__}); other views continue.')
        self.stdout.write(f'{count} scheduled analytics snapshots created. No email or external messages sent.')
