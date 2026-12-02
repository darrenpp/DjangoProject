"""Offline React smoke test with synthetic API fixtures; backend security has Django tests."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        page = browser.new_page()
        errors, posted, notes = [], [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        control = {'drop_next_write':False,'expired':False}
        note_id = '00000000-0000-0000-0000-000000000001'
        officers = [{'user_id': index, 'user__username': name, 'role': role} for index, name, role in
            [(1,'Registry','registry'), (2,'Review officer','officer'), (3,'Approving officer','officer'), (4,'Recipient','officer')]]
        def route(request_route):
            request = request_route.request
            path = request.url.split('https://correspondence.test',1)[-1]
            if path == '/':
                return request_route.fulfill(content_type='text/html', body='<html><body><input name="csrfmiddlewaretoken" value="synthetic-csrf"><div id="correspondence-root" data-role="registry"></div></body></html>')
            if control['expired'] and path == '/correspondence/api/':
                return request_route.fulfill(status=403,content_type='application/json',body=json.dumps({'error':'Verify your session.'}))
            if request.method == 'POST' and control['drop_next_write']:
                control['drop_next_write']=False
                return request_route.abort()
            if request.method == 'POST':
                posted.append(request.post_data or '')
                if path == '/correspondence/api/':
                    notes.append({'id':note_id,'reference':'TEST-001','sensitivity':'restricted','state':'draft','version':1,
                        'assigned':True,'reviewer':False,'approver':False,'signature_required':False,'inbox':False})
                    value={'id':note_id}
                else:
                    notes[0]['state']='review';value={'ok':True}
            elif path.endswith('/officers/'):
                value={'officers':officers}
            elif path.endswith('/credentials/'):
                value={'credentials':[]}
            elif path == '/correspondence/api/':
                value={'notes':notes}
            else:
                value={'subject':'Synthetic private subject','body':'Synthetic internal note','attachments':[], 'manifest':'{}','signature':None}
            request_route.fulfill(content_type='application/json',body=json.dumps(value))
        page.route('https://correspondence.test/**',route)
        page.goto('https://correspondence.test/')
        for file in ['static/vendor/react/react.production.min.js','static/vendor/react/react-dom.production.min.js','static/js/correspondence.js']:
            page.add_script_tag(path=str(ROOT/file))
        page.get_by_role('button',name='New correspondence',exact=True).last.click()
        page.get_by_label('Reference (use a neutral registry identifier)').fill('TEST-001')
        page.locator('select[name=sensitivity]').select_option('restricted')
        page.locator('select[name=reviewer]').select_option('2')
        page.locator('select[name=approver]').select_option('3')
        page.locator('select[name=recipients]').select_option(['4'])
        page.get_by_label('Sensitive subject',exact=True).fill('Synthetic private subject')
        page.get_by_label('Note',exact=True).fill('Synthetic internal note')
        control['drop_next_write']=True
        page.get_by_role('button',name='Save encrypted draft',exact=True).click()
        page.get_by_text('The local server is unreachable.',exact=False).wait_for()
        assert page.get_by_label('Sensitive subject',exact=True).input_value()=='Synthetic private subject'
        assert not notes
        page.get_by_role('button',name='Save encrypted draft',exact=True).click()
        page.get_by_role('button',name='Open',exact=True).wait_for()
        page.get_by_role('button',name='Open',exact=True).click()
        page.get_by_role('heading',name='Synthetic private subject',exact=True).wait_for()
        page.get_by_role('button',name='Send for review',exact=True).click()
        page.get_by_role('cell',name='Review',exact=True).wait_for()
        page.get_by_role('button',name='Secure inbox',exact=True).click()
        assert page.get_by_role('button',name='Open',exact=True).count() == 0
        control['expired']=True
        page.get_by_role('button',name='Refresh',exact=True).click()
        page.get_by_role('heading',name='Verify your session to continue',exact=True).wait_for()
        assert page.get_by_role('button',name='Open',exact=True).count()==0
        assert len(posted)==2, posted
        assert not errors, errors
        browser.close()
        print('React smoke passed: register, open, submit, inbox isolation, interrupted-save retention and expired-session clearing; no browser errors.')

if __name__ == '__main__':
    main()
