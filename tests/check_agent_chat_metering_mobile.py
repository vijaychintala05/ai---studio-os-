"""Exercise the real chat UI with metering and a scripted provider, not real AI."""
from urllib.parse import urlsplit
import base64
import struct
import zlib

import pytest
from playwright.sync_api import expect
from sqlalchemy import func, select

from studioos import intake_wiring
from studioos.db import (ApprovalTicketItem, FinanceExpense, IntakeItem, ProjectMember, RecordAttachment,
                         SessionLocal)
from studioos.intake_core import FakeScanner
from tests.check_screens_smoke import Screen, browser  # noqa: F401
from tests.check_task_assignee_enter import _phone
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_chat_metering import _result, metered  # noqa: F401
from tests.test_agent_draft_wiring import _admin_id, _ids, _tool
from tests.test_data_workspace import world  # noqa: F401


@pytest.fixture(autouse=True)
def _chat_turns_run_in_the_request(monkeypatch):
    """The test server has no background chat worker, so a sent message is answered inside its own request."""
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')


def _m65_screen(context, client):
    return Screen(context, client, timeout=20_000, wait_until='domcontentloaded')


@pytest.mark.parametrize('width', [360, 390])
def test_metered_chat_on_phone(admin, world, metered, browser, width):
    script, requests = metered
    project_id, _ = _ids()
    user_id = _admin_id()

    def answer(body):
        assert _result(body)['rows'] == [[1]]
        return [{'type': 'text', 'text': '1 task is open.'}]

    def has_record():
        with SessionLocal() as db:
            return db.scalar(select(ProjectMember.id).where(
                ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)) is not None

    def draft(body):
        assert 'propose_project_members_admin' in {t['name'] for t in body['tools']}
        return [_tool('propose_project_members_admin',
                      {'operation': 'assign_member', 'project_id': project_id, 'user_id': user_id}, 't4')]

    def reply(text):
        return lambda _: [{'type': 'text', 'text': text}]

    script.extend([
        lambda _: [_tool('describe_data', {'tables': ['tasks']})],
        lambda _: [_tool('query', {'sql': "SELECT COUNT(*) FROM tasks WHERE status = 'open'"}, 't2')],
        answer,
        lambda _: [_tool('describe_data', {'tables': ['projects']})],
        lambda _: [_tool('query', {'sql': "SELECT id FROM projects WHERE name = 'Fictional Lake House'"}, 't2'),
                   _tool('open_form', {'forms': ['project_members_admin']}, 't3')],
        draft,
        reply('Ready for you to approve.'),
    ])

    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        page = screen.page

        def send(text):
            page.locator('#chatInput').fill(text)
            with page.expect_response(lambda r: urlsplit(r.url).path == '/api/ai/turns'
                                      and r.request.method == 'POST'):
                page.locator('#chatSend').tap()

        send('How many tasks are open?')
        expect(page.get_by_text('1 task is open.', exact=True).last).to_be_visible()
        send('Add me to Fictional Lake House.')
        expect(page.get_by_text('Ready for you to approve.', exact=True).last).to_be_visible()
        assert not has_record()
        expect(page.get_by_role('button', name='Approve and save', exact=True)).to_have_count(0)     # not from chat
        page.get_by_role('button', name='Open change request', exact=True).last.tap()
        approve = page.get_by_role('button', name='Approve and save', exact=True).last
        expect(approve).to_be_visible()
        with page.expect_response(lambda r: urlsplit(r.url).path.endswith('/approve-and-save')
                                  and r.request.method == 'POST', timeout=20_000) as saved:      # waits out the Undo countdown
            approve.tap()
        assert saved.value.ok
        page.wait_for_load_state('networkidle')
        assert has_record()
        assert not script and len(requests) == 7 and max(requests) <= 30_000


@pytest.mark.parametrize('width', [360, 390, 820, 1280])
def test_ask_studio_workspace(admin, browser, monkeypatch, width):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    options = _phone(width) if width < 700 else {'viewport': {'width': width, 'height': 850}, 'service_workers': 'block'}
    with browser.new_context(**options) as context:
        screen = Screen(context, admin)
        page = screen.page
        root = page.locator('#cx.cx-workspace')
        expect(root).to_be_visible()
        expect(root.locator('.cx-rail')).to_be_visible(visible=width > 700)
        expect(root.locator('.cx-context')).to_have_count(0)      # sources now sit under each answer, not in a side panel
        assert root.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
        composer = root.locator('#chatInput')
        composer.fill('Fictional project')
        if width <= 700:
            composer.press('Enter')
            expect(composer).to_have_value('Fictional project\n')
        if width > 700:
            root.get_by_role('button', name='Hide your chats').click()      # stays hidden on the next visit too
            expect(root.locator('.cx-rail')).to_have_count(0)
            root.get_by_role('button', name='Show your chats').click()
            expect(root.locator('.cx-rail')).to_be_visible()
        root.get_by_role('button', name='Add a file, a record or an action').click()
        root.locator('.cx-explore').click()
        dialog = root.get_by_role('dialog')
        dialog.get_by_role('searchbox').fill('AI settings')
        expect(dialog.locator('[data-view="settings"]').first).to_be_visible()
        page.keyboard.press('Escape')
        expect(composer).to_have_value('Fictional project' + ('\n' if width <= 700 else ''))
        assert not screen.errors, screen.errors


@pytest.mark.parametrize('width', [360, 390])
def test_phone_reload_keeps_text_and_requires_receipt_reattachment(admin, browser, width):
    with browser.new_context(**_phone(width)) as context:
        screen = _m65_screen(context, admin)
        page = screen.page
        screen.open_view('assistant')
        post_calls = []

        def observe(route):
            req = route.request
            if req.method == 'POST' and urlsplit(req.url).path in {
                '/api/chat', '/api/ai/turns', '/api/expense-images', '/api/intake/upload',
                '/api/chat/attachment', '/api/new-types/intake',
            }:
                post_calls.append(urlsplit(req.url).path)
            route.fallback()

        page.route('**/api/**', observe)
        text = 'Record expense Rs 120 for transport by cash; No vendor: Fictional street taxi'
        page.locator('#chatInput').fill(text)
        page.locator('#chatFiles').set_input_files({
            'name': 'fictional-taxi.png', 'mimeType': 'image/png', 'buffer': b'fictional receipt bytes',
        })
        expect(page.get_by_text('fictional-taxi.png', exact=True)).to_be_visible()
        assert not post_calls

        page.reload()
        screen.open_view('assistant')
        expect(page.locator('#chatInput')).to_have_value(text)
        expect(page.get_by_text('A selected file was not saved.', exact=False)).to_be_visible()
        saved = page.evaluate("""() => Object.entries(sessionStorage)
          .filter(([key]) => key.startsWith('studioos-chat-composer:'))
          .map(([, value]) => JSON.parse(value))""")
        assert saved and saved[-1] == {'text': text, 'attachmentPending': True}
        assert page.evaluate("Object.keys(localStorage).some(key => key.startsWith('studioos-chat-composer:'))") is False
        assert page.evaluate("Object.values(sessionStorage).join(' ').includes('fictional-taxi.png')") is False
        assert page.evaluate("Object.values(sessionStorage).join(' ').includes('fictional receipt bytes')") is False
        identities = page.evaluate("""() => {
          const user = state.user, sessionId = state.sessionId, scope = state.scope;
          const tab = sessionStorage.getItem('studioos-chat-tab');
          const base = cxComposerKey();
          state.user = {...user, username: 'fictional-other-person'}; const otherPerson = cxComposerKey();
          state.user = user; state.sessionId = (sessionId || 'new') + '-other'; const otherConversation = cxComposerKey();
          state.sessionId = sessionId; state.scope = {project_id: 99002}; const otherProject = cxComposerKey();
          state.scope = scope; sessionStorage.setItem('studioos-chat-tab', tab + '-other'); const otherTab = cxComposerKey();
          sessionStorage.setItem('studioos-chat-tab', tab);
          return [base, otherPerson, otherConversation, otherProject, otherTab];
        }""")
        assert len(set(identities)) == 5
        assert not post_calls

        page.locator('#chatSend').click()
        expect(page.get_by_role('alert').get_by_text('Reattach the file or remove its reminder before sending.')).to_be_visible()
        assert not post_calls
        page.get_by_role('button', name='Remove reminder').click()
        expect(page.get_by_text('A selected file was not saved.', exact=False)).to_have_count(0)
        saved = page.evaluate("""() => Object.entries(sessionStorage)
          .filter(([key]) => key.startsWith('studioos-chat-composer:'))
          .map(([, value]) => JSON.parse(value))""")
        assert saved and saved[-1] == {'text': text, 'attachmentPending': False}
        page.reload()
        screen.open_view('assistant')
        expect(page.locator('#chatInput')).to_have_value(text)
        expect(page.get_by_text('A selected file was not saved.', exact=False)).to_have_count(0)
        assert not post_calls
        page.get_by_role('button', name='Past conversations').click()      # new chat is in this list as well as in the top bar
        page.locator('.cx-drawer [data-action="new-conversation"]').click()
        expect(page.locator('#chatInput')).to_have_value('')
        assert page.evaluate("Object.keys(sessionStorage).some(key => key.startsWith('studioos-chat-composer:'))") is False
        assert not screen.errors, screen.errors


def test_reselecting_context_keeps_file_and_switching_context_shows_reattach_cue(admin, browser):
    with browser.new_context(**_phone(390)) as context:
        screen = _m65_screen(context, admin)
        page = screen.page
        screen.open_view('assistant')
        result = page.evaluate("""() => {
          state.scope = {project_id: 99011, name: 'Fictional M65 One'};
          state.draftText = 'Fictional M65 note';
          const file = {name: 'fictional-taxi.png'};
          state.attachments = [{file, name: file.name, type: 'image/png'}];
          cxStoreComposer();
          ovSetScope({id: 99011, name: 'Fictional M65 One'});
          const keptOnReselect = state.attachments.length === 1 && state.attachments[0].file === file;
          ovSetScope({id: 99012, name: 'Fictional M65 Two'});
          const cueAfterSwitch = state.attachments.length === 0 && state.cxPendingFileReminder;
          const noTextCarryover = state.draftText === '';
          return {keptOnReselect, cueAfterSwitch, noTextCarryover};
        }""")
        assert result == {'keptOnReselect': True, 'cueAfterSwitch': True, 'noTextCarryover': True}

        conversation_result = page.evaluate("""async () => {
          const originalApi = window.api;
          window.api = async () => ({memory_forgotten: false, messages: [], suggestions: []});
          try {
            state.sessionId = 'fictional-m65-chat-one';
            state.draftText = 'Fictional chat one text';
            const file = {name: 'fictional-taxi.png'};
            state.attachments = [{file, name: file.name, type: 'image/png'}];
            await openSession('fictional-m65-chat-one');
            const keptOnReselect = state.attachments.length === 1 && state.attachments[0].file === file;
            await openSession('fictional-m65-chat-two');
            return {keptOnReselect, cueAfterSwitch: state.attachments.length === 0 && state.cxPendingFileReminder,
              noTextCarryover: state.draftText === ''};
          } finally { window.api = originalApi; }
        }""")
        assert conversation_result == {'keptOnReselect': True, 'cueAfterSwitch': True, 'noTextCarryover': True}


def test_successful_text_send_clears_scoped_recovery_after_server_ack(admin, world, metered, browser):
    script, requests = metered
    script.extend([
        lambda _: [_tool('describe_data', {}, 'm65-description')],
        lambda _: [{'type': 'text', 'text': 'Fictional acknowledgement'}],
    ])
    before_tickets = _tickets()
    with browser.new_context(**_phone(390)) as context:
        screen = _m65_screen(context, admin)
        page = screen.page
        screen.open_view('assistant')
        page.locator('#chatInput').fill('Fictional M65 read only question')
        key = page.evaluate('cxComposerKey()')
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/ai/turns'
                                 and response.request.method == 'POST') as sent:
            page.locator('#chatSend').tap()
        assert sent.value.ok, sent.value.text
        expect(page.get_by_text('Fictional acknowledgement', exact=True).last).to_be_visible()
        assert key and page.evaluate('(key) => sessionStorage.getItem(key) === null', key)
        after_send = page.evaluate('() => ({sessionId: state.sessionId, key: cxComposerKey()})')
        assert after_send['sessionId'] and after_send['key'] != key
        assert page.evaluate('(key) => sessionStorage.getItem(key) === null', after_send['key'])
        assert page.evaluate("Object.keys(localStorage).filter(key => key.startsWith('studioos-chat-composer:')).length === 0")
        assert len(requests) == 2 and max(requests) <= 30_000
        assert _tickets() == before_tickets
        assert not screen.errors, screen.errors


# Include recovery in the browser suite that CI actually collects.
from tests.test_agent_work_notes import drafts, model  # noqa: E402,F401
from tests.test_chat_v2_pilot_flows import one_company  # noqa: E402,F401


def _tiny_png(seed=0):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    raw = zlib.compress(bytes([0, (30 + seed) % 256, 80, 120]))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0)) + chunk(b'IDAT', raw) + chunk(b'IEND', b'')


@pytest.mark.parametrize('width', [360, 390])
def test_expense_receipt_retry_reuses_one_stage_until_approval(admin, browser, monkeypatch, tmp_path, width):
    """The receipt is accepted locally, its acknowledgement is lost, and Retry reuses the same staged file."""
    from tests.check_screens_smoke import ORIGIN
    from tests.test_v0100_one_graph import add_user, client_for
    from tests.test_v0914_chart_of_accounts import approve, books

    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_PROVIDER', 'demo')
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'receipts'))
    monkeypatch.setattr(intake_wiring, 'SCANNER', FakeScanner())
    books(admin)
    png = _tiny_png()
    upload_requests = []
    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('assistant')

        def accept_then_timeout(route):
            req = route.request
            if req.method == 'POST' and urlsplit(req.url).path == '/api/expense-images':
                upload_requests.append(req.post_data_json)
                if len(upload_requests) > 1:
                    return route.fallback()
                accepted = admin.post('/api/expense-images', content=req.post_data_buffer, headers={
                    'Content-Type': 'application/json', 'X-CSRF-Token': admin.cookies.get('studioos_csrf', '')})
                assert accepted.status_code == 200, accepted.text
                route.fulfill(status=408, json={'detail': 'Fictional acknowledgement was lost'})
            else:
                route.fallback()

        page.route(ORIGIN + '/api/expense-images', accept_then_timeout)
        page.locator('#chatInput').fill('Record expense Rs 120 for transport by cash; No vendor: Fictional street taxi')
        page.locator('#chatFiles').set_input_files({'name': 'fictional-taxi.png', 'mimeType': 'image/png', 'buffer': png})
        page.locator('#chatSend').click()
        expect(page.get_by_role('button', name='Retry', exact=True).last).to_be_visible()
        assert len(upload_requests) == 1
        with SessionLocal() as db:
            rows = list(db.scalars(select(IntakeItem).where(IntakeItem.external_id.like('ask-receipt-upload:%'))))
            assert len(rows) == 1 and rows[0].external_id and rows[0].external_id.startswith('ask-receipt-upload:')
            staged_id = rows[0].id
            assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 0
            assert db.scalar(select(func.count()).select_from(RecordAttachment)) == 0

        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/ai/turns'
                                  and response.request.method == 'POST') as drafted:      # words with a file are a chat turn now
            page.get_by_role('button', name='Retry', exact=True).last.click()
        assert drafted.value.ok, drafted.value.text
        card = admin.get('/api/chat/history/' + drafted.value.json()['session_id']).json()['card']
        reply = {'ticket_id': card['id'], 'preview': card}
        assert len(upload_requests) == 2
        assert upload_requests[0] == upload_requests[1]
        with SessionLocal() as db:
            rows = list(db.scalars(select(IntakeItem).where(IntakeItem.external_id.like('ask-receipt-upload:%'))))
            proposals = list(db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.item_type == 'finance_expense')))
            assert len(rows) == 1 and rows[0].id == staged_id
            preview = reply['preview']['items']
            assert len(preview) == 1 and preview[0]['item_type'] == 'finance_expense'
            assert preview[0]['after']['receipt_ids'] == [staged_id]
            assert len(proposals) == 1 and proposals[0].after_data['receipt_ids'] == [staged_id]
            assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 0
            assert db.scalar(select(func.count()).select_from(RecordAttachment)) == 0
            assert proposals[0].ticket_id == reply['ticket_id']

        saved = approve(admin, reply)
        assert saved.status_code == 200, saved.text
        with SessionLocal() as db:
            expense = db.scalar(select(FinanceExpense))
            link = db.scalar(select(RecordAttachment))
            assert expense is not None and link is not None
            assert link.kind == 'expense' and link.record_id == expense.id and link.intake_item_id == staged_id
            assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 1
            assert db.scalar(select(func.count()).select_from(RecordAttachment)) == 1

        # Identical bytes with a new request key or another user are distinct intentional uploads.
        first_key = upload_requests[0]['request_key']
        csrf = admin.cookies.get('studioos_csrf', '')
        payload = {'filename': 'fictional-taxi.png', 'base64': base64.b64encode(png).decode(), 'request_key': first_key}
        same_user_retry = admin.post('/api/expense-images', json=payload, headers={'X-CSRF-Token': csrf})
        assert same_user_retry.status_code == 200 and same_user_retry.json()['id'] == staged_id
        changed_file = {**payload, 'base64': base64.b64encode(_tiny_png(1)).decode()}
        assert admin.post('/api/expense-images', json=changed_file, headers={'X-CSRF-Token': csrf}).status_code == 409
        payload['request_key'] = f'{first_key}-new-selection'
        separate = admin.post('/api/expense-images', json=payload, headers={'X-CSRF-Token': csrf})
        assert separate.status_code == 200 and separate.json()['id'] != staged_id
        add_user(admin, 'fictional.receipt.retry.other', 'accounts')
        other = client_for('fictional.receipt.retry.other')
        try:
            other_resp = other.post('/api/expense-images', json={'filename': 'fictional-taxi.png',
                'base64': base64.b64encode(png).decode(), 'request_key': first_key},
                headers={'X-CSRF-Token': other.cookies.get('studioos_csrf', '')})
            assert other_resp.status_code == 200 and other_resp.json()['id'] not in (staged_id, separate.json()['id'])
        finally:
            other.close()
        assert not screen.errors, screen.errors


@pytest.mark.parametrize('width', [360, 390])
def test_phone_expense_timeout_after_admission(admin, one_company, model, drafts, browser, width, monkeypatch, tmp_path):
    """The server finishes, but the phone receives a timeout instead of the first acknowledgement."""
    from tests.check_pr_c_recovery_browser import _counts, _expense_args, _lake_house, _login, _call, _text
    from tests.check_screens_smoke import ORIGIN
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    project, _ = _lake_house()
    replies, _ = model
    replies.extend([_call('draft_action', _expense_args(project), 'first'),
                    _text('Your expense is ready for you to check and approve.')])
    attempts = []

    with _login('site.dw') as site, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, site)
        page = screen.page
        screen.open_view('assistant')

        def timeout_once(route):
            req = route.request
            if req.method != 'POST':
                return route.fallback()
            attempts.append(req.post_data_json['client_request_id'])
            if len(attempts) > 1:
                return route.fallback()
            response = site.post('/api/ai/turns', content=req.post_data_buffer, headers={
                'Content-Type': 'application/json', 'X-CSRF-Token': site.cookies.get('studioos_csrf', '')})
            assert response.is_success, response.text
            route.fulfill(status=408, json={'detail': 'Fictional acknowledgement timeout'})

        page.route(ORIGIN + '/api/ai/turns', timeout_once)
        page.locator('#chatInput').fill('add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
        page.locator('#chatSend').click()
        expect(page.get_by_text('Draft ready for your approval', exact=False).last).to_be_visible(timeout=15000)
        assert len(attempts) == 2 and attempts[0] and attempts[0] == attempts[1]
        assert _counts() == (1, 0)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.reload()
        screen.open_view('assistant')
        expect(page.locator('#chatInput')).to_be_visible()
        assert _counts() == (1, 0)
        assert not screen.errors, screen.errors


# M84: CI runs browser checks in this module, not in the SQLite/PostgreSQL shards.
@pytest.mark.parametrize("width", [360,390])
def test_custom_record_answer_hidden_after_membership_revocation(width, world, model, drafts, browser, monkeypatch):
    from sqlalchemy import delete
    from studioos.db import FlexibleRecord, User
    from tests.test_chat_v2_pilot_flows import _ask, _call, _text, _login, _sources, _result_told
    from tests.test_data_workspace import _workspace
    from tests.test_data_workspace_ontology import _add_type

    monkeypatch.setenv("STUDIOOS_CHAT_V2","true")
    monkeypatch.setenv("STUDIOOS_TURN_WORKER","inline")
    project, other = world
    with SessionLocal() as db:
        _add_type(db,'fict_site_note',[{'name':'topic','type':'text','required':False,'meaning':'Topic of the note'}])
        db.add(FlexibleRecord(record_type='fict_site_note', project_id=project,data={'topic':'Fictional ceiling inspection'}))
        db.add(FlexibleRecord(record_type='fict_site_note', project_id=other,data={'topic':'Fictional unrelated inspection'}))
        db.commit()
    replies, bodies = model
    replies.append(_call("query",{"sql":"SELECT project_id, topic FROM record_fict_site_note"}))
    answer="Fictional ceiling inspection is the site note."
    replies.append(_text(answer))
    site=_login("site.dw")
    try:
        out=_ask(site,"What site notes are there for my project?")
        assert answer in out["reply"],out
        assert "Fictional ceiling inspection" in _result_told(bodies[1]), _result_told(bodies[1])
        assert "Fictional unrelated inspection" not in _result_told(bodies[1])
        sid=out["session_id"]
        print("recorded sources",_sources(sid))
        options=dict(viewport={"width":width,"height":844},is_mobile=True,has_touch=True,service_workers="block")
        def show_history(ctx):
            screen=Screen(ctx,site,timeout=20000,wait_until="domcontentloaded")
            p=screen.page; screen.open_view("assistant")
            p.get_by_role("button",name="Past conversations",exact=True).tap()
            p.locator('[data-action="cx-open-session"][data-id="'+sid+'"]').tap()
            return screen,p
        with browser.new_context(**options) as ctx:
            s,p=show_history(ctx)
            expect(p.locator("#chatMessages")).to_contain_text(answer)
            assert not s.errors,s.errors
        with SessionLocal() as db:
            user=db.scalar(select(User).where(User.username=="site.dw"))
            db.execute(delete(ProjectMember).where(ProjectMember.user_id==user.id))
            db.commit()
        ws = _workspace("site.dw")
        try:
            from studioos import data_workspace as dw
            if "record_fict_site_note" in ws.tables:
                assert dw.query(ws,"SELECT topic FROM record_fict_site_note")["rows"] == []
        finally:
            ws.close()
        with browser.new_context(**options) as ctx:
            s,p=show_history(ctx)
            expect(p.locator("#chatMessages")).to_contain_text("Part of this answer used records you can no longer see, so it is hidden.")
            expect(p.locator("#chatMessages")).not_to_contain_text(answer)
            assert not s.errors,s.errors
        print(width,"actual chat history hides formerly authorized fictional custom record answer")
    finally:
        site.close()
