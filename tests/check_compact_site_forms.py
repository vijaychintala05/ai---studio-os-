"""Site snag, site report, site expense, drawing, milestone, RFI, quantity and person: the same small form as New task.

Fictional data only. Runs the real app in-process through the Screen harness."""
import pytest
from playwright.sync_api import expect

from .check_compact_forms import _fits, _shot
from .check_screens_smoke import Screen, browser, finance_setup  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for

def install_pack(admin, key):
    """The owner adds a business pack and approves it, the way Records and workflows does."""
    found = admin.get(f'/api/graph/packs/{key}').json()
    made = write(admin, 'post', '/api/universal/proposals', {'kind': 'metadata_pack_install', 'evidence': 'Fictional set-up', 'data': {
        'pack': key, 'version': found['pack']['version'], 'sha256': found['sha256']}})
    assert made.status_code == 200, made.text
    assert write(admin, 'post', f"/api/tickets/{made.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    assert admin.get(f'/api/graph/packs/{key}').json()['installed']


def switch_off(admin, pid):
    done = write(admin, 'post', '/api/site/save', {'kind': 'setting', 'data': {'project_id': pid, 'enabled': False}, 'request_key': f'fictional-off-{pid}'})
    assert done.status_code == 200 and done.json()['saved'], done.text


SIZES = pytest.mark.parametrize('width,height', [(1280, 800), (390, 844)])


def _project(admin, name='Fictional Lake House'):
    return approved_form(admin, 'post', '/api/projects', {'name': name}).json()['id']


def _screen(browser, client, width, height, view='home'):  # noqa: F811
    context = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block')
    screen = Screen(context, client)
    screen.open_view(view)
    return screen, screen.page


def _new(page, item):
    page.locator('#senseQuickNewBtn').click()
    page.locator(f'#senseQuickNewMenu [data-sense-new="{item}"]').click()


def _value(box, ident):
    return box.locator(f'.fchip:has(#{ident}) .fchip-value')


@SIZES
def test_a_snag_is_added_from_new_even_when_site_work_was_switched_off(admin, browser, width, height):  # noqa: F811
    pid = _project(admin)
    screen, page = _screen(browser, admin, width, height)
    _new(page, 'snag-new')
    box = page.locator('#swSheet')
    expect(box.get_by_text('Snags are kept in the Work pack', exact=False)).to_be_visible()      # said before anything is typed
    expect(box.get_by_role('button', name='Open Records and workflows')).to_be_visible()
    box.get_by_role('button', name='Close').click()
    install_pack(admin, 'work')
    switch_off(admin, pid)
    _new(page, 'snag-new')
    box.locator('#sw-title').fill('Fictional shutter gap')
    box.locator('#sw-project').select_option(str(pid))
    expect(box.get_by_text('Site work is off for Fictional Lake House', exact=False)).to_be_visible()
    _shot(page, f'snag-off-{width}')
    box.get_by_role('button', name='Switch on site work').click()
    expect(box.locator('#sw-place')).to_be_visible()
    expect(box.locator('#sw-title')).to_have_value('Fictional shutter gap')          # nothing typed is lost
    expect(_value(box, 'sw-project')).to_have_text('Fictional Lake House')
    box.get_by_role('button', name='Save snag').click()
    expect(box.locator('#swError')).to_have_text('Say where it is.')
    box.locator('#sw-place').fill('Kitchen')
    box.locator('#sw-severity').select_option('High')
    expect(box.locator('.fchip.tp-tone-high:has(#sw-severity)')).to_have_count(1)
    box.get_by_role('button', name='More details', exact=True).click()
    box.locator('#sw-detail').fill('Left side, about 4 mm')
    _shot(page, f'snag-{width}')
    box.get_by_role('button', name='Save snag').click()
    expect(page.get_by_text('Snag saved.', exact=True)).to_be_visible()
    snag = admin.get(f'/api/site/home?project_id={pid}').json()['project']['snags'][0]
    assert (snag['title'], snag['place'], snag['severity'], snag['detail']) == ('Fictional shutter gap', 'Kitchen', 'High', 'Left side, about 4 mm')
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


def test_someone_who_cannot_switch_site_work_on_is_told_who_can(admin, browser):  # noqa: F811
    pid = _project(admin)
    install_pack(admin, 'work')
    switch_off(admin, pid)
    add_user(admin, 'fictional.site.eng', 'site_engineer')
    uid = next(u['id'] for u in admin.get('/api/users').json() if u['username'] == 'fictional.site.eng')
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]}).status_code == 200
    screen, page = _screen(browser, client_for('fictional.site.eng'), 390, 844)
    _new(page, 'snag-new')
    box = page.locator('#swSheet')
    if box.locator('#sw-project').input_value() != str(pid):
        box.locator('#sw-project').select_option(str(pid))
    expect(box.get_by_text('Ask a manager to switch it on.', exact=False)).to_be_visible()
    expect(box.get_by_role('button', name='Switch on site work')).to_have_count(0)
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


@SIZES
def test_the_plain_site_report_needs_three_things_and_the_rest_unfolds(admin, browser, width, height):  # noqa: F811
    pid = _project(admin)
    switch_off(admin, pid)                             # the plain form is for a site without site work
    screen, page = _screen(browser, admin, width, height)
    _new(page, 'site-report')
    dialog = page.locator('#entryDialog[open]')
    expect(dialog.locator('.fc')).to_be_visible()
    box = _fits(page, dialog)
    assert box['height'] <= 420, box
    expect(dialog.locator('.fc :required')).to_have_count(4)
    _shot(page, f'site-report-{width}')
    dialog.locator('#f-work_done').fill('Fictional shuttering done\nSecond bay started')
    dialog.locator('#f-people_on_site').fill('12')
    dialog.get_by_role('button', name='Delays or problems', exact=True).click()
    dialog.locator('#f-issues').fill('Fictional cement late')
    page.evaluate("document.getElementById('entryDialog').close()")                  # the phone keeps the draft, and shows all of it again
    _new(page, 'site-report')
    expect(dialog.locator('#f-issues')).to_be_visible()
    expect(dialog.locator('#f-issues')).to_have_value('Fictional cement late')
    _shot(page, f'site-report-filled-{width}')
    dialog.get_by_role('button', name='Save site report').click()
    expect(page.get_by_text('Site report saved.', exact=True)).to_be_visible()
    note = next(x for x in admin.get('/api/site-reports').json() if x['project_id'] == pid)['note']
    assert 'Fictional shuttering done' in note and 'People on site: 12' in note and 'Delays or problems: Fictional cement late' in note
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


@SIZES
def test_a_site_expense_shows_its_amount_large_and_its_choices_as_chips(admin, browser, width, height):  # noqa: F811
    finance_setup(admin)
    _project(admin)
    screen, page = _screen(browser, admin, width, height)
    _new(page, 'expense-new')
    dialog = page.locator('#entryDialog[open]')
    expect(dialog.locator('#se-photo')).to_be_visible()
    _fits(page, dialog)
    expect(dialog.locator('#f-amount')).to_be_visible()
    expect(_value(dialog, 'se-date')).to_have_text('Today')
    dialog.locator('#se-vendor_id').select_option('suggest')
    expect(dialog.locator('#se-suggested-vendor')).to_be_visible()
    dialog.locator('#f-title').fill('Fictional tea for the crew')
    dialog.locator('#f-amount').fill('1,200')
    _shot(page, f'site-expense-{width}')
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


@SIZES
def test_a_new_person_asks_four_things_first(admin, browser, width, height):  # noqa: F811
    screen, page = _screen(browser, admin, width, height)
    _new(page, 'person-new')
    dialog = page.locator('#entryDialog[open]')
    expect(dialog.locator('.fc')).to_be_visible()
    _fits(page, dialog)
    expect(dialog.locator('.fc :required')).to_have_count(4)
    dialog.locator('#f-display_name').fill('Fictional Asha')
    dialog.locator('#f-username').fill('fictional.asha')
    dialog.locator('#f-password').fill('Fictional-pass-12345')
    dialog.locator('#f-role').select_option('accounts')
    dialog.get_by_role('button', name='Add detail').click()
    dialog.get_by_role('button', name='Designation', exact=True).click()
    page.keyboard.type('Fictional lead')
    _shot(page, f'person-{width}')
    dialog.locator('#saveEntry').click()
    expect(dialog).to_have_count(0)
    row = next(u for u in admin.get('/api/users').json() if u['username'] == 'fictional.asha')
    assert (row['display_name'], row['role']) == ('Fictional Asha', 'accounts')
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


@SIZES
def test_drawing_milestone_rfi_and_quantity_open_from_their_lists(admin, browser, width, height):  # noqa: F811
    pid = _project(admin)
    screen, page = _screen(browser, admin, width, height, 'workmgmt')
    shut = page.locator('dialog.fc-dialog')

    page.get_by_role('button', name='New drawing').click()
    form = page.locator('#wmDrawingForm')
    form.locator('#wmDrwTitle').fill('Fictional ground plan')
    form.locator('#wmDrwNo').fill('A-101')
    expect(form.locator('#wmRevisionAssignee')).to_be_hidden()
    form.get_by_role('switch', name='Send for revision').click()
    expect(form.locator('#wmRevisionAssignee')).to_be_visible()
    _fits_box(page, shut)
    _shot(page, f'drawing-{width}')
    form.get_by_role('switch', name='Send for revision').click()
    form.get_by_role('button', name='Save drawing').click()
    expect(shut).to_have_count(0)
    expect(page.locator('#mainContent')).to_contain_text('Fictional ground plan')

    page.locator('[data-wm-tab="milestones"]').click()
    page.get_by_role('button', name='New milestone').click()
    page.locator('#wmMsTitle').fill('Fictional sign-off')
    page.locator('#wmMsTarget').fill('2099-05-01')
    _shot(page, f'milestone-{width}')
    page.keyboard.press('Control+Enter')
    expect(shut).to_have_count(0)
    expect(page.locator('#mainContent')).to_contain_text('Fictional sign-off')

    page.locator('[data-wm-tab="rfiboq"]').click()
    page.get_by_role('button', name='New RFI or submittal').click()
    page.locator('#wmRfiTitle').fill('Fictional lintel level')
    page.locator('#wmRfiNo').fill('RFI-9')
    _shot(page, f'rfi-{width}')
    page.get_by_role('button', name='Save RFI').click()
    expect(shut).to_have_count(0)
    expect(page.locator('#mainContent')).to_contain_text('Fictional lintel level')

    page.get_by_role('button', name='New quantity item').click()
    page.locator('#wmBoqDesc').fill('Fictional marble floor')
    page.locator('#wmBoqCode').fill('FLR-1')
    page.locator('#wmBoqPlan').fill('120')
    _fits_box(page, shut)
    _shot(page, f'boq-{width}')
    page.get_by_role('button', name='Add BOQ item').click()
    expect(shut).to_have_count(0)
    expect(page.locator('#mainContent')).to_contain_text('Fictional marble floor')
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


def _fits_box(page, dialog):
    dialog.evaluate('el => Promise.all(el.getAnimations({subtree: true}).map(a => a.finished))')
    box = dialog.bounding_box()
    size = page.viewport_size
    assert box['x'] >= 0 and box['x'] + box['width'] <= size['width'] + 1 and box['y'] + box['height'] <= size['height'] + 1
    assert dialog.locator('.fc-fields').evaluate('el => el.scrollWidth <= el.clientWidth + 1')


def test_with_nothing_set_a_snag_needs_no_switch_at_all(admin, browser):  # noqa: F811
    pid = _project(admin)
    install_pack(admin, 'work')
    screen, page = _screen(browser, admin, 390, 844)
    _new(page, 'snag-new')
    box = page.locator('#swSheet')
    expect(box.get_by_role('button', name='Switch on site work')).to_have_count(0)
    box.locator('#sw-title').fill('Fictional loose handle')
    box.locator('#sw-place').fill('Hall')
    box.get_by_role('button', name='Save snag').click()
    expect(page.get_by_text('Snag saved.', exact=True)).to_be_visible()
    assert admin.get(f'/api/site/home?project_id={pid}').json()['project']['snags'][0]['title'] == 'Fictional loose handle'
    assert not screen.errors, sorted(screen.errors)
    page.context.close()
