"""Browser smoke test with synthetic aggregates; never authenticates as real staff."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]

def main():
 data={'version':'test-1','scope':'nursing','filters':{'year':'','province':'','cadre':'','as_of':'2026-11-29'},'generated_at':'2026-11-29T10:00:00+10:00','metrics':{'source_rows':100,'registry_entries':80,'current_authorities':60,'practising_people':50,'pending_applications':8,'review_pending':20,'renewals_due':10,'renewal_rate':80,'overdue_renewals':2,'approved_receipt_amount':'1000','pending_receipts':2,'median_decision_days':3,'p90_decision_days':7},'options':{'province':['Morobe'],'cadre':['Nurse']},'warnings':['Synthetic aggregates only.'],'definitions':{'renewal_rate':'Eligible due cycles renewed on time / eligible due cycles','payments':'Receipts are not audited net revenue'},'links':{'workflow':'/workflow/','review':'/review/','map':'/map/'},'rates':[],'cohorts':[],'transitions':[],'stage_duration':[],'benchmarks':[],'posting_fte':'40','posting_fte_unknown':2}
 for key in ['activity_trend','registry','applications','review_status','expiry','authority_types','authority_status','activity_types','renewal_cohorts','queue_age','application_forms','application_months','provinces','receipts','receipt_linkage','missing','issues','import_cadres','quality_batches','cadres']:
  data[key]=[{'label':'Example','value':10}]
 sample={'total':100,'stages':[{'label':'Authority to Practice','value':100}],'years':[{'label':'2026','value':100}],'gender':[{'label':'Female','value':70},{'label':'Male','value':30}],'age':[],'cadres':[],'provinces':[],'institutions':[],'facilities':[],'nationalities':[]}
 data['recorded_data']={'metrics':{'operational_rows':100,'lifecycle_rows':100,'lifecycle_atp_rows':100,'lifecycle_provisional_rows':0,'lifecycle_full_rows':0,'archived_rows':0},'layers':{'lifecycle':sample,'operational':sample},'catalog':[{'label':'Operational records','value':100,'dataset':'activity','note':'Synthetic fixture'}],'notes':['Datasets overlap.'],'versions':[],'all_versions':False}
 config={'scope':'nursing','user':1,'canCapture':True,'canRelease':True,'base':'/dashboard/analytics/'}
 views=[]; snapshots=[]; requests=[]; denied={'value':False}
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='chrome',headless=True)
  page=browser.new_page(viewport={'width':1400,'height':1000});errors=[]
  page.on('pageerror',lambda e:(errors.append(str(e)),print('Browser error:',str(e))))
  def route(r):
   path=r.request.url.split('https://analytics.test',1)[-1]
   if path=='/':return r.fulfill(content_type='text/html',body='<html><head></head><body><script id="analytics-config" type="application/json">'+json.dumps(config)+'</script><form id="analytics-csrf"><input value="test-csrf"></form><div id="analytics-workspace"></div></body></html>')
   requests.append(path)
   if 'metrics/' in path and denied.get('offline'):return r.abort('internetdisconnected')
   if 'metrics/' in path and denied['value']:return r.fulfill(status=403,content_type='application/json',body=json.dumps({'error':'Denied'}))
   if 'metrics/' in path: value=data
   elif '/snapshots/' in path:value={'snapshots':snapshots,'alerts':[]}
   else:
    if r.request.method=='POST':views.append({'id':1,'name':'Test view','filters':data['filters'],'tab':'overview','scheduled':False})
    value={'views':views}
   return r.fulfill(content_type='application/json',body=json.dumps(value))
  page.route('https://analytics.test/**',route);page.goto('https://analytics.test/')
  page.add_style_tag(path=str(ROOT/'static/css/analytics-workspace.css'))
  for file in ['static/vendor/react/react.production.min.js','static/vendor/react/react-dom.production.min.js','static/vendor/chartjs/chart.umd.min.js','static/vendor/leaflet/leaflet.js','static/js/analytics-workspace.js']:
   page.add_script_tag(path=str(ROOT/file))
  page.get_by_role('heading',name='Nursing Council Data Visualization',exact=True).wait_for(timeout=10000)
  page.get_by_role('tab',name='All recorded data',exact=True).click()
  page.get_by_role('heading',name='Complete dataset inventory',exact=True).wait_for()
  page.get_by_label('Visualize dataset',exact=True).select_option('operational')
  page.get_by_role('heading',name='Recorded rows by year',exact=False).wait_for()
  for name in ['Registration & licensing','Renewals','Applications & workflow','Workforce & geography','Education & pathways','Payments','Data quality & imports','Reports & saved views','Planning','Explore','Overview']:
   page.get_by_role('tab',name=name,exact=True).click()
   assert page.get_by_role('tab',name=name,exact=True).get_attribute('aria-selected')=='true'
  page.get_by_role('tab',name='Reports & saved views',exact=True).click()
  page.get_by_label('View name',exact=True).fill('Test view');page.get_by_role('button',name='Save view',exact=True).click()
  page.get_by_text('View saved.',exact=False).wait_for()
  page.get_by_role('tab',name='Overview',exact=True).click()
  page.get_by_label('Province',exact=True).select_option('Morobe');page.wait_for_timeout(100)
  assert any('province=Morobe' in path for path in requests)
  page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(100)
  assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2'), 'Mobile layout overflows'
  page.get_by_role('tab',name='Explore',exact=True).click()
  page.get_by_role('button',name='Add chart to my dashboard',exact=True).click()
  page.get_by_role('button',name='Remove chart 1',exact=True).wait_for()
  page.get_by_role('tab',name='Reports & saved views',exact=True).click()
  page.get_by_label('Retain only this aggregate overview',exact=False).check()
  page.get_by_role('tab',name='Overview',exact=True).click()
  page.wait_for_timeout(100)
  denied['offline']=True;page.context.set_offline(True)
  page.get_by_role('button',name='Refresh totals',exact=True).click()
  page.locator('.analytics-offline').wait_for()
  assert page.evaluate('sessionStorage.length')>0
  denied['offline']=False;page.context.set_offline(False);denied['value']=True
  page.get_by_role('button',name='Refresh totals',exact=True).click()
  page.get_by_text('Your session or permissions changed.',exact=False).wait_for()
  assert page.evaluate('sessionStorage.length')==0
  assert not errors,errors
  browser.close()
 print('Analytics browser smoke passed: 12 sections, chart rendering, saved views, filters, mobile layout, dashboard builder, offline retention and permission revocation.')
if __name__=='__main__':main()

