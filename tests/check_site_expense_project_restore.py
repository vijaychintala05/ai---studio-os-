import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen, browser
from .conftest import write
from .test_snag_photos import png
from .test_v025_site_expense_flow import site
from .test_v098_universal_accounting import finance_setup

@pytest.mark.parametrize('width', [360,390])
def test_expense_restore_across_scope(admin, browser, site, width):
    mine, other, engineer, _, _ = site
    uid = engineer.get('/api/auth/me').json()['user']['id']
    assert write(admin, 'put', f'/api/projects/{other}/members', {'user_ids':[uid]}).is_success
    finance_setup(admin)
    with browser.new_context(viewport={'width':width,'height':844},has_touch=True,is_mobile=True,service_workers='block') as context:
        screen=Screen(context,engineer,timeout=20000,wait_until='domcontentloaded')
        p=screen.page
        form=p.locator('#entryDialog')
        posts=[]
        p.on('request',lambda req: posts.append(req.url) if req.method=='POST' else None)
        def choose(pid):
            p.get_by_role('button',name='Choose project',exact=True).tap()
            p.locator(f'[data-ov="pick-scope"][data-id="{pid}"]').tap()
        def expense():
            p.locator('#senseQuickNewBtn').tap()
            p.locator('#senseQuickNewMenu [data-sense-new="expense-new"]').tap()
            expect(form.locator('#se-photo')).to_be_visible()
        title=form.locator('#f-title')
        project=form.locator('#f-project_id')
        choose(mine)
        expense()
        expect(project).to_have_value(str(mine))
        title.fill('Fictional Villa delivery expense')
        form.locator('#se-photo').set_input_files({'name':'fictional.png','mimeType':'image/png','buffer':png()})
        form.locator('#closeModal').tap()
        expect(form).to_be_hidden()
        choose(other)
        with p.expect_response(lambda r: '/api/site-expenses/options?' in r.url) as options:
            expense()
        assert options.value.status==200
        assert options.value.url.endswith(f'project_id={mine}'), options.value.url
        expect(project).to_have_value(str(mine))
        expect(title).to_have_value('Fictional Villa delivery expense')
        expect(form.locator('#se-missing-photo')).to_be_visible()
        expect(form.locator('#entryDraftBar')).to_contain_text('Draft restored from earlier.')

        # A held B response must not replace A's options after reselection.
        pending = []
        def hold_other(route):
            pending.append(route)
        p.route(f'**/api/site-expenses/options?project_id={other}', hold_other)
        project.select_option(str(other))
        expect(form.locator('#saveEntry')).to_be_disabled()
        with p.expect_response(lambda r: r.url.endswith(f'/api/site-expenses/options?project_id={mine}')):
            project.select_option(str(mine))
        expect(form.locator('#saveEntry')).to_be_enabled()
        assert len(pending)==1
        with p.expect_response(lambda r: r.url.endswith(f'/api/site-expenses/options?project_id={other}')):
            pending.pop().fulfill(status=503,json={'detail':'Fictional old response'})
        expect(project).to_have_value(str(mine))
        expect(form.locator('#se-missing-photo')).to_be_visible()
        expect(form.locator('#saveEntry')).to_be_enabled()
        p.unroute(f'**/api/site-expenses/options?project_id={other}', hold_other)

        with p.expect_response(lambda r: r.url.endswith(f'/api/site-expenses/options?project_id={other}')):
            form.get_by_role('button',name='Start fresh').tap()
        expect(project).to_have_value(str(other))
        expect(title).to_have_value('')
        expect(form.locator('#se-missing-photo')).to_be_hidden()
        expect(form.locator('#entryDraftBar')).to_have_count(0)
        assert not posts
