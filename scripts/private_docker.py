"""Configure private Docker hosting without printing or embedding credentials."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / '.env.docker'
COMPOSE = ['docker', 'compose', '-f', str(ROOT / 'compose.private.yaml')]


def compose(*args, capture=False, input_text=None):
    return subprocess.run(
        [*COMPOSE, *args], cwd=ROOT, check=True, text=True,
        capture_output=capture, input=input_text,
    )


def read_environment():
    # env_file uses Compose's raw format: do not expand dollar signs or quotes.
    values = {}
    for line in ENV_FILE.read_text(encoding='utf-8').splitlines():
        if line.strip() and not line.lstrip().startswith('#'):
            key, separator, value = line.partition('=')
            if not separator:
                raise ValueError('Invalid entry in .env.docker')
            values[key] = value
    return values


def save_environment(values):
    for key, value in values.items():
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', key) or any(c in value for c in '\r\n'):
            raise ValueError('Invalid environment key or multiline value')
    temporary = ENV_FILE.with_name('.env.docker.tmp')
    temporary.write_text(''.join(f'{k}={v}\n' for k, v in values.items()), encoding='utf-8')
    os.replace(temporary, ENV_FILE)


def configure_gmail():
    values = read_environment()
    print('Gmail setup requires a Google app password (16 letters).')
    print('Enable Google 2-Step Verification, then create one at https://myaccount.google.com/apppasswords')
    current_address = values.get('EMAIL_HOST_USER', '')
    prompt = f'Gmail / Workspace sender email [{current_address}]: ' if current_address else 'Gmail / Workspace sender email: '
    address = input(prompt).strip() or current_address
    if not re.fullmatch(r'[^\s@\\]+@[^\s@\\]+\.[^\s@\\]+', address):
        raise ValueError('Enter the complete email address without spaces or a backslash before @')
    password = getpass.getpass('16-letter Google app password (hidden; not your normal Gmail password): ').replace(' ', '')
    if not re.fullmatch(r'[a-zA-Z]{16}', password):
        raise ValueError('Nothing was saved. Create a 16-letter app password at https://myaccount.google.com/apppasswords, then rerun configure-gmail.')
    print('Checking Gmail authentication; no email will be sent...')
    connection = None
    try:
        connection = smtplib.SMTP('smtp.gmail.com', 587, timeout=15)
        connection.ehlo()
        connection.starttls(context=ssl.create_default_context())
        connection.ehlo()
        connection.user = address
        connection.password = password
        # One challenge-response attempt preserves Gmail's useful error code.
        # SMTP.login() may obscure that error when it tries another mechanism.
        connection.auth('LOGIN', connection.auth_login, initial_response_ok=False)
    except smtplib.SMTPAuthenticationError as error:
        raise ValueError(
            f'Nothing was saved: Google rejected authentication (SMTP {error.smtp_code}). '
            'Create a fresh app password under this exact sender account, copy its generated value, and try again.'
        ) from None
    except (OSError, smtplib.SMTPException) as error:
        raise ValueError(f'Nothing was saved: Gmail connection failed ({type(error).__name__}).') from None
    finally:
        if connection is not None:
            connection.close()
    values.update(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp.gmail.com', EMAIL_PORT='587', EMAIL_USE_TLS='True',
        EMAIL_USE_SSL='False', EMAIL_HOST_USER=address, EMAIL_HOST_PASSWORD=password,
        DEFAULT_FROM_EMAIL=address,
    )
    save_environment(values)
    print('Gmail authentication passed. Credentials saved locally in ignored .env.docker. No email was sent.')


def status():
    result = compose('exec', '-T', 'tailscale', 'tailscale', 'status', '--json', capture=True)
    return json.loads(result.stdout)


def test_email(recipient):
    if not recipient:
        raise ValueError('Specify the intended recipient with --recipient EMAIL. This sends one real email.')
    compose('exec', '-T', 'web', 'python', '-', recipient, input_text='''
import django
import smtplib
import sys
django.setup()
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
recipient = sys.argv[1]
try:
    validate_email(recipient)
    count = send_mail(
        'Regulatory platform email delivery test',
        'This is the requested email delivery test from the regulatory platform. '
        'If you receive it, return to the private site and sign in to request your actual security verification code. '
        'This test message contains no login code.',
        settings.DEFAULT_FROM_EMAIL,
        [recipient],
        fail_silently=False,
    )
except ValidationError:
    print('Invalid recipient address.', file=sys.stderr)
    sys.exit(1)
except smtplib.SMTPAuthenticationError as error:
    print(f'Google rejected sender authentication (SMTP {error.smtp_code}); test email was not sent.', file=sys.stderr)
    sys.exit(1)
except (OSError, smtplib.SMTPException) as error:
    print(f'Test email failed ({type(error).__name__}); delivery is not confirmed.', file=sys.stderr)
    sys.exit(1)
if count != 1:
    print('SMTP did not confirm acceptance of the test email.', file=sys.stderr)
    sys.exit(1)
print('SMTP accepted one test email. Check the recipient inbox and spam folder to confirm delivery.')
''')


def activate():
    state = status()
    if state.get('BackendState') != 'Running':
        if state.get('AuthURL'):
            print('Sign in to Tailscale:', state['AuthURL'])
        raise ValueError('Tailscale sign-in is required before enabling private access')
    hostname = state.get('Self', {}).get('DNSName', '').rstrip('.')
    if not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.ts\.net', hostname):
        raise ValueError('No valid Tailscale HTTPS hostname is available')
    values = read_environment()
    if not all(values.get(k) for k in ('EMAIL_HOST_USER', 'EMAIL_HOST_PASSWORD', 'DEFAULT_FROM_EMAIL')):
        raise ValueError('First run: python scripts/private_docker.py configure-gmail')
    values['ALLOWED_HOSTS'] = f'localhost,127.0.0.1,{hostname}'
    values['CSRF_TRUSTED_ORIGINS'] = f'https://{hostname}'
    save_environment(values)
    compose('up', '-d', '--no-deps', '--wait', '--wait-timeout', '180', 'web')
    # Authenticate only; delivering a test email requires an explicit recipient.
    compose('exec', '-T', 'web', 'python', '-', input_text='''
import django
import smtplib
import sys
django.setup()
from django.core.mail import get_connection
try:
    connection = get_connection()
    connection.open()
    connection.close()
except smtplib.SMTPAuthenticationError as error:
    print(f'Gmail rejected authentication (SMTP {error.smtp_code}). Check the sender spelling and create an app password for that exact Google account.', file=sys.stderr)
    sys.exit(1)
except smtplib.SMTPServerDisconnected:
    print('Gmail closed the connection during authentication. Check the sender spelling and its Google app password, then rerun configure-gmail.', file=sys.stderr)
    sys.exit(1)
except (OSError, smtplib.SMTPException) as error:
    print(f'SMTP connection failed ({type(error).__name__}). No email was sent.', file=sys.stderr)
    sys.exit(1)
print('SMTP authentication passed; no email sent.')
''')
    compose('exec', '-T', 'web', 'python', 'manage.py', 'check_production_readiness')
    compose('exec', '-T', 'tailscale', 'tailscale', 'serve', '--bg', '--https=443', 'http://127.0.0.1:8000')
    print(f'Private platform URL: https://{hostname}/')
    print('Share this Tailscale machine only with the intended users and retain individual platform logins.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('configure-gmail', 'activate', 'status', 'disable', 'test-email'))
    parser.add_argument('--recipient', help='Recipient for test-email; sends one real email')
    args = parser.parse_args()
    if args.action == 'configure-gmail':
        configure_gmail()
    elif args.action == 'activate':
        activate()
    elif args.action == 'test-email':
        test_email(args.recipient)
    elif args.action == 'disable':
        compose('exec', '-T', 'tailscale', 'tailscale', 'serve', 'reset')
    else:
        compose('ps')
        state = status()
        print('Tailscale:', state.get('BackendState', 'Unknown'))
        print('Hostname:', state.get('Self', {}).get('DNSName', 'not assigned'))
        if state.get('AuthURL'):
            print('Sign-in URL:', state['AuthURL'])
        compose('exec', '-T', 'tailscale', 'tailscale', 'serve', 'status')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        # Avoid printing command arguments or environment values on failure.
        if isinstance(exc, subprocess.CalledProcessError):
            print(f'Docker command failed with exit code {exc.returncode}.', file=sys.stderr)
        else:
            print(str(exc), file=sys.stderr)
        sys.exit(1)
