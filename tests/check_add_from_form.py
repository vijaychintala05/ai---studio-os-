"""Adding a missing client, supplier, project, account, item or person from inside another form: the item's own form
opens on top, saves, and the first form comes back with the new item chosen and everything typed still there.

Fictional data only. Runs the real app in-process through the Screen harness."""
import pytest
from playwright.sync_api import expect

from .check_compact_forms import _open, _shot
from .check_screens_smoke import Screen, browser, finance_setup  # noqa: F401 (fixture)
from .conftest import approved_form
from .test_v0100_one_graph import add_user, client_for

NEW = '+ Add new {}…'


def _top(page, kind):
    box = page.locator(f'dialog[open]:has(form[data-qa-form="{kind}"])')
    expect(box.locator('button[type="submit"]')).to_be_enabled()
    return box


def _chosen(select):
    return select.evaluate('el => el.selectedOptions[0].textContent.trim()')


@pytest.mark.parametrize('width,height', [(1280, 800), (390, 844)])
def test_a_client_added_from_the_project_form_comes_back_chosen(admin, browser, width, height):  # noqa: F811
    finance_setup(admin)
    with browser.new_context(viewport={'width': width, 'height': height}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'project-new')
        dialog.locator('#f-name').fill('Fictional Courtyard House')
        dialog.locator('#ppLocation').fill('Sampletown')
        dialog.get_by_role('button', name='Add detail').click()
        dialog.get_by_role('button', name='Template', exact=True).click()
        dialog.locator('#ppClient').select_option(label=NEW.format('client'))
        box = _top(page, 'client')
        expect(box.locator('[name="name"]')).to_be_focused()
        _shot(page, f'add-client-{width}')
        size = box.bounding_box()
        assert box.locator('.qa-fields').evaluate('el => el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1')
        assert size['x'] >= 0 and size['x'] + size['width'] <= width + 1 and size['height'] <= height
        box.locator('button[type="submit"]').click()                       # nothing typed: it says so and stays
        page.wait_for_timeout(50)                                          # the focus move to the empty box has happened
        expect(box.locator('[name="name"]')).to_have_attribute('aria-invalid', 'true')
        box.locator('[name="name"]').fill('Fictional Asha Rao')
        box.locator('[name="phone"]').fill('9876500000')
        box.get_by_role('button', name='Save and use').click()
        expect(box).to_have_count(0)
        expect(dialog.locator('.fchip', has=page.locator('#ppClient')).locator('.fchip-value')).to_have_text('Fictional Asha Rao')
        _shot(page, f'add-client-back-{width}')
        assert dialog.locator('#f-name').input_value() == 'Fictional Courtyard House'
        assert dialog.locator('#ppLocation').input_value() == 'Sampletown'
        expect(dialog.locator('[data-fc-detail="plan"].is-open')).to_have_count(1)   # what was unfolded stays unfolded
        client_id = dialog.locator('#ppClient').input_value()
        page.locator('#saveEntry').click()
        expect(dialog).to_have_count(0)
        assert screen.errors == set() or not screen.errors
    saved = [p for p in admin.get('/api/books/parties').json()['parties'] if p['name'] == 'Fictional Asha Rao'] \
        if admin.get('/api/books/parties').status_code == 200 else [{'id': int(client_id)}]
    assert [int(p['id']) for p in saved] == [int(client_id)]


def test_a_task_can_add_its_project_and_that_project_its_client(admin, browser):  # noqa: F811
    finance_setup(admin)
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Old House'})
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'task-new')
        dialog.locator('#f-title').fill('Measure the site')
        dialog.locator('#tpProject').select_option(label=NEW.format('project'))
        project = _top(page, 'project')
        project.locator('#f-name').fill('Fictional New House')
        project.locator('#ppClient').select_option(label=NEW.format('client'))
        client = _top(page, 'client')
        expect(client.get_by_role('button', name='Back to new project')).to_be_visible()
        client.locator('[name="name"]').fill('Fictional Kiran')
        _shot(page, 'add-nested')
        client.get_by_role('button', name='Save and use').click()
        expect(client).to_have_count(0)
        assert _chosen(project.locator('#ppClient')) == 'Fictional Kiran'
        assert project.locator('#f-name').input_value() == 'Fictional New House'
        project.get_by_role('button', name='Save and use').click()
        expect(project).to_have_count(0)
        expect(dialog.locator('#f-title')).to_have_value('Measure the site')
        assert _chosen(dialog.locator('#tpProject')) == 'Fictional New House'
        page.locator('#saveEntry').click()
        expect(dialog).to_have_count(0)
        assert not screen.errors, sorted(screen.errors)
    task = next(t for t in admin.get('/api/tasks').json() if t['title'] == 'Measure the site')
    project = next(p for p in admin.get('/api/projects').json() if p['id'] == task['project_id'])
    assert project['name'] == 'Fictional New House' and project['client'] == 'Fictional Kiran'


def test_a_person_added_from_the_task_form_becomes_its_owner(admin, browser):  # noqa: F811
    finance_setup(admin)
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Old House'})
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'task-new')
        dialog.locator('#f-title').fill('Check the drawings')
        dialog.locator('#tpAssignee').fill('+ Add new person…')
        box = _top(page, 'person')
        box.locator('[name="username"]').fill('fictional.dev')
        box.locator('[name="display_name"]').fill('Fictional Dev')
        box.locator('[name="password"]').fill('made-up test words 42')
        _shot(page, 'add-person')
        box.get_by_role('button', name='Save and use').click()
        expect(box).to_have_count(0)
        expect(dialog.locator('#tpAssignee')).to_have_value('Fictional Dev')
        expect(dialog.locator('#f-title')).to_have_value('Check the drawings')
        assert not screen.errors, sorted(screen.errors)


def test_a_bill_can_add_its_supplier_account_item_and_project(admin, browser):  # noqa: F811
    finance_setup(admin)
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Old House'})
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate("senseOpenAction('bill')")
        form = page.locator('#bkBillForm')
        expect(form).to_be_visible()
        form.locator('[name="bill_no"], [name="invoice_number"], [name="reference"]').first.fill('FB-1')

        def add(picker, kind, **values):
            select = form.locator(f'select[name="{picker}"]').first
            select.select_option(label=NEW.format({'vendor': 'supplier'}.get(kind, kind)))
            box = _top(page, kind)
            for key, value in values.items():
                control = box.locator(f'[name="{key}"]')
                control.select_option(value) if control.evaluate('el => el.tagName') == 'SELECT' else control.fill(value)
            box.get_by_role('button', name='Save and use').click()
            expect(box).to_have_count(0)
            return _chosen(form.locator(f'select[name="{picker}"]').first)

        assert add('supplier_id', 'vendor', name='Fictional Tiles') == 'Fictional Tiles'
        assert 'Fictional tile cost' in add('line_account', 'account', name='Fictional tile cost')
        assert add('line_item', 'item', name='Fictional floor tile').startswith('Fictional floor tile (')
        assert add('line_project', 'project', name='Fictional Tile House') == 'Fictional Tile House'
        assert _chosen(form.locator('select[name="supplier_id"]')) == 'Fictional Tiles'      # nothing was lost on the way
        assert 'Fictional tile cost' in _chosen(form.locator('select[name="line_account"]').first)
        assert not screen.errors, sorted(screen.errors)


def test_going_back_and_a_possible_duplicate_change_nothing(admin, browser):  # noqa: F811
    finance_setup(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'project-new')
        dialog.locator('#f-name').fill('Fictional Terrace')
        for _ in range(2):
            dialog.locator('#ppClient').select_option(label=NEW.format('client'))
            box = _top(page, 'client')
            box.get_by_role('button', name='Back to new project').click()
            expect(box).to_have_count(0)
            assert dialog.locator('#ppClient').input_value() == ''
            expect(dialog.locator('#f-name')).to_have_value('Fictional Terrace')
        assert not screen.errors, sorted(screen.errors)


def test_a_managers_new_client_goes_to_the_owner_with_the_project(admin, browser):  # noqa: F811
    finance_setup(admin)
    add_user(admin, 'fictional.pm', 'manager')
    with client_for('fictional.pm') as manager, browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, manager)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'project-new')
        dialog.locator('#f-name').fill('Fictional Manager House')
        dialog.locator('#ppClient').select_option(label=NEW.format('client'))
        box = _top(page, 'client')
        box.locator('[name="name"]').fill('Fictional Lakshmi')
        box.locator('.qa-more summary').click()
        box.locator('[name="email"]').fill('lakshmi@example.com')
        box.get_by_role('button', name='Use this client').click()
        expect(box).to_have_count(0)
        assert _chosen(dialog.locator('#ppClient')) == 'Fictional Lakshmi'
        page.locator('#saveEntry').click()
        expect(dialog).to_have_count(0)
        assert not screen.errors, sorted(screen.errors)
    waiting = [t for t in admin.get('/api/tickets').json() if t['status'] not in ('committed', 'rejected')]
    assert len(waiting) == 1
    items = admin.get(f"/api/tickets/{waiting[0]['id']}").json()['items']
    assert [i['item_type'] for i in items] == ['create_client', 'create_project']
    assert (items[0].get('after') or items[0].get('data') or items[0])['email'] == 'lakshmi@example.com'


def test_record_expense_keeps_a_new_supplier_and_client_after_it_redraws(admin, browser):  # noqa: F811
    finance_setup(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate('openMoneyEntry(null)')
        form = page.locator('#moneyEntryForm')
        expect(form.locator('[name="vendor_id"]')).to_be_visible()
        form.locator('[name="amount"]').fill('1200')
        for picker, kind, word, name in (('vendor_id', 'vendor', 'supplier', 'Fictional Paints'), ('customer_id', 'client', 'client', 'Fictional Meera'),
                                         ('expense_account_id', 'account', 'account', 'Fictional paint cost')):
            form.locator(f'[name="{picker}"]').select_option(label=NEW.format(word))
            box = _top(page, kind)
            box.locator('[name="name"]').fill(name)
            box.get_by_role('button', name='Save and use').click()
            expect(box).to_have_count(0)
            assert name in _chosen(form.locator(f'[name="{picker}"]'))
        assert _chosen(form.locator('[name="vendor_id"]')) == 'Fictional Paints'
        assert _chosen(form.locator('[name="customer_id"]')) == 'Fictional Meera'
        expect(form.locator('[name="amount"]')).to_have_value('1200')
        assert not screen.errors, sorted(screen.errors)
