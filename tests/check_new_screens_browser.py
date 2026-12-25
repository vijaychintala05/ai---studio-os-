"""Fills in the screens added after the defect hunt in a real browser, and approves what they send. Fictional data only.

Not part of the ordinary run (it needs a browser):  python -m pytest tests/check_new_screens_browser.py
"""
import os
import re
import socket
import threading
import time

import pytest

from tests.conftest import write
from tests.check_screens_smoke import give_email
from tests.test_bank_reconciliation_batch import prepared

playwright = pytest.importorskip('playwright.sync_api')
TICKET = re.compile(r'(?:Ticket|request) #(\d+)')


@pytest.fixture()
def page(admin):
    import uvicorn
    from studioos.main import app
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level='warning', lifespan='off'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900})
        give_email(admin)        # a new account is asked for an email before anything else
        for cookie in admin.cookies.jar:
            ctx.add_cookies([{'name': cookie.name, 'value': cookie.value, 'url': f'http://127.0.0.1:{port}'}])
        pg = ctx.new_page()
        pg.problems = []
        pg.on('pageerror', lambda e: pg.problems.append(str(e)))
        pg.on('console', lambda m: 'Content Security' in m.text and pg.problems.append(m.text))
        pg.goto(f'http://127.0.0.1:{port}/')
        _until(pg, "() => typeof state !== 'undefined' && state.user && document.querySelector('.headline, .home-head, h1')")
        pg.wait_for_load_state('networkidle')
        pg.evaluate("() => { window.said = []; const n = notify; notify = (t, bad) => { said.push((bad ? 'BAD ' : '') + t); return n(t, bad); }; window.senseOfferImmediateReview = async () => {}; senseOfferImmediateReview = async () => {}; }")
        yield pg
        assert pg.problems == []
        browser.close()
    server.should_exit = True
    thread.join(5)


def _until(pg, script, arg=None):
    """wait_for_function needs eval, which the app's security policy rightly blocks; asking again and again does not."""
    end = time.time() + 15
    while not pg.evaluate(script, arg):
        assert time.time() < end, pg.evaluate('() => [said, document.querySelector("#uNotice")?.textContent, [...document.querySelectorAll("#uBuilderForm :invalid")].map(e => e.name)]')
        time.sleep(0.05)


def _sent(pg, admin, act):
    """Do ``act``, then approve the change request it opened."""
    before = pg.evaluate('said.length')
    act()
    _until(pg, 'n => said.length > n || /#\\d+ is waiting/.test(document.querySelector("#uNotice")?.textContent || "")', before)
    text = ' '.join(pg.evaluate('n => said.slice(n)', before)) or pg.text_content('#uNotice')
    assert 'BAD' not in text, text
    r = write(admin, 'post', f'/api/tickets/{TICKET.search(text).group(1)}/approve-and-save', {'confirmed': ['duplicate', 'amount'], 'note': 'Fictional approval'})
    assert r.status_code == 200, r.text
    pg.evaluate("() => { const n = document.querySelector('#uNotice'); if (n) n.textContent = ''; }")


def _shot(pg, name):
    pg.set_viewport_size({'width': 390, 'height': 844})
    wide = pg.evaluate('document.documentElement.scrollWidth')
    pg.set_viewport_size({'width': 1440, 'height': 900})
    assert wide <= 391, f'{name} is wider than a phone: {wide}'
    if os.environ.get('SHOTS'):
        pg.screenshot(path=f'{os.environ["SHOTS"]}/{name}.png', full_page=True)


def test_books_tools(admin, page, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    page.evaluate("switchView('reports')")
    page.wait_for_selector('[data-action="bm-tool"][data-tool="bank"]')
    page.click('[data-action="bm-tool"][data-tool="bank"]')
    page.wait_for_selector(f'#bmBank option[value="{bank}"]', state='attached')
    page.select_option('#bmBank', str(bank))
    page.wait_for_selector('#bmMatchForm')
    for pair in pairs:
        page.check(f'#bmMatchForm input[name=match_line][value="{pair["statement_line_id"]}"]')
        page.check(f'#bmMatchForm input[name=match_journal][value="{pair["journal_id"]}"]')
    assert 'They agree' in page.text_content('#bmMatchTotal')
    _shot(page, 'bank_match')
    _sent(page, admin, lambda: page.click('#bmMatchForm button[type=submit]'))
    page.click('[data-action="bm-tool"][data-tool="tags"]')
    page.wait_for_selector('#bmTagForm')
    page.fill('#bmTagForm [name=name]', 'Site zone')
    page.fill('#bmTagForm [name=options]', 'North, South')
    _sent(page, admin, lambda: page.click('#bmTagForm button[type=submit]'))
    page.click('[data-action="bm-tool"][data-tool="assets"]')
    page.wait_for_selector('#bmAssetForm')
    page.click('[data-action="bm-tool"][data-tool="tags"]')
    page.wait_for_selector('#bmTagFindForm')
    page.fill('#bmTagFindForm [name=date_from]', '2020-01-01')
    page.fill('#bmTagFindForm [name=date_to]', '2030-12-31')
    page.click('#bmTagFindForm button[type=submit]')
    page.wait_for_selector('#bmTagEntriesForm')
    page.select_option('#bmTagEntriesForm [name=choice]', label='Site zone: South')
    page.check('#bmTagEntriesForm input[name=tag_journal] >> nth=0')
    _shot(page, 'tags')
    _sent(page, admin, lambda: page.click('#bmTagEntriesForm button[type=submit]'))
    page.click('[data-action="bm-tool"][data-tool="tds"]')
    page.wait_for_selector('#bmTdsForm')
    page.wait_for_selector('text=Tax held back')
    _shot(page, 'tds')


def test_chart_tools(admin, page, tmp_path, monkeypatch):
    prepared(admin, tmp_path, monkeypatch)
    page.evaluate("switchView('chart')")
    page.get_by_text('Account tools', exact=True).click()        # the nine tools are in one menu now
    page.wait_for_selector('[data-action="cat-tool"][data-tool="bulk"]')
    page.click('[data-action="cat-tool"][data-tool="bulk"]')
    page.wait_for_selector('#catBulkForm')
    for name in ('Carpentry Labour', 'Bad Debts'):
        page.check(f'#catBulkForm input[aria-label="Choose {name}"]')
    page.click('#catBulkForm button[type=submit]')
    page.wait_for_selector('[data-action="cat-bulk-send"]')
    _shot(page, 'bulk')
    _sent(page, admin, lambda: page.click('[data-action="cat-bulk-send"]'))
    page.get_by_text('Account tools', exact=True).click()        # the nine tools are in one menu now
    page.wait_for_selector('[data-action="cat-tool"][data-tool="opening"]')
    page.click('[data-action="cat-tool"][data-tool="opening"]')
    csv = 'Account,Debit,Credit\nCash in Hand,1000.50,\nBad Debts,,1000.50\nNo Such Account,5,\n'
    page.set_input_files('#catOpeningFile', {'name': 'opening.csv', 'mimeType': 'text/csv', 'buffer': csv.encode()})
    page.wait_for_selector('text=no account called')
    assert page.query_selector('#catOpeningForm') is None
    page.set_input_files('#catOpeningFile', {'name': 'opening.csv', 'mimeType': 'text/csv', 'buffer': csv.rsplit('No Such', 1)[0].encode()})
    page.wait_for_selector('#catOpeningForm')
    _shot(page, 'opening')


def test_plan_and_templates(admin, page):
    r = write(admin, 'post', '/api/projects', {'name': 'Fictional Lotus Villa'})
    write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    pid = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Lotus Villa')
    ids = []
    for title in ('Fictional drawing', 'Fictional tiling'):
        r = write(admin, 'post', '/api/tasks', {'project_id': pid, 'title': title})
        assert r.status_code == 200, r.text
        write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    ids = [t['id'] for t in admin.get(f'/api/work/projects/{pid}/structure').json()['tasks']]
    page.reload()
    _until(page, "() => typeof state !== 'undefined' && state.user && (state.projects || []).length")
    page.wait_for_load_state('networkidle')
    page.evaluate("() => { window.said = []; const n = notify; notify = (t, bad) => { said.push((bad ? 'BAD ' : '') + t); return n(t, bad); }; }")

    def plan():
        page.evaluate("pid => { state.nw.projectId = pid; state.nw.plan = null; switchView('planbudget'); render(); }", pid)
        page.wait_for_selector('#nwBudgetForm')
    plan()
    page.fill('#nwBudgetForm [name=amount]', '2,50,000')
    _sent(page, admin, lambda: page.click('#nwBudgetForm button'))
    page.select_option('#nwLinkForm [name=pred]', str(ids[0]))
    page.select_option('#nwLinkForm [name=succ]', str(ids[1]))
    _sent(page, admin, lambda: page.click('#nwLinkForm button'))
    plan()
    assert '2,50,000' in page.text_content('#mainContent')
    page.select_option('#nwUnlinkForm [name=link]', index=1)
    _shot(page, 'plan')
    _sent(page, admin, lambda: page.click('#nwUnlinkForm button'))
    page.select_option('#nwBudgetOffForm [name=budget]', index=1)
    _sent(page, admin, lambda: page.click('#nwBudgetOffForm button'))
    plan()
    assert page.query_selector('#nwUnlinkForm') is None and page.query_selector('#nwBudgetOffForm') is None
    page.evaluate("switchView('recycle')")
    page.wait_for_selector('#nwStageTemplateForm')
    page.fill('#nwStageTemplateForm [name=title]', 'Check the fictional tiles')
    page.select_option('#nwStageTemplateForm [name=stage]', 'Execution')
    page.fill('#nwStageTemplateForm [name=checklist]', 'Count\nPhotograph')
    _shot(page, 'templates')
    _sent(page, admin, lambda: page.click('#nwStageTemplateForm button[type=submit]'))
    assert admin.get('/api/tasks/templates').json()['templates'][0]['checklist'] == ['Count', 'Photograph']
    page.evaluate("switchView('recycle')")
    page.wait_for_selector('[data-nw="stage-template-delete"]')
    before = page.evaluate('said.length')
    page.click('[data-nw="stage-template-delete"]')
    page.wait_for_selector('dialog[open]')
    page.click('dialog[open] >> text=Send for approval')
    _until(page, 'n => said.length > n', before)
    assert 'BAD' not in ' '.join(page.evaluate('said'))


def test_record_type_forms(admin, page):
    text = lambda n, v: page.fill(f'#uBuilderForm [name={n}]', v)
    pick = lambda n, v: page.select_option(f'#uBuilderForm [name={n}]', v)

    def send(kind, fill):
        page.click(f'[data-u="{kind}"] >> nth=0')
        page.wait_for_selector('#uBuilderForm')
        fill()
        _shot(page, kind)
        _sent(page, admin, lambda: page.click('#uBuilderForm button[type=submit]'))
    page.evaluate("switchView('universal')")
    send('new-type', lambda: (text('title', 'Glare survey'), text('field_name_0', 'Room'), page.check('#uBuilderForm [name=field_must_0]'),
                              text('field_name_1', 'Area'), pick('field_type_1', 'decimal'), text('field_name_2', 'Cost'), pick('field_type_2', 'money')))
    for ask in ({'kind': 'metadata_relation', 'evidence': 'Fictional', 'data': {'key': 'surveyed_by', 'source_type': 'glare_survey', 'target_type': 'system.user', 'cardinality': 'many', 'inverse_label': 'Surveys'}},
                {'kind': 'metadata_record', 'evidence': 'Fictional', 'data': {'type_key': 'glare_survey', 'project_id': None, 'values': {'room': 'Fictional hall'}}}):
        r = write(admin, 'post', '/api/universal/proposals', ask)
        assert r.status_code == 200, r.text
        ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
        assert ok.status_code == 200, ok.text

    def open_type():
        page.evaluate("switchView('universal')")
        page.click('[data-u="load-types"]')
        page.click('[data-u="type"][data-key="glare_survey"]')
        page.wait_for_selector('[data-u="extend-type"]')
    open_type()

    send('link-record', lambda: page.select_option('#uBuilderForm [name=target]', index=1))
    open_type()
    send('extend-type', lambda: (text('field_name_0', 'Status'), text('field_name_1', 'Level'), pick('field_type_1', 'enum'), text('field_list_1', 'Low, High'), text('field_name_2', 'Checked by'), pick('field_type_2', 'system.user')))
    open_type()
    send('new-calculation', lambda: (text('title', 'Cost with tax'), pick('left', 'cost'), pick('right', ''), text('constant', '1.18'), pick('output', 'money')))
    send('new-view', lambda: (text('title', 'Large rooms'), pick('filter_field', 'area'), pick('filter_op', 'gte'), text('filter_value', '10')))
    send('new-workflow', lambda: (text('title', 'Check it'), text('message', 'Please check this survey')))
    send('new-document', lambda: (text('title', 'Glare report'), text('request', 'A list of the rooms and their glare')))
    page.click('[data-u="load-documents"]')
    page.wait_for_selector('[data-u="revise-document"]')
    send('revise-document', lambda: (text('title', 'Glare report two'), text('footer', 'Fictional studio'), page.select_option('#uBuilderForm [name=total]', index=1)))
    docs = admin.get('/api/universal/documents').json()
    d = admin.get(f'/api/universal/documents/{docs[0]["key"]}/definition').json()['definition']
    assert d['title'] == 'Glare report two' and d['branding']['footer'] == 'Fictional studio' and d['total_calculation']


def test_regular_summary(admin, page):
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'metadata_type', 'evidence': 'Fictional', 'data': {'key': 'glare_survey', 'title': 'Glare survey', 'fields': [{'name': 'room', 'type': 'text', 'required': True}]}})
    write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'metadata_report', 'evidence': 'Fictional', 'data': {'key': 'glare_count', 'base': 'glare_survey', 'title': 'Glare surveys', 'filters': [], 'columns': ['room']}})
    assert r.status_code == 200, r.text
    write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    page.evaluate("switchView('selfcheck')")
    page.wait_for_selector('#imSummary')
    page.fill('#imSummary [name=title]', 'Monday summary')
    page.check('#imSummary [name=reports][value=glare_count]')
    page.check('#imSummary [name=roles][value=manager]')
    _shot(page, 'summary')
    _sent(page, admin, lambda: page.click('#imSummary button[type=submit]'))
