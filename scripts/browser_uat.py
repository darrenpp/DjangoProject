"""Manage the isolated browser UAT stack; no live-data cloning or tunnel guessing."""
import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'.codex_tmp'/'browser-uat'
COMPOSE=['docker','compose','-f',str(ROOT/'compose.browser-uat.yaml')]

def run(*args,code=None,capture=False):
    return subprocess.run(args,cwd=ROOT,input=code,text=True,check=True,capture_output=capture)

def compose(*args,**kwargs):return run(*COMPOSE,*args,**kwargs)

def read_env(path):
    return dict(line.split('=',1) for line in path.read_text().splitlines() if line and not line.startswith('#') and '=' in line)

def write_env(path,values):
    path.write_text(''.join(f'{key}={value}\n' for key,value in values.items()),encoding='utf-8')
    os.chmod(path,0o600)

def configure():
    RUNTIME.mkdir(parents=True,exist_ok=True)
    target=ROOT/'.env.browser-uat'
    database=ROOT/'.env.browser-uat-db'
    if not target.exists():
        volume_exists=subprocess.run(['docker','volume','inspect','regulatory-browser-uat_database'],cwd=ROOT,capture_output=True).returncode==0
        if volume_exists:raise RuntimeError('Existing UAT database volume found without app configuration. Restore the original configuration; no credentials were changed.')
        if database.exists():raise RuntimeError('Existing database credentials found without app configuration. Restore configuration rather than rotating passwords.')
        password=secrets.token_urlsafe(48)
        write_env(target,{
            'DJANGO_SETTINGS_MODULE':'NDOH_regulatory_bodies.browser_uat','DJANGO_DEBUG':'False','DEBUG':'False',
            'SECRET_KEY':secrets.token_urlsafe(64),'ALLOWED_HOSTS':'localhost,127.0.0.1',
            'CSRF_TRUSTED_ORIGINS':'https://localhost:8443,https://127.0.0.1:8443',
            'DATABASE_ENGINE':'postgresql','DB_HOST':'browser-db','DB_PORT':'5432','DB_NAME':'regulatory_browser_uat',
            'DB_USER':'regulatory_browser_uat','DB_PASSWORD':password,'USE_HTTPS':'True','SECURE_PROXY_SSL_HEADER':'True',
            'SECURE_SSL_REDIRECT':'True','SESSION_COOKIE_SECURE':'True','CSRF_COOKIE_SECURE':'True',
            'AUTH_RATE_LIMIT_ENABLED':'True','CACHE_URL':'redis://browser-redis:6379/1',
            'CELERY_BROKER_URL':'redis://browser-redis:6379/0','CELERY_RESULT_BACKEND':'redis://browser-redis:6379/0',
            'PLATFORM_DEPLOYMENT_MODE':'online','PLATFORM_AUTO_SYNC_ENABLED':'False','MEDIA_ROOT':'/app/media',
            'BACKUP_ROOT':'/app/backups','EMAIL_BACKEND':'django.core.mail.backends.filebased.EmailBackend',
            'EMAIL_FILE_PATH':'/app/private_collections/uat-mail','DEFAULT_FROM_EMAIL':'uat@regulatory.example.test',
            'AI_ASSISTANT_RAG_VECTOR_BACKEND':'local_json','BROWSER_UAT_ACCESS_REQUIRED':'false'})
        write_env(database,{'POSTGRES_DB':'regulatory_browser_uat','POSTGRES_USER':'regulatory_browser_uat','POSTGRES_PASSWORD':password})
    if not database.exists():raise RuntimeError('Database configuration is missing; do not rotate credentials for existing volumes.')
    if not (RUNTIME/'tls.key').exists():
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'NDOH local Docker UAT')])
        now=datetime.now(timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'),x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),critical=False)
            .sign(key,hashes.SHA256()))
        (RUNTIME/'tls.key').write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        os.chmod(RUNTIME/'tls.key',0o600)
        (RUNTIME/'tls.crt').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (RUNTIME/'cloudflare-token').touch(exist_ok=True)
    gate=RUNTIME/'public-access.conf'
    if not gate.exists():
        gate.write_text('default_type text/plain;\nreturn 503 \"Remote UAT is awaiting Cloudflare Access configuration.\\n\";\n',encoding='utf-8')
    print('Isolated UAT configuration retained/generated. No live records or existing service settings changed.')

def ensure_runtime():
    image='regulatory-platform:browser-uat-runtime'
    exists=subprocess.run(['docker','image','inspect',image],cwd=ROOT,capture_output=True).returncode==0
    if not exists:
        run('docker','build','-f','docker/Dockerfile','-t',image,'.')
    rows=[line.strip() for line in (ROOT/'requirements.txt').read_text().splitlines() if line.strip() and not line.startswith('#')]
    verifier="""import importlib.metadata as m,json,sys
from packaging.requirements import Requirement
bad=[]
for line in json.loads(sys.stdin.read()):
    r=Requirement(line)
    try: version=m.version(r.name)
    except m.PackageNotFoundError: bad.append(r.name+' missing'); continue
    if not r.specifier.contains(version): bad.append(r.name+' '+version+' does not match '+str(r.specifier))
print(json.dumps(bad))
"""
    result=run('docker','run','--rm','-i','--entrypoint','python',image,'-c',verifier,code=json.dumps(rows),capture=True)
    bad=json.loads(result.stdout)
    if bad:raise RuntimeError('Rebuild the runtime with docker/Dockerfile before continuing: '+', '.join(bad))
    print('Docker runtime matches every pinned project requirement.')

def start(build):
    configure()
    compose('config','--quiet')
    if build:
        ensure_runtime()
        compose('build','web')
    compose('up','-d','--wait','--wait-timeout','120','browser-db','browser-redis')
    compose('run','--rm','--no-deps','-T','--entrypoint','python','web','-',code="""
import os
from pathlib import Path
for name in ['media','private_collections','backups']:
    root=Path('/app')/name
    root.mkdir(exist_ok=True)
    if not os.access(root,os.W_OK): raise RuntimeError("UAT storage is not writable by the app user.")
""")
    compose('run','--rm','--no-deps','-T','--entrypoint','python','web','manage.py','migrate','--noinput')
    compose('up','-d','--wait','--wait-timeout','300','web','worker','proxy')
    compose('exec','-T','proxy','nginx','-s','reload')
    print('Local isolated UAT: https://localhost:8443/ (local self-signed certificate). No public tunnel started.')

def seed():
    credentials_file=RUNTIME/'test-accounts.json'
    if credentials_file.exists():
        print('Existing tester credentials retained at '+str(credentials_file));return
    accounts=[{'username':'browser_uat_admin','password':secrets.token_urlsafe(18),'role':'admin'},
        {'username':'browser_uat_graduand','password':secrets.token_urlsafe(18),'role':'graduand'}]
    compose('exec','-T','web','python','-',code="""
import django
django.setup()
from django.conf import settings
from django.contrib.auth import get_user_model
assert settings.DATABASES['default']['HOST']=='browser-db' and settings.DATABASES['default']['NAME']=='regulatory_browser_uat'
U=get_user_model()
accounts="""+repr(accounts)+"""
from django.db import transaction
with transaction.atomic():
    if U.objects.filter(username__in=[a['username'] for a in accounts]).exists():
        raise RuntimeError('Tester name already exists. No password reset or elevation performed.')
    for account in accounts:
        if account['role']=='admin':
            U.objects.create_superuser(username=account['username'],password=account['password'],role='admin',email='admin@example.invalid',first_name='UAT',last_name='Administrator')
        else:
            U.objects.create_user(username=account['username'],password=account['password'],role='graduand',email='graduand@example.invalid',first_name='UAT',last_name='Graduand')
print('Two synthetic UAT accounts created; no health records copied.')
""")
    credentials_file.write_text(json.dumps(accounts,indent=2),encoding='utf-8');os.chmod(credentials_file,0o600)
    print('New test credentials saved locally: '+str(credentials_file))

def publish(args):
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',args.hostname) or '.' not in args.hostname:
        raise RuntimeError('Use the exact public hostname you control.')
    if not re.fullmatch(r'[a-z0-9-]+',args.team) or not args.audience.strip():raise RuntimeError('Supply the Access team and application AUD.')
    token=Path(args.token_file).read_text().strip()
    if not token or any(c.isspace() for c in token):raise RuntimeError('The local token file is empty or malformed.')
    values=read_env(ROOT/'.env.browser-uat')
    values['ALLOWED_HOSTS']='localhost,127.0.0.1,'+args.hostname
    values['CSRF_TRUSTED_ORIGINS']='https://localhost:8443,https://127.0.0.1:8443,https://'+args.hostname
    values['BROWSER_UAT_ACCESS_REQUIRED']='true'
    values['BROWSER_UAT_ACCESS_TEAM']=args.team
    values['BROWSER_UAT_ACCESS_AUD']=args.audience
    write_env(ROOT/'.env.browser-uat',values)
    (RUNTIME/'cloudflare-token').write_text(token,encoding='utf-8');os.chmod(RUNTIME/'cloudflare-token',0o600)
    compose('up','-d','--wait','--wait-timeout','300','web','worker','proxy')
    (RUNTIME/'public-access.conf').write_text('# Access JWT is enforced by the Django origin.\n',encoding='utf-8')
    compose('exec','-T','proxy','nginx','-t')
    compose('exec','-T','proxy','nginx','-s','reload')
    compose('--profile','public','up','-d','cloudflared')
    print('Connector started for https://'+args.hostname+'/; verify Access email allow-list and remote-device login before sharing.')

def doctor(hostname):
    import base64
    import socket
    import ssl
    import urllib.request
    values=read_env(ROOT/'.env.browser-uat')
    token=(RUNTIME/'cloudflare-token').read_text().strip()
    token_id=''
    try:token_id=json.loads(base64.b64decode(token+'='*(-len(token)%4))).get('t','')
    except Exception:pass
    checks={'hostname':hostname,'tunnel_token_present':bool(token),'tunnel_id':token_id,
        'hostname_allowed':hostname in values.get('ALLOWED_HOSTS','').split(','),
        'https_csrf_origin_allowed':'https://'+hostname in values.get('CSRF_TRUSTED_ORIGINS','').split(','),
        'access_required':values.get('BROWSER_UAT_ACCESS_REQUIRED','').lower()=='true',
        'access_team_configured':bool(values.get('BROWSER_UAT_ACCESS_TEAM')),
        'access_audience_configured':bool(values.get('BROWSER_UAT_ACCESS_AUD'))}
    try:checks['public_dns_addresses']=sorted({item[4][0] for item in socket.getaddrinfo(hostname,443)})
    except OSError:checks['public_dns_addresses']=[]
    try:
        context=ssl.create_default_context(cafile=str(RUNTIME/'tls.crt'))
        with urllib.request.urlopen('https://localhost:8443/health/ready/',context=context,timeout=5) as response:
            checks['local_https_healthy']=response.status==200
    except Exception:checks['local_https_healthy']=False
    gate=RUNTIME/'public-access.conf'
    checks['public_setup_gate_active']=gate.exists() and 'return 503' in gate.read_text()
    result=compose('ps','-q','cloudflared',capture=True)
    container=result.stdout.strip()
    checks['connector_running']=False
    checks['connector_registered_observed']=False
    if container:
        inspect=run('docker','inspect',container,capture=True)
        state=json.loads(inspect.stdout)[0]
        checks['connector_running']=state['State']['Running']
        checks['connector_on_uat_network']='regulatory-browser-uat_tunnel' in state['NetworkSettings']['Networks']
        logs=subprocess.run(['docker','logs','--tail','120',container],cwd=ROOT,text=True,capture_output=True)
        checks['connector_registered_observed']='Registered tunnel connection' in logs.stdout+logs.stderr
    ready=bool(checks['public_dns_addresses']) and all(checks[key] for key in ('local_https_healthy','connector_running','connector_registered_observed','hostname_allowed','https_csrf_origin_allowed','access_required','access_team_configured','access_audience_configured')) and not checks['public_setup_gate_active']
    print(json.dumps({'remote_configuration_ready':ready,'checks':checks},indent=2))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('configure')
    start_args=sub.add_parser('start');start_args.add_argument('--build',action='store_true')
    sub.add_parser('seed');sub.add_parser('status')
    diagnostic=sub.add_parser('doctor');diagnostic.add_argument('--hostname',default='www.regulatory-ndoh.com')
    public=sub.add_parser('publish');public.add_argument('--hostname',required=True);public.add_argument('--token-file',required=True)
    public.add_argument('--team',required=True);public.add_argument('--audience',required=True)
    args=parser.parse_args()
    if args.action=='configure':configure()
    elif args.action=='start':start(args.build)
    elif args.action=='seed':seed()
    elif args.action=='publish':publish(args)
    elif args.action=='doctor':doctor(args.hostname)
    else:compose('ps')

if __name__=='__main__':main()
