"""Manage the isolated UAT copy without changing live records or SMTP settings."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ['docker', 'compose', '-f', str(ROOT / 'compose.uat.yaml')]


def run(*args, code=None, capture=False):
    return subprocess.run(args, cwd=ROOT, input=code, text=True, check=True, capture_output=capture)


def compose(*args, **kwargs):
    return run(*COMPOSE, *args, **kwargs)


def read_env(path):
    result = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, sep, value = line.partition('=')
        if sep and not key.startswith('#'):
            result[key] = value
    return result


def write_env(path, values):
    path.write_text(''.join(f'{key}={value}\n' for key, value in values.items()), encoding='utf-8')


def configure():
    target = ROOT / '.env.uat'
    if target.exists():
        print('Existing UAT configuration retained.')
        return
    source = read_env(ROOT / '.env.docker')
    password = secrets.token_urlsafe(48)
    values = {
        'DJANGO_SETTINGS_MODULE': 'NDOH_regulatory_bodies.uat',
        'DJANGO_DEBUG': 'False', 'DEBUG': 'False',
        'SECRET_KEY': secrets.token_urlsafe(64),
        'ALLOWED_HOSTS': source['ALLOWED_HOSTS'],
        'CSRF_TRUSTED_ORIGINS': source['CSRF_TRUSTED_ORIGINS'],
        'DATABASE_ENGINE': 'postgresql', 'DB_NAME': 'regulatory_uat',
        'DB_HOST': 'uat-db', 'DB_PORT': '5432',
        'DB_USER': 'regulatory_uat', 'DB_PASSWORD': password,
        'USE_HTTPS': 'True', 'SECURE_PROXY_SSL_HEADER': 'True',
        'TRUSTED_PROXY_IPS': '127.0.0.1,::1',
        'REQUIRE_STAFF_MFA': 'False', 'AUTH_RATE_LIMIT_ENABLED': 'True',
        'CACHE_URL': 'redis://uat-redis:6379/1',
        'CELERY_BROKER_URL': 'redis://uat-redis:6379/0',
        'CELERY_RESULT_BACKEND': 'redis://uat-redis:6379/0',
        'PLATFORM_DEPLOYMENT_MODE': 'online', 'PLATFORM_AUTO_SYNC_ENABLED': 'False',
        'MEDIA_ROOT': '/app/media', 'BACKUP_ROOT': '/app/backups',
        'EMAIL_BACKEND': 'django.core.mail.backends.filebased.EmailBackend',
        'AI_ASSISTANT_RAG_VECTOR_BACKEND': 'local_json',
    }
    write_env(ROOT / '.env.uat-db', {
        'POSTGRES_USER': 'regulatory_uat', 'POSTGRES_DB': 'regulatory_uat',
        'POSTGRES_PASSWORD': password,
    })
    write_env(target, values)
    print('Separate UAT credentials saved in ignored environment files. No live secrets copied.')


def clone():
    compose('up', '-d', '--wait', 'uat-db', 'uat-redis')
    tables = compose('exec', '-T', 'uat-db', 'psql', '-U', 'regulatory_uat', '-d', 'regulatory_uat',
                     '-Atc', "SELECT count(*) FROM pg_tables WHERE schemaname='public'", capture=True)
    if tables.stdout.strip() != '0':
        raise ValueError('UAT database is not empty. Refusing to overwrite test work.')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    filename = f'uat-copy-{stamp}.dump'
    source_path = '/app/backups/' + filename
    run('docker', 'exec', '-i', 'regulatory-private-web-1', 'python', '-', code=f'''
import os, subprocess, django
django.setup()
from django.conf import settings
db = settings.DATABASES['default']
env = os.environ.copy()
env['PGPASSWORD'] = db['PASSWORD']
subprocess.run(['pg_dump', '--format=custom', '--no-owner', '--no-acl',
    '--host', db['HOST'], '--port', str(db['PORT']), '--username', db['USER'],
    '--dbname', db['NAME'], '--file', {source_path!r}], env=env, check=True)
print('Consistent source database snapshot created.')
''')
    db_container = compose('ps', '-q', 'uat-db', capture=True).stdout.strip()
    run('docker', 'cp', str(ROOT / 'backups' / filename), f'{db_container}:/tmp/uat-source.dump')
    compose('exec', '-T', 'uat-db', 'pg_restore', '--exit-on-error', '--no-owner', '--no-acl',
            '-U', 'regulatory_uat', '-d', 'regulatory_uat', '/tmp/uat-source.dump')
    compose('exec', '-T', 'uat-db', 'rm', '/tmp/uat-source.dump')
    mounts = []
    for name in ('media', 'private', 'notebooks', 'backups'):
        run('docker', 'volume', 'create', f'regulatory-uat_{name}', capture=True)
        mounts += ['--mount', f'type=volume,source=regulatory-uat_{name},target=/target-{name}']
    run('docker', 'run', '--rm', '-i', '--network', 'none', '--user', '0',
        '--volumes-from', 'regulatory-private-web-1:ro', *mounts,
        '--entrypoint', 'python', 'regulatory-platform:uat', '-', code='''
import os, shutil
from pathlib import Path
for name, source in [('media','media'), ('private','private_collections'), ('notebooks','notebooks')]:
    shutil.copytree('/app/' + source, '/target-' + name, dirs_exist_ok=True)
    print('Copied', name, flush=True)
for name in ('media', 'private', 'notebooks', 'backups'):
    root = Path('/target-' + name)
    os.chown(root, 1000, 1000)
    for item in root.rglob('*'):
        os.chown(item, 1000, 1000)
print('UAT storage copied into independent volumes.')
''')
    compose('run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'web', '-', code='''
import django
django.setup()
from django.conf import settings
from django.contrib.sessions.models import Session
from django.contrib.auth import get_user_model
from django.utils import timezone
from apps.accounts.models import UserMFAChallenge, LocalPasswordResetRequest
from apps.notifications.models import InboundEmailMailbox
assert settings.PLATFORM_IS_UAT and settings.DATABASES['default']['HOST'] == 'uat-db'
Session.objects.all().delete()
UserMFAChallenge.objects.all().update(expires_at=timezone.now())
LocalPasswordResetRequest.objects.filter(status__in=['pending', 'approved']).update(status='expired')
InboundEmailMailbox.objects.all().update(is_active=False)
print('Copied accounts:', get_user_model().objects.count())
print('UAT sessions cleared, old verification/reset codes expired, mailbox polling disabled.')
''')
    print('UAT copy complete. Live records and passwords were not changed.')


def activate():
    compose('up', '-d', '--wait', '--wait-timeout', '180', 'web')
    compose('exec', '-T', 'web', 'python', '-', code='''
import django
django.setup()
from django.conf import settings
assert settings.PLATFORM_IS_UAT
assert not settings.REQUIRE_STAFF_MFA
assert settings.DATABASES['default']['HOST'] == 'uat-db'
assert settings.EMAIL_BACKEND == 'django.core.mail.backends.filebased.EmailBackend'
print('Isolated UAT settings verified.')
''')
    run('docker', 'exec', 'regulatory-private-tailscale-1', 'tailscale', 'serve',
        '--bg', '--https=443', 'http://127.0.0.1:8001')
    print('Private HTTPS now serves UAT. Approved users can sign in with their existing username and password.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['configure', 'clone', 'activate', 'status'])
    args = parser.parse_args()
    if args.action == 'status':
        compose('ps')
        run('docker', 'exec', 'regulatory-private-tailscale-1', 'tailscale', 'serve', 'status')
    else:
        globals()[args.action]()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error) if isinstance(error, ValueError) else 'Docker action failed; see command output.')
