"""Explicitly provision least-privilege accounts for the internal pilot."""
import secrets
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from apps.correspondence.models import Membership

class Command(BaseCommand):
    help = 'Create four new correspondence-only pilot accounts; never resets or elevates existing accounts.'
    def add_arguments(self, parser):
        parser.add_argument('--email', help='Approved MFA inbox. If omitted, reserved example.invalid test addresses are used.')
        parser.add_argument('--prefix', default='ndoh_correspondence_test')
    @transaction.atomic
    def handle(self, *args, **options):
        email=options.get('email')
        if email:
            try: validate_email(email)
            except ValidationError: raise CommandError('Provide a valid MFA inbox.') from None
        prefix=options['prefix']
        if not prefix or len(prefix)>100 or not all(c.isalnum() or c=='_' for c in prefix):
            raise CommandError('Prefix must contain only letters, digits or underscore and be at most 100 characters.')
        entries=[('registry','registry'), ('reviewer','officer'), ('approver','officer'), ('recipient','officer')]
        U=get_user_model()
        names=[prefix+'_'+name for name,_ in entries]
        if U.objects.filter(username__in=names).exists():
            raise CommandError('An account with this prefix exists. No users or passwords were changed. Choose a new prefix.')
        credentials=[]
        for name,role in entries:
            password=secrets.token_urlsafe(18)
            user=U.objects.create_user(username=prefix+'_'+name,password=password,
                email=email or f'correspondence.{name}@example.invalid',role='viewer',is_staff=False,is_superuser=False,
                first_name='Pilot',last_name=name.title(),department='Secure Correspondence pilot',
                role_approved=True,system_admin_approved=True,approved_at=timezone.now(),system_admin_approved_at=timezone.now(),
                profile_visibility='private',allow_profile_contact=False)
            Membership.objects.create(user=user,role=role)
            credentials.append((user.username,password))
        self.stdout.write('Created four active viewer accounts with explicit correspondence membership only. MFA remains mandatory.')
        if not email:
            self.stdout.write('Reserved test inboxes: only usable with a console/file test mail backend. Configure real approved inboxes before SMTP use.')
        for username,password in credentials:
            self.stdout.write(f'{username} | {password}')
