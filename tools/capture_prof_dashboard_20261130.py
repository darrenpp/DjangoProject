"""Read-only current dashboard captures and aggregate evidence for Prof. Rumsey."""
import json
import mimetypes
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.test import RequestFactory, override_settings
from django.urls import resolve
from django.utils import timezone
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / 'docs/prof_rumsey_dashboard_update_20261130'
OUT.mkdir(exist_ok=True)
NOW = datetime.now(ZoneInfo('Pacific/Port_Moresby')).isoformat()
REFERENCE = NOW[:10]
timezone.activate(ZoneInfo('Pacific/Port_Moresby'))
user = get_user_model().objects.filter(role='admin', is_active=True, is_superuser=True).first()
assert user, 'An existing authorised administrator is required.'
factory = RequestFactory()


def response_for(path):
    request = factory.get(path, HTTP_HOST='capture.local')
    request.user = user
    request.session = {}
    request._messages = FallbackStorage(request)
    request.resolver_match = resolve(urlparse(path).path)
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION READ ONLY')
        with override_settings(ALLOWED_HOSTS=['capture.local', 'testserver']):
            response = request.resolver_match.func(request, **request.resolver_match.kwargs)
            if hasattr(response, 'render'):
                response.render()
    assert response.status_code == 200, (path, response.status_code)
    return response


dashboard = response_for('/dashboard/')
keys = ['dashboard_scope', 'medical_count', 'nursing_count', 'midwife_count', 'allied_count', 'chw_count',
        'nurse_aide_count', 'graduand_count', 'facility_count', 'institution_count', 'reference_breakdown', 'scoped_kpis']
evidence = {'captured_at_png': NOW, 'dashboard': {key: dashboard.context_data.get(key) for key in keys},
            'office_metrics': {}, 'screenshots': [],
            'method': 'Current Django views and current local database, using an existing authorised administrator in read-only transactions. Browser rendered with local static assets; no production-session capture or external transmission.'}
pages = {'/dashboard/': dashboard}
for scope in ['nursing', 'medical']:
    pages[f'/dashboard/data-processing/?scope={scope}&as_of={REFERENCE}'] = response_for(f'/dashboard/data-processing/?scope={scope}&as_of={REFERENCE}')
    metric_response = response_for(f'/dashboard/analytics/metrics/?scope={scope}&as_of={REFERENCE}')
    payload = json.loads(metric_response.content)
    pages[f'/dashboard/analytics/metrics/?scope={scope}'] = metric_response
    for endpoint in ['views', 'snapshots']:
        path = f'/dashboard/analytics/{endpoint}/?scope={scope}'
        pages[path] = response_for(path)
    evidence['office_metrics'][scope] = payload

(OUT / 'aggregate_evidence.json').write_text(json.dumps(evidence, cls=DjangoJSONEncoder, indent=2), encoding='utf-8')

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, channel='chrome')
    page = browser.new_page(viewport={'width': 2560, 'height': 1600}, device_scale_factor=1)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))

    def serve(route):
        parsed = urlparse(route.request.url)
        path = parsed.path + ('?' + parsed.query if parsed.query else '')
        if parsed.netloc == 'capture.local' and parsed.path == '/dashboard/analytics/metrics/':
            scope = parse_qs(parsed.query).get('scope', [''])[0]
            response = pages[f'/dashboard/analytics/metrics/?scope={scope}']
            route.fulfill(status=response.status_code, body=response.content, content_type='application/json')
            return
        if parsed.netloc == 'capture.local' and path in pages:
            response = pages[path]
            route.fulfill(status=response.status_code, body=response.content,
                          content_type=response.get('Content-Type', 'text/html'))
            return
        if parsed.netloc == 'capture.local' and parsed.path.startswith('/static/'):
            relative = parsed.path.removeprefix('/static/')
            for root in [BASE / 'static', BASE / 'staticfiles']:
                file = (root / relative).resolve()
                if file.is_relative_to(root.resolve()) and file.is_file():
                    route.fulfill(path=str(file), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
                    return
        route.fulfill(status=404, body='')

    page.route('**/*', serve)
    page.goto('http://capture.local/dashboard/', wait_until='domcontentloaded')
    page.wait_for_timeout(700)
    guide = page.get_by_role('button', name=re.compile('Got it', re.I))
    if guide.count() and guide.first.is_visible():
        guide.first.click()
        page.wait_for_timeout(300)
    shell = page.locator('.gov-dashboard-shell')
    start = shell.bounding_box()
    end = page.locator('.gov-search-panel').first.bounding_box()
    assert start and end
    height = end['y'] + end['height'] - start['y'] + 16
    page.set_viewport_size({'width': 2560, 'height': max(1600, int(start['y'] + height + 400))})
    page.screenshot(path=str(OUT / '01_Current_General_Dashboard.png'), clip={'x': start['x'], 'y': start['y'], 'width': start['width'], 'height': height})
    cards = []
    for card in page.locator('.gov-dashboard-shell > .row.g-4').first.locator('.card-body').all():
        cards.append({'label': card.locator('.card-title').inner_text(), 'value': card.locator('.card-text').inner_text()})
    evidence['dashboard_display_cards'] = cards
    evidence['screenshots'].append({'file': '01_Current_General_Dashboard.png', 'route': '/dashboard/', 'region': 'Current dashboard introduction, scoped indicators, summary cards and search controls'})

    for scope, filename in [('nursing', '02_Nursing_All_Recorded_Data.png'), ('medical', '03_Medical_All_Recorded_Data.png')]:
        page.set_viewport_size({'width': 1920, 'height': 1400})
        page.goto(f'http://capture.local/dashboard/data-processing/?scope={scope}&as_of={REFERENCE}', wait_until='domcontentloaded')
        page.locator('#analytics-workspace h1').wait_for(timeout=30000)
        page.get_by_role('tab', name='All recorded data', exact=True).wait_for(timeout=30000)
        page.wait_for_timeout(900)
        guide = page.get_by_role('button', name=re.compile('Got it', re.I))
        if guide.count() and guide.first.is_visible():
            guide.first.click()
            page.wait_for_timeout(300)
        host = page.locator('#analytics-workspace')
        box = host.bounding_box()
        page.set_viewport_size({'width': 1920, 'height': max(1500, int(box['y'] + 1600))})
        page.screenshot(path=str(OUT / filename), clip={'x': box['x'], 'y': box['y'], 'width': box['width'], 'height': min(box['height'], 1600)})
        assert 'could not return analytics' not in host.inner_text()
        evidence['screenshots'].append({'file': filename, 'route': f'/dashboard/data-processing/?scope={scope}&as_of={REFERENCE}', 'region': 'Top of the current All recorded data view; aggregate content only'})
    evidence['browser_errors'] = errors
    browser.close()

(OUT / 'aggregate_evidence.json').write_text(json.dumps(evidence, cls=DjangoJSONEncoder, indent=2), encoding='utf-8')
print(json.dumps({'output': str(OUT), 'cards': evidence['dashboard_display_cards'], 'errors': errors}, indent=2))
