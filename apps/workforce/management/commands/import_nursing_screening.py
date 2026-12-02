"""Preview or stage full-licence screening without approving any applications."""
from collections import Counter
from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model

from apps.workforce.services.nursing_screening import parse_workbook, stage_workbook


class Command(BaseCommand):
    help = 'Preview Nursing Council screening data, or --stage it for officer review. Never issues licences.'

    def add_arguments(self, parser):
        parser.add_argument('--file', required=True)
        parser.add_argument('--date', required=True, help='Reporting date YYYY-MM-DD')
        parser.add_argument('--stage', action='store_true', help='Save a review batch; no live applicant profiles or licences are created.')
        parser.add_argument('--actor', help='Username responsible for staging (optional for system imports)')

    def handle(self, *args, **options):
        try:
            path = Path(options['file'])
            cycle_date = date.fromisoformat(options['date'])
            content = path.read_bytes()
            rows = parse_workbook(content, cycle_date=cycle_date)
            self.stdout.write(f'Application rows: {len(rows)}')
            self.stdout.write(f'On source approved list: {sum(r["data"]["on_approved_list"] is True for r in rows)}')
            self.stdout.write(f'Recorded combined PGK: {sum(r["data"]["recorded_total"] or 0 for r in rows)}')
            self.stdout.write(f'Payment-reference entries: {sum(len(r["payments"]) for r in rows)}')
            if options['stage']:
                actor = get_user_model().objects.get(username=options['actor']) if options.get('actor') else None
                batch, created = stage_workbook(content, path.name, cycle_date=cycle_date, actor=actor)
                self.stdout.write(self.style.SUCCESS(f'{"Staged" if created else "Reused"} review batch #{batch.pk}: {batch.summary}'))
            else:
                self.stdout.write('Preview only. No database records changed. Add --stage to create a review batch.')
        except (ValueError, OSError, get_user_model().DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
