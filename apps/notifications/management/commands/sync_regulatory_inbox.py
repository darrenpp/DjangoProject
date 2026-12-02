from django.core.management.base import BaseCommand, CommandError

from apps.notifications.inbound_email import InboundEmailError, sync_mailbox
from apps.notifications.models import InboundEmailMailbox


class Command(BaseCommand):
    help = "Import inbound regulatory mailbox messages into staff Enquiries. It never changes licences, records, payments, or notifications outside the staff inbox."

    def add_arguments(self, parser):
        parser.add_argument("--mailbox", action="append", help="Email address to sync. Defaults to all active mailboxes.")
        parser.add_argument("--limit", type=int, default=100, help="Maximum recent messages per mailbox (maximum 100).")

    def handle(self, *args, **options):
        mailboxes = InboundEmailMailbox.objects.filter(is_active=True)
        if options["mailbox"]:
            mailboxes = mailboxes.filter(email_address__in=options["mailbox"])
        if not mailboxes.exists():
            raise CommandError("No active inbound mailboxes match the request.")
        failed = False
        for mailbox in mailboxes:
            try:
                summary = sync_mailbox(mailbox, limit=options["limit"])
                self.stdout.write(self.style.SUCCESS(
                    f"{summary['mailbox']}: {summary['imported']} imported, {summary['skipped']} already routed."
                ))
            except InboundEmailError as exc:
                failed = True
                self.stderr.write(self.style.ERROR(f"{mailbox.email_address}: {exc}"))
        if failed:
            raise CommandError("One or more mailbox syncs failed.")
