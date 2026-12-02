"""Generate and check an offline preview of the scoped processing visualisation."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import import_recent_midwives
from django.template.loader import render_to_string
from django.core.serializers.json import DjangoJSONEncoder
from apps.dashboard.data_processing import processing_metrics
from playwright.sync_api import sync_playwright
base=Path(__file__).resolve().parents[1]
out=base/'generated_reports'/'data_processing_visualization'
out.mkdir(parents=True,exist_ok=True)
component=render_to_string('dashboard/_data_processing_flow.html',{'processing_scope':'nursing'})
component=component.replace('<link rel="stylesheet" href="/static/css/data-processing.css">','<style>'+(base/'static/css/data-processing.css').read_text(encoding='utf-8-sig')+'</style>')
component=component.replace('<script src="/static/js/data-processing.js" defer></script>','<script>'+(base/'static/js/data-processing.js').read_text(encoding='utf-8-sig')+'</script>')
initial='<script id="processing-initial-metrics" type="application/json">'+json.dumps(processing_metrics('nursing'),cls=DjangoJSONEncoder)+'</script>'
html='<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Data processing preview</title><style>body{margin:0;padding:28px;background:#eef2f6;font-family:Arial,sans-serif}button{cursor:pointer}</style></head><body>'+initial+component+'</body></html>'
(out/'preview.html').write_text(html,encoding='utf-8')
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True, channel="chrome")
    page=browser.new_page(viewport={'width':1440,'height':1100},device_scale_factor=1)
    errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    page.goto((out/'preview.html').as_uri())
    page.wait_for_selector('[data-processing-flow][data-initialised=true]')
    assert page.locator('[data-metric="source_rows"]').inner_text()=='498'
    page.locator('[data-stage="2"]').click()
    assert page.locator('[data-stage-title]').inner_text()=='Cleanse and standardise'
    assert 'Pacific Adventist University' in page.locator('[data-example-after]').inner_text()
    page.screenshot(path=str(out/'desktop.png'),full_page=True)
    page.locator('[data-source="paper"]').click()
    assert 'Scanned source retained' in page.locator('[data-example-after]').inner_text()
    page.locator('[data-flow-speed]').select_option('1600')
    page.locator('[data-flow-play]').click()
    page.wait_for_timeout(1750)
    assert page.locator('[data-flow-progress]').inner_text()=='Stage 2 of 8'
    page.locator('[data-flow-play]').click()
    page.locator('[data-flow-reset]').click()
    assert page.locator('[data-flow-progress]').inner_text()=='Stage 1 of 8'
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=str(out/'mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), 'Mobile horizontal overflow'
    assert not errors,errors
    browser.close()
print('Browser checks passed: live counters, stage selection, source switching, playback, pause/reset, mobile layout, no JavaScript errors.')
print(out/'preview.html')
