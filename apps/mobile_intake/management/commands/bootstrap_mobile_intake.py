from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.mobile_intake.services.bootstrap import bootstrap_mobile_forms


class Command(BaseCommand):
    help = "Bootstrap mobile intake form schemas for Android offline intake."

    def add_arguments(self, parser):
        parser.add_argument("--created-by", default="", help="Optional username recorded as schema creator.")
        parser.add_argument('--missing-only', action='store_true', help='Create missing schemas without modifying existing configuration.')
        parser.add_argument('--dry-run', action='store_true', help='Preview changes and roll back the transaction.')

    def handle(self, *args, **options):
        user = None
        username = options.get("created_by")
        if username:
            user = get_user_model().objects.filter(username=username).first()
            if not user:
                self.stdout.write(self.style.WARNING(f"Creator user {username!r} was not found."))
        with transaction.atomic():
            result = bootstrap_mobile_forms(created_by=user, missing_only=options['missing_only'])
            if options['dry_run']:
                transaction.set_rollback(True)
        self.stdout.write(self.style.SUCCESS(
            f"Mobile intake schemas {'previewed' if options['dry_run'] else 'bootstrapped'}: {result['created']} created, {result['updated']} updated, {result['skipped']} preserved."
        ))
