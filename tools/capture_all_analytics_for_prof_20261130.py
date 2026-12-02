"""Read-only browser captures of every analytics section in both offices."""
import hashlib
import json
import mimetypes
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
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
OUT = BASE / 'docs/prof_rumsey_all_visualisations_20261130'
OUT.mkdir(exist_ok=True)
PNG_TIME = ZoneInfo('Pacific/Port_Moresby')
timezone.activate(PNG_TIME)
NOW = datetime.now(PNG_TIME).isoformat()
REFERENCE = NOW[:10]
TABS = [
    ('all_data', 'All recorded data'), ('overview', 'Overview'),
    ('licensing', 'Registration & licensing'), ('renewals', 'Renewals'),
    ('workflow', 'Applications & workflow'), ('geography', 'Workforce & geography'),
    ('education', 'Education & pathways'), ('payments', 'Payments'),
    ('quality', 'Data quality & imports'), ('reports', 'Reports & saved views'),
    ('planning', 'Planning'), ('explore', 'Explore'),
]
LAYERS = {'operational': 'Operational and historical imports', 'archive': 'Archived and held records',
          'review': 'Source-review observations', 'lifecycle': 'Lifecycle workbook observations',
          'screening': 'Full-licence screening'}
user = get_user_model().objects.filter(role='admin', is_active=True, is_superuser=True).first()
assert user, 'An existing authorised administrator is required.'
factory = RequestFactory()
responses = {}
manifest = {'captured_at_png': NOW, 'reference_date': REFERENCE, 'screenshots': [], 'errors': [],
            'method': 'Current local Django views and current database. Existing authorised administrator; PostgreSQL read-only transactions. Browser-rendered with local assets; floating non-data controls hidden and chart tables expanded. No public production session or external transmission.',
            'notes': ['All twelve tabs are captured for each office.',
                      'Additional captures cover every dataset available under All recorded data, the data journey, definitions and the Explore chart collection.',
                      'All years, all provinces and all cadres; latest active Nursing lifecycle version. No combined workforce headcount.',
                      'Tables retain their normal internal scrolling limits. Full-section PNGs preserve the complete vertical page; PDF continuations show readable portions.',
                      'Empty charts, missing evidence and unavailable measures are retained. Planning inputs remain at their displayed defaults.',
                      'The optional Explore collection is built in browser memory only, using the eleven available aggregate series; it is not saved.']}


def response_for(path):
    if path in responses:
        return responses[path]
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
    responses[path] = response
    return response


def dismiss_guide(page):
    button = page.get_by_role('button', name=re.compile('Got it', re.I))
    if button.count() and button.first.is_visible():
        button.first.click()


def capture(page, scope, key, title, note='', locator=None):
    page.evaluate("document.querySelectorAll('#analytics-panel details').forEach(el=>el.open=true)")
    page.wait_for_timeout(1100)
    assert not page.locator('.analytics-error').count(), 'Analytics error panel is present'
    host = locator or page.locator('#analytics-workspace')
    text = host.inner_text()
    assert 'could not return analytics' not in text and 'Loading analytics workspace' not in text
    folder = OUT / scope
    folder.mkdir(exist_ok=True)
    filename = f'{scope}/{key}.png'
    blocks = host.evaluate("""el=>{const top=el.getBoundingClientRect().top;return [...el.querySelectorAll('.analytics-grid > *, #analytics-panel > section, .analytics-kpis, .analytics-filters')].map(n=>{const b=n.getBoundingClientRect();return {top:b.top-top,bottom:b.bottom-top}})}""")
    host.screenshot(path=str(OUT / filename), animations='disabled')
    manifest['screenshots'].append({'scope': scope, 'key': key, 'title': title, 'file': filename,
                                   'url': page.url.replace('http://capture.local', ''),
                                   'captured_at_png': datetime.now(PNG_TIME).isoformat(), 'note': note,
                                   'headings': host.locator('h1,h2,h3').all_text_contents(),
                                   'layout_blocks': blocks,
                                   'sha256': hashlib.sha256((OUT / filename).read_bytes()).hexdigest()})
    (folder / (key + '.txt')).write_text(title + '\n' + note + '\n\n' + text, encoding='utf-8')
    print(f'Captured {scope}: {title}', flush=True)


page_responses = {}
metric_responses = {}
list_responses = {}
for scope in ['nursing', 'medical']:
    page_responses[scope] = response_for('/dashboard/data-processing/?' + urlencode({'scope': scope, 'as_of': REFERENCE}))
    for layer in ['', 'operational', 'archive', 'review'] + (['lifecycle', 'screening'] if scope == 'nursing' else []):
        metric_responses[(scope, layer)] = response_for('/dashboard/analytics/metrics/?' + urlencode({'scope': scope, 'as_of': REFERENCE, 'recorded_layer': layer}))
    for endpoint in ['views', 'snapshots']:
        list_responses[(scope, endpoint)] = response_for(f'/dashboard/analytics/{endpoint}/?scope={scope}')

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, channel='chrome')
    page = browser.new_page(viewport={'width': 1920, 'height': 1200}, device_scale_factor=1)
    page.emulate_media(reduced_motion='reduce')
    page.on('pageerror', lambda error: manifest['errors'].append(str(error)))

    def serve(route):
        parsed = urlparse(route.request.url)
        query = parse_qs(parsed.query, keep_blank_values=True)
        if route.request.method != 'GET':
            raise RuntimeError('Capture attempted a write request')
        if parsed.netloc == 'capture.local' and parsed.path.startswith('/dashboard/analytics/'):
            assert parsed.path in {'/dashboard/analytics/metrics/', '/dashboard/analytics/views/', '/dashboard/analytics/snapshots/'}, parsed.path
            params = {key: values[-1] for key, values in query.items()}
            scope = params['scope']
            if parsed.path == '/dashboard/analytics/metrics/':
                assert all(not params.get(key) for key in ['year', 'province', 'cadre', 'facility', 'institution', 'authority_type', 'recorded_stage'])
                assert params.get('as_of') == REFERENCE
                response = metric_responses[(scope, params.get('recorded_layer', ''))]
            else:
                response = list_responses[(scope, parsed.path.rstrip('/').rsplit('/', 1)[1])]
            route.fulfill(status=response.status_code, body=response.content, content_type=response.get('Content-Type'))
            return
        if parsed.netloc == 'capture.local' and parsed.path == '/dashboard/data-processing/':
            response = page_responses[query['scope'][-1]]
            route.fulfill(body=response.content, content_type='text/html')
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
    for scope in ['nursing', 'medical']:
        page.goto('http://capture.local/dashboard/data-processing/?' + urlencode({'scope': scope, 'as_of': REFERENCE}), wait_until='domcontentloaded')
        page.get_by_role('tab', name='All recorded data', exact=True).wait_for(timeout=60000)
        dismiss_guide(page)
        # Only non-data floating navigation, read buttons and chat launchers are
        # hidden in the reporting copy. Values, charts and filter controls remain.
        page.add_style_tag(content=".helpdesk-launcher,.helpdesk-widget,.ndoh-read-aloud-control,.ndoh-read-aloud-toolbar,[class*=section-nav],[id*=section-nav],.page-guide-modal,.modal-backdrop {display:none!important} #analytics-workspace {background:#f7f9fc}")
        for index, (key, title) in enumerate(TABS, 1):
            page.get_by_role('tab', name=title, exact=True).click()
            page.get_by_role('tab', name=title, exact=True).wait_for()
            assert page.get_by_role('tab', name=title, exact=True).get_attribute('aria-selected') == 'true'
            capture(page, scope, f'{index:02d}_{key}', title)

        # A second Explore capture demonstrates every available aggregate series
        # without saving a layout, snapshot or report in the database.
        selectors = page.locator('#analytics-panel select')
        options = selectors.first.locator('option').evaluate_all('els=>els.map(el=>({value:el.value,label:el.textContent}))')
        for option in options:
            selectors.first.select_option(option['value'])
            page.get_by_role('button', name='Add chart to my dashboard', exact=True).click()
        capture(page, scope, '13_explore_all_series', 'Explore - all available aggregate series',
                'Browser-only layout: eleven series added using the existing controls; not saved.')

        page.get_by_role('tab', name='All recorded data', exact=True).click()
        selector = page.get_by_role('combobox', name='Visualize dataset', exact=True)
        layers = selector.locator('option').evaluate_all('els=>els.map(el=>el.value)')
        default = 'lifecycle' if scope == 'nursing' else 'operational'
        for index, layer in enumerate([value for value in layers if value != default], 14):
            selector.select_option(layer)
            page.wait_for_timeout(350)
            page.get_by_role('tab', name='All recorded data', exact=True).wait_for()
            capture(page, scope, f'{index:02d}_dataset_{layer}', 'All recorded data - ' + LAYERS[layer],
                    'All recorded stages/types in the selected dataset; latest active lifecycle version where applicable.')

        # Keep the generic definitions together on their own capture.
        page.get_by_role('tab', name='Overview', exact=True).click()
        definitions = page.locator('details.analytics-note').last
        definitions.locator('summary').click()
        capture(page, scope, '20_definitions', 'Definitions, coverage and interpretation', locator=definitions)

        journey = page.locator('details.analytics-journey')
        journey.locator('summary').click()
        flow = page.locator('[data-processing-flow]')
        flow.wait_for(timeout=30000)
        capture(page, scope, '21_data_journey', 'Follow the data journey',
                'Illustrative first-stage walkthrough with current office source totals; not a completed processing claim.', locator=flow)
    browser.close()

assert len(manifest['screenshots']) == 36, len(manifest['screenshots'])
assert not manifest['errors'], manifest['errors']
(OUT / 'screenshot_manifest.json').write_text(json.dumps(manifest, cls=DjangoJSONEncoder, indent=2), encoding='utf-8')
print(json.dumps({'output': str(OUT), 'screenshots': len(manifest['screenshots']), 'errors': manifest['errors']}, indent=2))
