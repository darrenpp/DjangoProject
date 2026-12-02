"""Desktop distribution and install metadata, independent of deployment origin."""
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@require_safe
def desktop_setup(request):
    return render(request, 'desktop/setup.html')


@require_safe
def desktop_manifest(request):
    office = request.GET.get('office', '')
    names = {'medical': 'PNG Medical Board', 'nursing': 'PNG Nursing Council'}
    name = names.get(office, 'PNG Regulatory Platform')
    start = {
        'medical': '/accounts/medical-board/staff/login/',
        'nursing': '/accounts/nursing-council/staff/login/',
    }.get(office, '/')
    response = JsonResponse({
        'id': '/desktop/app/' + (office if office in names else 'platform'),
        'name': name, 'short_name': name, 'description': 'PNG regulatory workforce desktop workspace',
        'start_url': start, 'scope': '/', 'display': 'standalone',
        'background_color': '#f3f5f4', 'theme_color': '#18324a',
        'icons': [
            {'src': static('desktop/icon-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('desktop/icon-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
        ],
    }, content_type='application/manifest+json')
    response['Cache-Control'] = 'no-cache'
    return response


@require_safe
@never_cache
def desktop_download(request):
    package = Path(settings.BASE_DIR) / 'desktop' / 'dist' / 'PNG-Regulatory-Desktop.zip'
    if not package.is_file():
        raise Http404('Desktop package is not built on this server yet. Ask the platform administrator for the installer.')
    return FileResponse(package.open('rb'), as_attachment=True, filename=package.name, content_type='application/zip')


@require_safe
def desktop_service_worker(request):
    # Network-only: never cache staff pages, documents, credentials or API data.
    script = """self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
"""
    response = HttpResponse(script, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response
