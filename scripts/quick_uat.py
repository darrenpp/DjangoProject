"""Launch a protected temporary Cloudflare URL for the isolated synthetic UAT."""
import argparse
import json
import re
import subprocess
import time
from urllib.parse import urlparse
import browser_uat as uat

OVERRIDE = uat.RUNTIME / 'quick-tunnel.compose.json'
URL_FILE = uat.RUNTIME / 'quick-public-url.txt'


def compose(*args, capture=False):
    return uat.run('docker', 'compose', '-f', str(uat.ROOT / 'compose.browser-uat.yaml'),
                   '-f', str(OVERRIDE), '--profile', 'quick', *args, capture=capture)


def launch(emails):
    if not emails or any(not re.fullmatch(r'[^@\s*]+@[^@\s*]+\.[^@\s*]+', email) for email in emails):
        raise RuntimeError('Supply explicit approved tester email addresses.')
    uat.configure()
    values = uat.read_env(uat.ROOT / '.env.browser-uat')
    if values.get('BROWSER_UAT_ACCESS_REQUIRED', '').lower() == 'true':
        raise RuntimeError('Named-tunnel Access is enabled; this helper will not disable it.')
    if values.get('DJANGO_SETTINGS_MODULE') != 'NDOH_regulatory_bodies.browser_uat' or values.get('DB_HOST') != 'browser-db':
        raise RuntimeError('Only the isolated browser UAT may use this launcher.')
    command = ['tunnel', '--no-autoupdate', '--protocol', 'http2', '--url', 'http://quick-proxy:8080']
    for email in dict.fromkeys(emails):
        command += ['--allowed-mail', email]
    OVERRIDE.write_text(json.dumps({'services': {'quick-tunnel': {'command': command}}}, indent=2), encoding='utf-8')
    compose('config', '--quiet')
    compose('up', '-d', '--wait', '--wait-timeout', '180', 'quick-proxy')
    compose('up', '-d', 'quick-tunnel')
    container = compose('ps', '-q', 'quick-tunnel', capture=True).stdout.strip()
    public_url = ''
    for attempt in range(60):
        logs = subprocess.run(['docker', 'logs', '--tail', '200', container], cwd=uat.ROOT, capture_output=True, text=True)
        matches = re.findall(r'https://[a-z0-9-]+\.trycloudflare\.com', logs.stdout + '\n' + logs.stderr)
        if matches:
            public_url = matches[-1]
            break
        if attempt in {0, 15, 30, 45}:
            print('Waiting for the protected Cloudflare temporary URL...', flush=True)
        time.sleep(1)
    if not public_url:
        raise RuntimeError('Cloudflare did not allocate a URL. Check quick-tunnel logs.')
    hostname = urlparse(public_url).hostname
    if not hostname or not re.fullmatch(r'[a-z0-9-]+\.trycloudflare\.com', hostname):
        raise RuntimeError('Unexpected Quick Tunnel hostname.')
    hosts = [v for v in values['ALLOWED_HOSTS'].split(',') if not v.endswith('.trycloudflare.com')]
    origins = [v for v in values['CSRF_TRUSTED_ORIGINS'].split(',') if not v.endswith('.trycloudflare.com')]
    values['ALLOWED_HOSTS'] = ','.join(dict.fromkeys(hosts + [hostname]))
    values['CSRF_TRUSTED_ORIGINS'] = ','.join(dict.fromkeys(origins + [public_url]))
    uat.write_env(uat.ROOT / '.env.browser-uat', values)
    uat.compose('up', '-d', '--wait', '--wait-timeout', '300', 'web', 'worker')
    compose('exec', '-T', 'quick-proxy', 'nginx', '-t')
    compose('exec', '-T', 'quick-proxy', 'nginx', '-s', 'reload')
    uat.compose('exec', '-T', 'proxy', 'nginx', '-s', 'reload')
    URL_FILE.write_text(public_url + '\n', encoding='utf-8')
    print('Protected remote UAT: ' + public_url, flush=True)
    print('Allowed emails: ' + ', '.join(dict.fromkeys(emails)), flush=True)
    print('Temporary URL: rerun this launcher if the tunnel restarts and its address changes.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'status', 'stop'])
    parser.add_argument('--allowed-email', action='append', default=[])
    args = parser.parse_args()
    if args.action == 'start':
        launch(args.allowed_email)
    elif args.action == 'stop':
        compose('stop', 'quick-tunnel')
    else:
        compose('ps')
        if URL_FILE.exists():
            print(URL_FILE.read_text().strip())


if __name__ == '__main__':
    main()
