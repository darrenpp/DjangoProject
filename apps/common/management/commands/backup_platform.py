from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from apps.common.backup import create_backup, verify_backup


class Command(BaseCommand):
    help = 'Back up database and uploaded media locally, or verify an existing backup. Does not modify live records.'

    def add_arguments(self, parser):
        parser.add_argument('--output-dir', help='Protected directory outside static/media, defaults to BACKUP_ROOT.')
        parser.add_argument('--verify', help='Verify an existing backup directory without creating one.')

    def handle(self, *args, **options):
        if options['verify']:
            verify_backup(options['verify'])
            self.stdout.write(self.style.SUCCESS('Backup integrity verified. A separate restore drill is still required.'))
            return
        root = options['output_dir'] or getattr(settings, 'BACKUP_ROOT', '')
        if not root:
            raise CommandError('Set BACKUP_ROOT or supply --output-dir with protected backup storage.')
        destination = create_backup(root)
        self.stdout.write(self.style.SUCCESS(f'Backup created and verified: {destination}'))
