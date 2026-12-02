import json
from pathlib import Path
from django.core.management.base import BaseCommand
from apps.workforce.models import Application
from apps.workforce.services.renewal_capture_audit import RENEWAL_CODES, audit_renewals

class Command(BaseCommand):
    help = 'Read-only audit of renewal identity links, explicit validity periods and possible duplicate periods.'
    def add_arguments(self, parser):
        parser.add_argument('--output', help='Optional new JSON report path (never overwritten).')
    def handle(self, *args, **options):
        applications = Application.objects.filter(form_code__in=RENEWAL_CODES).select_related('content_type').order_by('pk').iterator(chunk_size=500)
        report = audit_renewals(applications)
        if options['output']:
            with Path(options['output']).open('x', encoding='utf-8') as target:
                json.dump(report, target, indent=2)
        self.stdout.write(json.dumps({key: value for key, value in report.items() if key not in {'issues', 'possible_duplicate_periods'}}))
        self.stdout.write(f"Possible duplicate period groups: {len(report['possible_duplicate_periods'])}")
