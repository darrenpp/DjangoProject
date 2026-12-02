from django.core.management.base import BaseCommand, CommandError

from apps.workforce.services.nursing_import_review import stage_nursing_import_review


class Command(BaseCommand):
    help = 'Stage audited Nursing Council source rows in a separate data quality review area.'

    def add_arguments(self, parser):
        parser.add_argument('--original-batch', type=int, required=True)
        parser.add_argument('--audit', required=True)

    def handle(self, *args, **options):
        try:
            batch, created = stage_nursing_import_review(
                original_batch_id=options['original_batch'], audit_path=options['audit'],
            )
        except (ValueError, OSError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"{'Created' if created else 'Reused'} review batch #{batch.pk}: {batch.summary}"
        ))
