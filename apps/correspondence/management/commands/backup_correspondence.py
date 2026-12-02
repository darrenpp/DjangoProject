"""Export an encrypted, consistent correspondence snapshot without plaintext files."""
import os
from pathlib import Path
from django.conf import settings
from django.core import serializers
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from apps.correspondence import crypto
from apps.correspondence.models import Membership, Note, Package, Event, Receipt, SigningCertificate, Signature

class Command(BaseCommand):
    help = 'Create a managed-key encrypted correspondence backup; quiesce correspondence writes first.'
    def add_arguments(self, parser):
        parser.add_argument('destination')
    def handle(self, *args, **options):
        destination = Path(options['destination']).resolve()
        for root in (Path(settings.MEDIA_ROOT), Path(settings.STATIC_ROOT), Path(settings.BASE_DIR) / 'static'):
            root = root.resolve()
            if destination == root or root in destination.parents:
                raise CommandError('Backup must be outside served directories.')
        with transaction.atomic():
            rows = [row for model in (Membership, Note, Package, Event, Receipt, SigningCertificate, Signature) for row in model.objects.all()]
            payload = serializers.serialize('json', rows).encode()
            encrypted = crypto.encrypt(payload, 'ndoh-correspondence-backup-v1')
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, 'wb') as target:
            target.write(encrypted)
        self.stdout.write('Encrypted correspondence snapshot created. Retain managed key versions and matching account backup.')
