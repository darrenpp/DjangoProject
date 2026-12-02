from django.core.management.base import BaseCommand, CommandError

from apps.workforce.models import DataImportBatch
from apps.workforce.services.import_conflict_review import queue_identifier_conflict_reviews


class Command(BaseCommand):
    help = "Queue manual review for conflicting identifiers in explicit import batches; records are never changed."

    def add_arguments(self, parser):
        parser.add_argument("--batch", type=int, action="append", required=True, help="Imported batch ID to examine. Repeat as needed.")

    def handle(self, *args, **options):
        requested_ids = sorted(set(options["batch"]))
        batches = list(DataImportBatch.objects.filter(pk__in=requested_ids).order_by("pk"))
        found_ids = {batch.pk for batch in batches}
        missing = [value for value in requested_ids if value not in found_ids]
        if missing:
            raise CommandError(f"Import batch IDs not found: {', '.join(map(str, missing))}")
        summary = queue_identifier_conflict_reviews(batches=batches)
        self.stdout.write(self.style.SUCCESS("Identifier-conflict review queue complete: {groups_detected} groups, {reviews_created} created, {reviews_existing} already queued.".format(**summary)))
