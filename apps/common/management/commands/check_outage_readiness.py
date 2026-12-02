"""Read-only checks of the dependencies required for LAN operation."""
import json
from pathlib import Path
from urllib.parse import urlparse
from django.conf import settings
from django.db import connection
from django.core.cache import caches
from django.core.management.base import BaseCommand, CommandError
from django.contrib.staticfiles import finders

ASSETS = ('vendor/bootstrap/css/bootstrap.min.css','vendor/bootstrap/js/bootstrap.bundle.min.js',
    'vendor/adminlte/css/adminlte.min.css','vendor/adminlte/js/adminlte.min.js',
    'vendor/fontawesome/css/all.min.css','vendor/jquery/jquery.min.js',
    'vendor/react/react.production.min.js','vendor/react/react-dom.production.min.js',
    'js/correspondence.js','css/correspondence.css','js/lan-continuity.js')

class Command(BaseCommand):
    help = 'Read-only local outage checks. Does not change network, settings or records.'
    def add_arguments(self, parser):
        parser.add_argument('--probe-keys',action='store_true',help='Test managed encryption with random non-document bytes.')
        parser.add_argument('--strict',action='store_true',help='Fail if core dependency checks fail.')
    def handle(self,*args,**options):
        checks={}
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1');cursor.fetchone()
            checks['database_reachable']=True
        except Exception:checks['database_reachable']=False
        try:
            caches['authentication'].get('outage-readiness')
            checks['authentication_cache_reachable']=True
        except Exception:checks['authentication_cache_reachable']=False
        missing=[asset for asset in ASSETS if not finders.find(asset)]
        checks['local_assets_present']=not missing
        checks['media_directory_available']=Path(settings.MEDIA_ROOT).is_dir()
        local_hosts={'localhost','127.0.0.1','::1','host.docker.internal','db','uat-db'}
        warnings=[]
        host=connection.settings_dict.get('HOST') or 'localhost'
        if connection.vendor!='sqlite' and host not in local_hosts:
            warnings.append('Confirm that the database host is reachable without the internet.')
        cache_url=getattr(settings,'CACHE_URL','')
        if cache_url and urlparse(cache_url).hostname not in local_hosts|{'redis','uat-redis'}:
            warnings.append('Confirm that the authentication cache is available on the LAN.')
        warnings.append('Production MFA requires an independent factor available without internet, such as an approved LAN verification service. Same-browser LAN test codes are for controlled testing only.')
        checks['managed_encryption_configured']=bool(getattr(settings,'CORRESPONDENCE_KEY_PROVIDER',''))
        if getattr(settings,'CORRESPONDENCE_KEY_PROVIDER','')=='apps.correspondence.providers.VaultTransitProvider':
            checks['managed_encryption_configured']=all(getattr(settings,key,'') for key in ('CORRESPONDENCE_VAULT_URL','CORRESPONDENCE_VAULT_KEY','CORRESPONDENCE_VAULT_TOKEN_FILE'))
        if options['probe_keys']:
            try:
                import secrets
                from apps.correspondence.crypto import encrypt,decrypt
                sample=secrets.token_bytes(32)
                checks['managed_encryption_reachable']=decrypt(encrypt(sample,'outage-readiness-v1'),'outage-readiness-v1')==sample
            except Exception:checks['managed_encryption_reachable']=False
        if not checks['managed_encryption_configured']:
            warnings.append('Correspondence document creation is blocked until the managed encryption service is configured. For WAN outages, host it on the protected LAN.')
        core=all(checks[key] for key in ('database_reachable','authentication_cache_reachable','local_assets_present','media_directory_available'))
        self.stdout.write(json.dumps({'core_dependencies_ready':core,'checks':checks,'missing_assets':missing,'warnings':warnings,
            'scope':'Internet outage with server, database, LAN and power available. Does not certify every platform workflow.'},indent=2))
        if options['strict'] and not core:raise CommandError('Local outage dependencies are incomplete.')
