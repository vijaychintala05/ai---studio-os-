"""Exercise the real chat UI with metering and a scripted provider, not real AI."""
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from sqlalchemy import select

from studioos.db import ProjectMember, SessionLocal
from tests.check_screens_smoke import Screen, browser  # noqa: F401
from tests.check_task_assignee_enter import _phone
from tests.test_agent_chat_metering import _result, metered  # noqa: F401
from tests.test_agent_draft_wiring import _admin_id, _ids, _tool
from tests.test_data_workspace import world  # noqa: F401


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
            with page.expect_response(lambda r: urlsplit(r.url).path in ('/api/chat', '/api/chat/stream')
                                      and r.request.method == 'POST'):
                page.locator('#chatSend').tap()

        send('How many tasks are open?')
        expect(page.get_by_text('1 task is open.', exact=True).last).to_be_visible()
        send('Add me to Fictional Lake House.')
        expect(page.get_by_text('Ready for you to approve.', exact=True).last).to_be_visible()
        assert not has_record()
        approve = page.get_by_role('button', name='Approve and save', exact=True).last
        expect(approve).to_be_visible()
        with page.expect_response(lambda r: (urlsplit(r.url).path == '/api/chat/card-action'
                                 or urlsplit(r.url).path.endswith('/approve-and-save'))
                                  and r.request.method == 'POST') as saved:
            approve.tap()
        assert saved.value.ok
        expect(page.get_by_text('Saved. The record is now in StudioOS', exact=False).last).to_be_visible()
        assert has_record()
        assert not script and len(requests) == 7 and max(requests) <= 30_000
