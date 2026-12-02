"""Prepare Prof. Michelle's scoped, aggregate update pack; never import or send messages."""
import sys,json,hashlib,mimetypes
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal
from collections import defaultdict
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'tools'))
import import_recent_midwives
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Count,Sum,Q
from django.contrib.auth import get_user_model
from django.test import RequestFactory,override_settings
from django.contrib.messages.storage.fallback import FallbackStorage
from django.utils import timezone
from apps.dashboard.reports import build_monthly_analytics_payload,build_financial_forecast_payload
from apps.dashboard.nursing_totals_report import build_nursing_totals_payload
from apps.dashboard.nursing_analytics import active_nursing_analytics_snapshot
from apps.dashboard.nursing_report_coverage import build_nursing_source_coverage,nursing_table_rows,HEADERS as NURSING_HEADERS
from apps.dashboard.medical_report_coverage import build_medical_source_coverage,coverage_table_rows,HEADERS as MEDICAL_HEADERS
from apps.dashboard.nursing_screening import filtered_cases
from apps.workforce.models import NursingScreeningPayment
OUT=BASE/'docs'/'prof_michelle_update_20261129'
for part in ['01_Reports','02_Charts','03_Screenshots','04_Messages','05_Source_and_QA']:(OUT/part).mkdir(parents=True,exist_ok=True)
NOW=timezone.localtime(timezone.now(),ZoneInfo('Pacific/Port_Moresby'))


def collect():
    analytics=build_monthly_analytics_payload()
    finance=build_financial_forecast_payload()
    totals=build_nursing_totals_payload();snapshot=active_nursing_analytics_snapshot()
    quality=list(snapshot.lifecycle_facts.values('record_quality','include_in_official_totals').annotate(rows=Count('pk')).order_by('record_quality'))
    cases=filtered_cases({})
    screening=cases.aggregate(total=Count('pk'),source_approved=Count('pk',filter=Q(on_approved_list=True)),
        not_source_approved=Count('pk',filter=Q(on_approved_list=False)),follow_up=Count('pk',filter=~Q(screening_comment__iexact='Full license recommended')),
        linked_applications=Count('pk',filter=Q(application__isnull=False)),source_payments=Sum('recorded_total'))
    payments=NursingScreeningPayment.objects.filter(case__in=cases,superseded_by__isnull=True)
    screening.update(verified_receipts=payments.filter(receipt__status='completed').aggregate(value=Sum('receipt__amount'))['value'] or Decimal('0'),
        unallocated=payments.filter(amount__isnull=True).count(),missing_reference=payments.filter(reference_key='').count(),invalid_date=payments.filter(payment_date__isnull=True).count())
    repeated=NursingScreeningPayment.objects.filter(superseded_by__isnull=True).exclude(case__review_status='duplicate').exclude(reference_key='').values('reference_key').annotate(n=Count('pk')).filter(n__gt=1).values('reference_key')
    screening['repeated_reference_entries']=payments.filter(reference_key__in=repeated).count()
    safe_finance={}
    for office,data in finance['offices'].items():
        safe_finance[office]={key:data[key] for key in ['manual_completed_total','manual_completed_count','manual_pending_count','imported_total','imported_count','combined_total','date_quality_issue_count']}
    result={'extracted_at':NOW.isoformat(),'cutoff':'29 November 2026','audience':'Prof. Michelle','meeting':'Monday, 30 November 2026',
        'analytics':{office:{key:data[key] for key in ['label','current_registry_total','current_registry_rows','total_records','record_type_rows','application_rows']} for office,data in analytics.items() if office!='combined'},
        'nursing_totals':totals,'nursing_source':build_nursing_source_coverage(),'medical_source':build_medical_source_coverage(),
        'finance':safe_finance,'screening':screening,'nursing_quality':quality,
        'snapshot':{'id':str(snapshot.snapshot_id),'file':snapshot.source_file_name,'workbook_date':str(snapshot.workbook_generated_on),'sha256':snapshot.source_file_hash,'imported_at':snapshot.created_at,'activated_at':snapshot.activated_at},
        'scope_note':'Statistics for each regulator remain separate; no combined workforce or finance total.',
        'instructions':'New Medical Board Excel import explicitly skipped at user request. Communications are unsent drafts. Gmail connection requires reauthentication.'}
    (OUT/'05_Source_and_QA'/'aggregate_statistics.json').write_text(json.dumps(result,cls=DjangoJSONEncoder,indent=2),encoding='utf-8')
    return result


def capture_screens(only_flows=False):
    from playwright.sync_api import sync_playwright
    from apps.dashboard.views import nursing_council_portal,medical_board_portal,financial_forecast_dashboard
    from apps.dashboard.nursing_screening import screening_register
    from apps.dashboard.data_processing import data_processing_visualization,data_processing_metrics
    user=get_user_model().objects.filter(role='admin',is_active=True,is_superuser=True).first()
    assert user,'No authorised platform administrator available for capture'
    factory=RequestFactory()
    def response_for(path,view):
        request=factory.get(path,HTTP_HOST='capture.local');request.user=user;request.session={};request._messages=FallbackStorage(request)
        with override_settings(ALLOWED_HOSTS=['capture.local','testserver']):return view(request)
    configs=[
        ('01_Nursing_Council_overview.png','/dashboard/nursing-council/',nursing_council_portal,'Nursing Council overview'),
        ('02_Nursing_Council_financial.png','/dashboard/reports/financial/?office=nursing',financial_forecast_dashboard,'Nursing Council financial tracking'),
        ('03_Nursing_Council_screening.png','/dashboard/nursing-council/full-licence-screening/',screening_register,'Nursing Council full-licence screening'),
        ('04_Medical_Board_overview.png','/dashboard/medical-board/',medical_board_portal,'Medical Board overview'),
        ('05_Medical_Board_financial.png','/dashboard/reports/financial/?office=medical',financial_forecast_dashboard,'Medical Board financial tracking'),
        ('06_Nursing_data_processing.png','/dashboard/data-processing/?scope=nursing',data_processing_visualization,'Nursing Council processing walkthrough'),
        ('07_Medical_data_processing.png','/dashboard/data-processing/?scope=medical',data_processing_visualization,'Medical Board processing walkthrough'),
    ]
    screens=json.loads((OUT/'03_Screenshots/screenshot_index.json').read_text(encoding='utf-8')) if only_flows else []
    if only_flows:configs=[c for c in configs if 'data-processing' in c[1]]
    responses={path:response_for(path,view) for _,path,view,_ in configs}
    metrics_responses={scope:response_for('/dashboard/data-processing/metrics/?scope='+scope,data_processing_metrics) for scope in ['nursing','medical']}
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,channel='chrome')
        page=browser.new_page(viewport={'width':1600,'height':1000},device_scale_factor=1)
        def handler(route):
            from urllib.parse import urlparse
            parsed=urlparse(route.request.url)
            if parsed.path.startswith('/static/'):
                relative=parsed.path.removeprefix('/static/')
                file=(BASE/'static'/relative).resolve()
                if file.is_relative_to((BASE/'static').resolve()) and file.is_file():route.fulfill(path=str(file));return
                file=BASE/'staticfiles'/relative
                if file.is_file():route.fulfill(path=str(file));return
                route.fulfill(status=404,body='');return
            if parsed.path=='/dashboard/data-processing/metrics/':
                reply=metrics_responses['medical' if 'scope=medical' in parsed.query else 'nursing']
                route.fulfill(status=reply.status_code,body=reply.content,content_type='application/json');return
            if parsed.netloc!='capture.local':
                if 'chart' in parsed.path.lower() and parsed.path.endswith('.js'):route.fulfill(path=str(BASE/'static/vendor/chartjs/chart.umd.min.js'),content_type='application/javascript');return
                route.fulfill(status=404,body='');return
            route.fulfill(status=404,body='')
        page.route('**/*',handler)
        for filename,path,view,title in configs:
            try:
                response=responses[path]
                assert response.status_code==200,f'HTTP {response.status_code}'
                # Resolve templates with current code, without bypassing or modifying the running server.
                page.route('http://capture.local'+path,lambda route,request,body=response.content:route.fulfill(body=body,content_type='text/html'),times=1)
                page.goto('http://capture.local'+path,wait_until='domcontentloaded');page.wait_for_timeout(1000)
                # Aggregate-only viewport: no named case tables or transaction details.
                if 'data-processing' in path:
                    target=page.locator('[data-processing-flow]')
                    target.evaluate("el=>{document.querySelectorAll('body link[rel=stylesheet],body style').forEach(node=>document.head.appendChild(node));document.body.replaceChildren(el);document.body.style.cssText='margin:0!important;padding:20px!important;width:1400px!important';el.style.cssText+=';margin:0!important;width:1360px!important';window.scrollTo(0,0);}")
                    page.set_viewport_size({'width':1400,'height':1150})
                    print('Flow text style:',target.locator('.flow-header h2').evaluate("el=>[getComputedStyle(el).color,getComputedStyle(el).webkitTextFillColor]"),flush=True)
                    page.screenshot(path=str(OUT/'03_Screenshots'/filename),full_page=True)
                    page.set_viewport_size({'width':1600,'height':1000})
                else:
                    if 'financial' in path:
                        label='Medical Board' if 'office=medical' in path else 'Nursing Council'
                        target=page.locator('h3.card-title').filter(has_text=__import__('re').compile('^'+label+'$')).first.locator('xpath=../..')
                    elif 'screening' in path:
                        target=page.locator('.scr-kpis')
                    else:
                        target=page.locator('.scoped-kpi-section').first
                    if 'screening' in path:
                        target=page.locator('.scr')
                        page.add_style_tag(content='.scr nav,.scr form{display:none!important}')
                        page.locator('section.scr-panel').filter(has=page.locator('h2').filter(has_text='Application register')).evaluate_all('els=>els.forEach(el=>el.remove())')
                    # Move the existing rendered aggregate panel into a clean capture viewport.
                    # This preserves displayed values/canvas content and avoids sidebar clipping.
                    target.evaluate("el=>{document.querySelectorAll('body link[rel=stylesheet],body style').forEach(node=>document.head.appendChild(node));document.body.replaceChildren(el);document.body.style.cssText='margin:0!important;padding:20px!important;width:1400px!important;min-height:0!important;background:#eef3f7!important';el.style.cssText+=';margin:0!important;max-height:1010px;overflow:hidden;width:1360px!important';window.scrollTo(0,0);}")
                    page.set_viewport_size({'width':1400,'height':1050})
                    page.wait_for_timeout(100)
                    page.screenshot(path=str(OUT/'03_Screenshots'/filename),full_page=False)
                    page.set_viewport_size({'width':1600,'height':1000})
                screens=[s for s in screens if s['file']!=filename]
                screens.append({'file':filename,'title':title,'scope':'medical' if 'Medical' in filename else 'nursing','capture_time':NOW.isoformat(),
                    'method':'Current platform templates rendered read-only with an authorised administrator; aggregate viewport. This is not evidence of production deployment.'})
                print('Captured',filename,flush=True)
            except Exception as exc:
                screens.append({'file':filename,'title':title,'error':str(exc)})
                print('Capture unavailable',filename,str(exc),flush=True)
        browser.close()
    (OUT/'03_Screenshots'/'screenshot_index.json').write_text(json.dumps(screens,indent=2),encoding='utf-8')
    return screens


if __name__=='__main__':
    if '--flows-only' in sys.argv:capture_screens(only_flows=True)
    else:collect();capture_screens()
    print(OUT,flush=True)
