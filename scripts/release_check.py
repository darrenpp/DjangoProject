"""Run repeatable application gates without changing live data or sending email."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='NDOH_regulatory_bodies.test_settings')
    commands = [
        [sys.executable, '-m', 'pip', 'check'],
        [sys.executable, 'manage.py', 'check'],
        [sys.executable, 'manage.py', 'makemigrations', '--check', '--dry-run'],
        [sys.executable, 'manage.py', 'test', '--noinput'],
    ]
    for command in commands:
        print('Running: ' + ' '.join(command), flush=True)
        result = subprocess.run(command, cwd=ROOT, env=env)
        if result.returncode:
            return result.returncode
    print('Application checks passed. Deployment readiness and operational sign-off remain separate gates.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
