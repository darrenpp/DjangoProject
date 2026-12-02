from django.core.management.base import BaseCommand

from apps.workforce.services.practitioner_numbers import assign_missing_practitioner_numbers


class Command(BaseCommand):
    help = "Assign generated practitioner numbers to Medical Board and Nursing Council records that do not already have one."

    def add_arguments(self, parser):
        parser.add_argument(
            "--scope",
            choices=["all", "nursing", "medical"],
            default="all",
            help="Limit assignment to one regulatory office.",
        )
        parser.add_argument(
            "--year",
            type=int,
            help="Limit imported-row assignment to one record year.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help="Limit the number of blank records processed per scope.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be assigned without changing records.",
        )

    def handle(self, *args, **options):
        result = assign_missing_practitioner_numbers(
            regulatory_scope=options["scope"],
            year=options.get("year"),
            limit=options.get("limit"),
            dry_run=options["dry_run"],
        )
        mode = "DRY RUN" if result["dry_run"] else "APPLIED"
        self.stdout.write(self.style.SUCCESS(f"{mode}: practitioner-number assignment complete."))
        self.stdout.write(
            "Totals: "
            f"assigned={result['assigned_count']}, "
            f"generated={result['generated_count']}, "
            f"matched_existing={result['matched_existing_count']}, "
            f"batches={result['batch_count']}, "
            f"skipped={result['skipped_count']}"
        )
        for scope, scope_result in result["scopes"].items():
            self.stdout.write("")
            self.stdout.write(self.style.MIGRATE_HEADING(scope.title()))
            for row in scope_result["year_rows"]:
                self.stdout.write(
                    f"  {row['year']}: "
                    f"assigned={row['assigned']}, "
                    f"generated={row['generated']}, "
                    f"matched_existing={row['matched_existing']}"
                )
