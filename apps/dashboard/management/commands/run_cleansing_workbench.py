from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.utils import timezone
from apps.dashboard.cleansing_models import CleansingRun
from apps.dashboard.cleansing_agents import analyze_run
from apps.workforce.models import AuditLog


class Command(BaseCommand):
    help='Run a local office cleansing scan. Creates proposals only; never accepts changes.'
    def add_arguments(self,parser):
        parser.add_argument('--run-id',type=int)
        parser.add_argument('--scope',choices=['nursing','medical'])
        parser.add_argument('--dataset',default='all')
        parser.add_argument('--limit',type=int,default=5000)
        parser.add_argument('--use-model',action='store_true')
    def handle(self,*args,**options):
        if options['run_id']:
            run=CleansingRun.objects.get(pk=options['run_id'])
        else:
            if not options['scope']:raise CommandError('Provide --scope or --run-id.')
            if not 1<=options['limit']<=250000:raise CommandError('Limit must be between 1 and 250000.')
            if CleansingRun.objects.filter(scope=options['scope'],status__in=['queued','running']).exists():raise CommandError('An office scan is already active.')
            run=CleansingRun.objects.create(scope=options['scope'],dataset=options['dataset'],limit=options['limit'],use_model=options['use_model'])
        with transaction.atomic():
            run=CleansingRun.objects.select_for_update().get(pk=run.pk)
            if run.status!='queued':raise CommandError('Only a queued run can be claimed.')
            run.status='running';run.started_at=timezone.now();run.save(update_fields=['status','started_at'])
        try:
            analyze_run(run)
            run.refresh_from_db()
            if run.status!='cancelled':run.status='completed'
        except Exception as error:
            run.refresh_from_db();run.status='failed';run.error=type(error).__name__+': local scan failed. Review the configuration and restart; existing proposals are retained.'
        run.completed_at=timezone.now();run.save(update_fields=['status','error','completed_at'])
        AuditLog.objects.create(actor=run.requested_by,action='cleansing_scan_'+run.status,entity_type='CleansingRun',entity_id=str(run.pk),new_values_json={'scope':run.scope,'summary':run.summary,'status':run.status})
        self.stdout.write(f'Run #{run.pk}: {run.status}; scanned {run.summary.get("scanned",0)} records, {run.summary.get("new_proposals",0)} new proposals. No source changes applied.')
        if run.status=='failed':raise CommandError(run.error)
