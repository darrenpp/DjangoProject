"""Read-only finance screenshot pack; receipt references withheld for reporting."""
import hashlib
import json
import mimetypes
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.shortcuts import render as django_render
from django.test import RequestFactory, override_settings
from django.urls import resolve
from django.utils import timezone
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / 'docs/prof_rumsey_finance_forecast_20261130'
OUT.mkdir(exist_ok=True)
TZ = ZoneInfo('Pacific/Port_Moresby')
timezone.activate(TZ)
NOW = datetime.now(TZ).isoformat()
LABELS = {'nursing': 'Nursing Council', 'medical': 'Medical Board'}
user = get_user_model().objects.filter(role='admin', is_active=True, is_superuser=True).first()
assert user
factory = RequestFactory()
pages = {}
payloads = {}
manifest = {'captured_at_png': NOW, 'reference_date': NOW[:10], 'screenshots': [], 'errors': [],
            'sections_not_present': [], 'office_summaries': {},
            'method': 'Current local Django Finance Forecast views and current database. Existing authorised administrator; PostgreSQL read-only transactions. Local browser rendering. Floating non-data controls hidden; monthly/yearly tables expanded to all rows. Receipt/reference identifiers and source-issue detail cells withheld in reporting copies only. No production session or external transmission.',
            'notes': [
                'Nursing Council and Medical Board are captured separately; no all-office financial total is presented.',
                'Amounts are recorded receipt/payment tracking, not audited revenue, cash balance, budget or expenditure.',
                'The combined tracking total adds completed manual receipts and imported spreadsheet payment amounts. Overlap requires reconciliation.',
                'The forecast averages up to the latest six positive recorded monthly totals. These months need not be consecutive. Six periods begin after the latest positive recorded month, which need not be the current month.',
                'Lower/upper ranges are fixed 85% and 115% of that average, not statistically estimated confidence intervals.',
                'The Audit and Reconciliation chart mixes monetary amounts with a pending-receipt count on a PGK-labelled axis. Its pending bar is a COUNT, not a currency amount; read the separate pending-count card.',
                'The monthly chart shows the latest twelve recorded periods. The table captures retain all recorded monthly/yearly rows.',
                'Future source dates are flagged; the platform uses its safe reporting date until source evidence is corrected.',
                'Empty states are retained. Transaction identifiers and issue-detail cells are redacted explicitly for the Professor reporting copy.',
                'No receipt, import, licence, report record, saved view or snapshot was changed. No message has been sent.',
            ]}


def render_and_collect(scope):
    path = '/dashboard/reports/financial/?office=' + scope
    request = factory.get(path, HTTP_HOST='capture.local')
    request.user = user
    request.session = {}
    request._messages = FallbackStorage(request)
    request.resolver_match = resolve('/dashboard/reports/financial/')

    def recording_render(req, template, context, *args, **kwargs):
        payloads[scope] = context
        return django_render(req, template, context, *args, **kwargs)

    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION READ ONLY')
        with override_settings(ALLOWED_HOSTS=['capture.local', 'testserver']), patch('apps.dashboard.views.render', side_effect=recording_render):
            response = request.resolver_match.func(request)
    assert response.status_code == 200, response.status_code
    assert payloads[scope]['office_keys'] == [scope]
    office = payloads[scope]['offices'][scope]
    assert office['combined_total'] == office['manual_completed_total'] + office['imported_total']
    assert sum((r['total_amount'] for r in office['monthly_rows']), Decimal('0')) == office['combined_total']
    assert sum((r['total_amount'] for r in office['yearly_rows']), Decimal('0')) == office['combined_total']
    manifest['office_summaries'][scope] = {key: office[key] for key in [
        'manual_completed_total', 'manual_completed_count', 'manual_pending_count', 'imported_total', 'imported_count',
        'combined_total', 'manual_current_month_total', 'manual_current_year_total', 'combined_current_month_total',
        'combined_current_year_total', 'date_quality_issue_count', 'forecast_rows', 'category_rows', 'monthly_rows', 'yearly_rows', 'guide_rows']}
    return response


for scope in LABELS:
    pages[scope] = render_and_collect(scope)
    print('Prepared current ' + LABELS[scope] + ' finance view', flush=True)


def card(page, title):
    return page.get_by_role('heading', name=title, exact=True).locator('xpath=ancestor::div[contains(concat(" ", normalize-space(@class), " "), " card ")][1]')


def capture(scope, key, title, locator, note=''):
    folder = OUT / scope
    folder.mkdir(exist_ok=True)
    filename = scope + '/' + key + '.png'
    locator.evaluate("el=>el.scrollIntoView({behavior:'instant',block:'start'})")
    page.wait_for_timeout(250)
    locator.screenshot(path=str(OUT / filename), animations='disabled', timeout=60000)
    text = locator.inner_text()
    (folder / (key + '.txt')).write_text(title + '\n' + note + '\n\n' + text, encoding='utf-8')
    manifest['screenshots'].append({'scope': scope, 'key': key, 'title': title, 'file': filename,
                                   'url': '/dashboard/reports/financial/?office=' + scope,
                                   'captured_at_png': datetime.now(TZ).isoformat(), 'note': note,
                                   'sha256': hashlib.sha256((OUT / filename).read_bytes()).hexdigest()})
    (OUT / 'capture_progress.json').write_text(json.dumps(manifest, cls=DjangoJSONEncoder, indent=2), encoding='utf-8')
    print('Captured ' + scope + ': ' + title, flush=True)


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, channel='chrome')
    page = browser.new_page(viewport={'width': 1920, 'height': 1200}, device_scale_factor=1)
    page.emulate_media(reduced_motion='reduce')
    page.on('pageerror', lambda error: manifest['errors'].append(str(error)))

    def serve(route):
        parsed = urlparse(route.request.url)
        assert route.request.method == 'GET', 'A capture attempted a write request'
        if parsed.netloc == 'capture.local' and parsed.path == '/dashboard/reports/financial/':
            scope = parse_qs(parsed.query)['office'][-1]
            route.fulfill(body=pages[scope].content, content_type='text/html')
            return
        if parsed.netloc == 'capture.local' and parsed.path.startswith('/static/'):
            for root in [BASE / 'static', BASE / 'staticfiles']:
                file = (root / parsed.path.removeprefix('/static/')).resolve()
                if file.is_relative_to(root.resolve()) and file.is_file():
                    route.fulfill(path=str(file), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
                    return
        if parsed.netloc != 'capture.local' and 'chart' in parsed.path.lower() and parsed.path.endswith('.js'):
            route.fulfill(path=str(BASE / 'static/vendor/chartjs/chart.umd.min.js'), content_type='application/javascript')
            return
        route.fulfill(status=404, body='')

    page.route('**/*', serve)
    for scope, label in LABELS.items():
        page.goto('http://capture.local/dashboard/reports/financial/?office=' + scope, wait_until='domcontentloaded')
        page.wait_for_timeout(1200)
        guide = page.get_by_role('button', name=re.compile('Got it', re.I))
        if guide.count() and guide.first.is_visible(): guide.first.click()
        page.add_style_tag(content='html,body,*{scroll-behavior:auto!important;transition:none!important;animation:none!important}.helpdesk-launcher,.helpdesk-widget,.ndoh-read-aloud-control,.ndoh-read-aloud-toolbar,[class*=section-nav],[id*=section-nav],.page-guide-modal,.modal-backdrop{display:none!important}')
        page.evaluate("""()=>{
          for(const table of document.querySelectorAll('table')){
            const heads=[...table.querySelectorAll('thead th')].map(n=>n.textContent.trim());
            const sensitive=heads.map((name,index)=>['Reference','Detail'].includes(name)?index:-1).filter(i=>i>=0);
            for(const tr of table.querySelectorAll('tbody tr')) for(const index of sensitive) if(tr.children[index]) tr.children[index].textContent='[Withheld for report]';
          }
          if(window.jQuery&&jQuery.fn.DataTable) for(const table of document.querySelectorAll('table.datatable')){
            if(jQuery.fn.DataTable.isDataTable(table)) jQuery(table).DataTable().page.len(-1).draw(false);
          }
        }""")
        page.wait_for_timeout(1000)
        assert page.locator('canvas').count() == 4
        assert page.evaluate("[...document.querySelectorAll('canvas')].every(el=>window.Chart&&Chart.getChart(el))")
        capture(scope, '01_scope_and_reporting_context', 'Financial Forecast and Receipt Tracking', card(page, 'Financial Forecast and Receipt Tracking'))
        capture(scope, '02_report_export_controls', 'Finance Report Exports', card(page, 'Finance Report Exports'))
        office = card(page, label)
        capture(scope, '03_receipt_summary_cards', label + ' - receipt summary cards', office.locator(':scope > .card-body > .row').first,
                'Manual, spreadsheet and combined tracking amounts; pending receipts are a count.')
        sections = [('04', 'Financial Summary'), ('05', 'How To Understand These Figures'),
                    ('06', 'Financial Analytics and Audit Charts'), ('11', 'Receipt Categories'), ('12', 'Forecast Outlook'),
                    ('13', 'Monthly Financial Tracking'), ('14', 'Yearly Financial Tracking'),
                    ('15', 'Recent Receipt Transactions'), ('16', 'Recent Spreadsheet Sources')]
        for number, title in sections:
            note = ''
            if title == 'Financial Analytics and Audit Charts': note = manifest['notes'][5]
            if title == 'Forecast Outlook': note = manifest['notes'][3] + ' ' + manifest['notes'][4]
            if title in {'Monthly Financial Tracking', 'Yearly Financial Tracking'}: note = 'The table is expanded to all rows for this reporting capture.'
            if title == 'Recent Receipt Transactions': note = 'Reference identifiers are withheld for the reporting copy. Dates, categories, amounts and status remain unchanged.'
            capture(scope, number + '_' + re.sub('[^a-z0-9]+', '_', title.lower()).strip('_'), title, card(page, title), note)
        charts = [('07', 'Monthly Receipt Inflow Trend'), ('08', 'Yearly Combined Receipt Trend'),
                  ('09', 'Receipt Category Mix'), ('10', 'Audit and Reconciliation Overview')]
        for number, title in charts:
            chart = page.locator('.finance-chart-card').filter(has=page.get_by_role('heading', name=title, exact=True))
            capture(scope, number + '_' + re.sub('[^a-z0-9]+', '_', title.lower()), title, chart,
                    manifest['notes'][5] if number == '10' else 'Current platform chart, captured separately for slides.')
        title = 'Flagged Financial Source-Date Issues'
        if page.get_by_role('heading', name=title, exact=True).count():
            capture(scope, '17_flagged_source_date_issues', title, card(page, title),
                    'Reference identifiers and issue detail cells are withheld for the reporting copy. Source/reporting dates, reason and amount remain unchanged.')
        else:
            assert manifest['office_summaries'][scope]['date_quality_issue_count'] == 0
            manifest['sections_not_present'].append({'scope': scope, 'title': title, 'reason': 'The current page does not render this panel because no date-quality issues are recorded.'})
    browser.close()

manifest['screenshots'].sort(key=lambda r: (0 if r['scope']=='nursing' else 1, r['key']))
assert not manifest['errors'], manifest['errors']
(OUT / 'screenshot_manifest.json').write_text(json.dumps(manifest, cls=DjangoJSONEncoder, indent=2), encoding='utf-8')
print(json.dumps({'output': str(OUT), 'screenshots': len(manifest['screenshots']), 'errors': manifest['errors']}, indent=2))
