"""Add desktop distribution/UI to an existing Docker image without promoting other working changes.

Builds images only; use the existing Compose project to recreate its web service.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.run(args, check=True)


def patch(text, before, after):
    if after in text:
        return text
    if before not in text:
        raise RuntimeError('Expected desktop insertion point was absent; refusing to replace the existing file.')
    return text.replace(before, after, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('environment', choices=('uat', 'private'))
    options = parser.parse_args()
    package = ROOT / 'desktop' / 'dist' / 'PNG-Regulatory-Desktop.zip'
    if not package.is_file():
        raise RuntimeError('Run desktop/build.py on Windows before building Docker distribution.')
    image = 'regulatory-platform:' + options.environment
    backup = image + '-before-desktop-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    run('docker', 'tag', image, backup)
    context = Path(tempfile.mkdtemp(prefix='desktop-docker-', dir=ROOT / '.codex_tmp'))
    payload = context / 'payload'
    container = 'regulatory-desktop-build-' + uuid.uuid4().hex[:12]
    run('docker', 'create', '--name', container, '--entrypoint', '/bin/true', backup)
    existing = ('templates/base.html', 'templates/home.html', 'templates/accounts/login.html', 'NDOH_regulatory_bodies/urls.py')
    try:
        for name in existing:
            target = payload / name
            target.parent.mkdir(parents=True, exist_ok=True)
            run('docker', 'cp', container + ':/app/' + name, str(target))
    finally:
        run('docker', 'rm', container)
    for name in existing:
        path = payload / name
        text = path.read_text(encoding='utf-8')
        if name.endswith('urls.py'):
            text = patch(text, 'from . import health', 'from . import health\nfrom apps.common import desktop_views')
            text = patch(text, 'urlpatterns = [', """urlpatterns = [
    path('desktop/', desktop_views.desktop_setup, name='desktop_setup'),
    path('desktop/manifest.webmanifest', desktop_views.desktop_manifest, name='desktop_manifest'),
    path('desktop/download/windows/', desktop_views.desktop_download, name='desktop_download'),
    path('desktop-worker.js', desktop_views.desktop_service_worker, name='desktop_service_worker'),""")
        else:
            metadata = "{% include 'desktop/_metadata.html' %}"
            if metadata not in text:
                text = patch(text, '</head>', '    ' + metadata + '\n</head>')
            script = '<script src="{% static \'js/desktop-launch.js\' %}?v=20261110-1" defer></script>'
            if script not in text:
                text = patch(text, '</body>', script + '\n</body>')
            if name == 'templates/base.html' and 'data-desktop-setup' not in text:
                marker = '<ul class="navbar-nav ml-auto">'
                text = patch(text, marker, marker + """
            <li class="nav-item d-flex align-items-center">
                <a class="nav-link" href="{% url 'desktop_setup' %}" data-desktop-setup>Desktop app</a>
                <a class="nav-link d-none d-md-inline" href="#" data-desktop-open>Open in desktop app</a>
            </li>""")
            elif name != 'templates/base.html' and "desktop/_actions.html" not in text:
                text = patch(text, '</body>', "<div class=\"container py-3\">{% include 'desktop/_actions.html' %}</div>\n</body>")
        path.write_text(text, encoding='utf-8')
    for name in ('apps/common/desktop_views.py', 'static/js/desktop-launch.js', 'desktop/dist/PNG-Regulatory-Desktop.zip'):
        target = payload / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    for name in ('templates/desktop', 'static/desktop'):
        shutil.copytree(ROOT / name, payload / name, dirs_exist_ok=True)
    (context / 'Dockerfile').write_text(
        'FROM ' + backup + '\nCOPY --chown=appuser:appuser payload/ /app/\n', encoding='utf-8')
    run('docker', 'build', '--tag', image, str(context))
    print('Desktop-only image update built:', image)
    print('Previous image retained:', backup)
    print('No service was recreated by this script.')


if __name__ == '__main__':
    main()
