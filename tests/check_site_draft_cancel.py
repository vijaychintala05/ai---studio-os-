"""Chromium coverage for discarding a project-scoped site draft."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser
from .check_compact_site_forms import switch_off
from .conftest import write
from .test_snag_photos import png
from .test_v025_site_expense_flow import site
from .test_v098_universal_accounting import finance_setup


@pytest.mark.parametrize('width', [360, 390])
@pytest.mark.parametrize('action,field', [('site-report', '#f-work_done'), ('expense-new', '#f-title')])
def test_site_draft_cancel_with_scoped_project(admin, browser, site, width, action, field):
    mine, other, engineer, _, _ = site
    engineer_id = engineer.get('/api/auth/me').json()['user']['id']
    assert write(admin, 'put', f'/api/projects/{other}/members', {'user_ids': [engineer_id]}).status_code == 200
    finance_setup(admin)
    switch_off(admin, mine)
    switch_off(admin, other)                           # the plain report form is for a site without site work
    with browser.new_context(viewport={'width': width, 'height': 844}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, engineer)
        page = screen.page
        page.wait_for_function('state.projects.length === 2')
        project = page.evaluate('() => {ovSetScope(state.projects[1]); return state.projects[1].id}')
        form = page.locator('#entryDialog')
        prompt = page.locator('#actionDialog')
        writes = []
        page.on('request', lambda req: writes.append(req.url) if req.method == 'POST' else None)

        def open_form():
            page.locator('#senseQuickNewBtn').tap()
            page.locator(f'#senseQuickNewMenu [data-sense-new="{action}"]').tap()
            expect(form.locator('#f-project_id')).to_have_value(str(project))
            if action == 'expense-new':
                expect(form.locator('#se-photo')).to_be_visible()

        open_form()
        form.locator('#cancelModal').tap()
        expect(form).to_be_hidden()
        open_form()
        form.locator(field).fill('Fictional site delivery')
        if action == 'expense-new':
            form.locator('#se-photo').set_input_files({
                'name': 'fictional.png', 'mimeType': 'image/png', 'buffer': png(),
            })
        form.locator('#cancelModal').tap()
        expect(prompt).to_be_visible()
        expect(prompt).not_to_contain_text('Fictional site delivery')
        prompt.locator('#actionDialogCancel').tap()
        expect(form.locator(field)).to_have_value('Fictional site delivery')
        if action == 'expense-new':
            assert form.locator('#se-photo').evaluate('el => el.files.length') == 1
        form.locator('#closeModal').tap()
        open_form()
        expect(form.locator(field)).to_have_value('Fictional site delivery')
        if action == 'expense-new':
            expect(form.locator('#se-missing-photo')).to_be_visible()
            expect(form.locator('#se-without-photo')).not_to_be_checked()
            expect(form.locator('#saveEntry')).to_have_text('Send for approval')
            # A pending receipt alone still needs an explicit discard.
            form.locator(field).fill('')
        form.locator('#cancelModal').tap()
        prompt.get_by_role('button', name='Discard draft').tap()
        expect(form).to_be_hidden()
        open_form()
        expect(form.locator(field)).to_have_value('')
        expect(form.locator('#entryDraftBar')).to_have_count(0)
        form.locator('#cancelModal').tap()
        expect(form).to_be_hidden()
        assert writes == []
        assert not screen.errors, sorted(screen.errors)
