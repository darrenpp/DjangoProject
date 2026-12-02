"""Refresh stored Medical Board review findings without editing registry records."""
from datetime import datetime, timezone
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.dashboard.review_queries import open_data_quality_reviews
from apps.workforce.services.medical_review_sync import medical_record_issues, sync_medical_record_review


class Command(BaseCommand):
    help = 'Preview or repair stale Medical Board data-quality tasks. Registry and application records are never edited.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Apply review metadata changes; default is a read-only preview.')
        parser.add_argument('--audit-file', help='JSONL file preserving each changed task before repair.')

    def handle(self, *args, **options):
        counts = {'checked': 0, 'stale': 0, 'would_resolve': 0, 'updated': 0, 'unsupported_or_missing': 0}
        queryset = open_data_quality_reviews('medical').prefetch_related('record', 'content_type').order_by('pk')
        before = queryset.count()
        ledger = None
        if options['apply']:
            filename = options['audit_file'] or str(Path(settings.BASE_DIR) / 'generated_reports' /
                ('medical-review-reconciliation-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f') + '.jsonl'))
            path = Path(filename)
            path.parent.mkdir(parents=True, exist_ok=True)
            ledger = path.open('x', encoding='utf-8')
            self.stdout.write('Before-change ledger: ' + str(path))
        try:
            for review in queryset.iterator(chunk_size=500):
                counts['checked'] += 1
                record = review.record
                issues = medical_record_issues(record) if record is not None else None
                if issues is None:
                    counts['unsupported_or_missing'] += 1
                    continue
                if issues and issues == review.missing_fields and len(issues) == review.missing_count:
                    continue
                counts['stale'] += 1
                counts['would_resolve'] += not issues
                if ledger is not None:
                    snapshot = {field.name: getattr(review, field.attname) for field in review._meta.fields}
                    ledger.write(json.dumps(snapshot, default=str) + '\n')
                    ledger.flush()
                    sync_medical_record_review(record)
                    counts['updated'] += 1
        finally:
            if ledger:
                ledger.close()
        counts.update(mode='apply' if options['apply'] else 'preview', open_before=before,
                      open_after=open_data_quality_reviews('medical').count())
        self.stdout.write(json.dumps(counts, sort_keys=True))
