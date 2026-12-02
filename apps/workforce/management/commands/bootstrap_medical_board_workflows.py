from django.core.management.base import BaseCommand
from django.db import transaction

from apps.workforce.services.medical_board_workflows import ensure_medical_board_configuration


class Command(BaseCommand):
    help = "Seed the governed PNG Medical Board pathway and form configuration without inventing fees or statutory requirements."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Validate the idempotent configuration and roll the transaction back.",
        )

    def handle(self, *args, **options):
        with transaction.atomic():
            summary = ensure_medical_board_configuration()
            if options["dry_run"]:
                transaction.set_rollback(True)

        action = "Validated" if options["dry_run"] else "Seeded"
        self.stdout.write(self.style.SUCCESS(f"{action} Medical Board workflow configuration"))
        self.stdout.write(f"Regulatory body: {summary['regulatory_body']}")
        self.stdout.write(f"Pathways: {summary['pathways']}")
        self.stdout.write(f"Forms: {summary['forms']}")
        self.stdout.write(self.style.WARNING(summary["fee_note"]))
