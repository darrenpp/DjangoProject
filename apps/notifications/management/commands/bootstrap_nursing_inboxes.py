from django.core.management.base import BaseCommand

from apps.notifications.models import InboundEmailMailbox


NURSING_INBOXES = (
    {
        "display_name": "Nursing Council Official Inbox",
        "email_address": "nursing_council@health.gov.pg",
        "imap_host": "imap.health.gov.pg",
        "imap_username": "nursing_council@health.gov.pg",
        "password_env_var": "NURSING_COUNCIL_IMAP_PASSWORD",
    },
    {
        "display_name": "PNG Nursing Council Queries Inbox",
        "email_address": "pngnc2023@gmail.com",
        "imap_host": "imap.gmail.com",
        "imap_username": "pngnc2023@gmail.com",
        "password_env_var": "PNGNC2023_GMAIL_APP_PASSWORD",
    },
)


class Command(BaseCommand):
    help = "Register the Nursing Council inbound email addresses in a disabled state. NDOH ICT must configure secrets and activate them after a controlled test."

    def handle(self, *args, **options):
        for defaults in NURSING_INBOXES:
            mailbox, created = InboundEmailMailbox.objects.get_or_create(
                email_address=defaults["email_address"],
                defaults={
                    "office": "nursing",
                    "imap_port": 993,
                    "mailbox_name": "INBOX",
                    "is_active": False,
                    **defaults,
                },
            )
            state = "Registered" if created else "Already registered"
            self.stdout.write(f"{state}: {mailbox.email_address} (disabled)")
        self.stdout.write(self.style.WARNING(
            "No passwords were stored. Set each environment secret, test a mailbox, then activate it in Django Admin."
        ))
