"""The compact New task and New project forms: small when opened, every field still reachable, nothing lost on the way.

Fictional data only. Runs the real app in-process through the Screen harness."""
import os

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser, finance_setup  # noqa: F401 (fixture)
from .conftest import approved_form

SHOTS = os.environ.get('COMPACT_FORM_SHOTS')   # a folder to keep pictures in, for looking at the design


def _shot(page, name):
    if SHOTS:
        page.wait_for_timeout(350)
        page.screenshot(path=f'{SHOTS}/{name}.png')


def _open(page, action):
    page.evaluate('(a) => senseOpenAction(a)', action)
    dialog = page.locator('#entryDialog[open]')
    expect(dialog.locator('.fc')).to_be_visible()
    return dialog


def _fits(page, dialog):
    dialog.evaluate('el => Promise.all(el.getAnimations({subtree: true}).map(a => a.finished))')   # the sheet has stopped sliding
    box = dialog.bounding_box()
    size = page.viewport_size
    assert box['x'] >= 0 and box['x'] + box['width'] <= size['width'] + 1 and box['y'] + box['height'] <= size['height'] + 1
    assert dialog.locator('#modalFields').evaluate('el => el.scrollWidth <= el.clientWidth + 1'), 'the form scrolls sideways'
    return box


def _add(dialog, name):
    dialog.get_by_role('button', name='Add detail').click()
    dialog.get_by_role('button', name=name, exact=True).click()


@pytest.mark.parametrize('width,height,tallest', [(1280, 800, 400), (390, 844, 520), (320, 700, 600)])
def test_both_forms_open_small_and_without_scrolling(admin, browser, width, height, tallest):  # noqa: F811
    finance_setup(admin)
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    with browser.new_context(viewport={'width': width, 'height': height}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        for action in ('task-new', 'project-new'):
            dialog = _open(page, action)
            box = _fits(page, dialog)
            assert box['height'] <= tallest, (action, box)
            assert dialog.locator('#modalFields').evaluate('el => el.scrollHeight <= el.clientHeight + 1'), action
            for control in dialog.locator('.fchip:not([hidden]) > :is(select, input)').all():
                assert control.bounding_box()['height'] >= 44     # small to look at, full size to touch
            for theme in ('light', 'dark', 'sunlight'):
                page.evaluate('(t) => { document.documentElement.dataset.theme = t; }', theme)
                _shot(page, f'{action}-{width}-{theme}')
            page.evaluate("document.documentElement.dataset.theme = 'light'")
            dialog.get_by_role('button', name='Add detail').click()
            _fits(page, dialog)
            _shot(page, f'{action}-{width}-tray')
            page.locator('#closeModal').click()
        assert not screen.errors, sorted(screen.errors)


def test_a_task_is_made_from_the_keyboard_and_the_next_one_follows(admin, browser):  # noqa: F811
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        expect(dialog.locator('#f-title')).to_be_focused()
        page.keyboard.type('Fictional skirting detail')
        dialog.locator('#tpPriority').select_option('High')
        expect(dialog.locator('.fchip:has(#tpPriority) .fchip-value')).to_have_text('High')
        dialog.locator('#tpDueDate').fill(page.evaluate('addDaysIso(localTodayIso(), 1)'))
        expect(dialog.locator('.fchip:has(#tpDueDate) .fchip-value')).to_have_text('Tomorrow')
        _add(dialog, 'Checklist')
        expect(dialog.locator('#tpCheckInput')).to_be_focused()
        dialog.locator('#tpCheckInput').fill('Fictional level check')
        dialog.get_by_role('button', name='Add', exact=True).click()
        _shot(page, 'task-filled')
        again = dialog.get_by_role('switch', name='Create another')
        again.click()
        expect(again).to_have_attribute('aria-checked', 'true')
        dialog.locator('#f-title').focus()
        page.keyboard.press('Control+Enter')
        expect(page.get_by_text('Task saved.', exact=True)).to_be_visible()
        # The form stays, cleared of what the last task was and keeping where the work belongs.
        expect(dialog.locator('#f-title')).to_have_value('')
        expect(dialog.locator('#f-title')).to_be_focused()
        expect(dialog.locator('#tpPriority')).to_have_value('High')
        expect(dialog.locator('#tpCheckInput')).to_be_hidden()
        dialog.locator('#f-title').fill('Fictional second detail')
        dialog.get_by_role('switch', name='Create another').click()
        dialog.get_by_role('button', name='Save task', exact=True).click()
        expect(page.locator('#entryDialog')).to_be_hidden()
        rows = {t['title']: t for t in admin.get('/api/tasks').json()}
        assert {'Fictional skirting detail', 'Fictional second detail'} <= set(rows)
        assert rows['Fictional second detail']['priority'] == 'High'
        assert not screen.errors, sorted(screen.errors)


def test_every_task_detail_opens_from_the_tray_and_an_empty_one_goes_back(admin, browser):  # noqa: F811
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        for pick in dialog.locator('.fc-quick').all():                        # subtasks and dependencies are one tap away
            expect(pick).to_be_visible()
            pick.click()
            expect(dialog.locator(f'[data-fc-detail="{pick.get_attribute("data-fc-add")}"]')).to_be_visible()
        for key in dialog.locator('#fcTray [data-fc-add]').evaluate_all('els => els.map(el => el.dataset.fcAdd)'):
            part = dialog.locator(f'[data-fc-detail="{key}"]').first
            expect(part).to_be_hidden()
            dialog.get_by_role('button', name='Add detail').click()
            dialog.locator(f'#fcTray [data-fc-add="{key}"]').click()
            expect(part).to_be_visible()
            assert part.evaluate('el => el.contains(document.activeElement)'), key
        _fits(page, dialog)
        _shot(page, 'task-everything')
        _add(dialog, 'Tags')                                   # empty: the same button puts it away
        expect(dialog.locator('#tpTagInput')).to_be_hidden()
        dialog.locator('#tpSubtaskInput').fill('Fictional typed subtask')
        dialog.get_by_role('button', name='Subtasks', exact=True).click()   # holds typed text: it stays
        expect(dialog.locator('#tpSubtaskInput')).to_have_value('Fictional typed subtask')
        dialog.locator('#tpRecurring').check()
        expect(dialog.locator('#tpRecFreq')).to_be_visible()
        dialog.get_by_role('switch', name='Personal task').click()
        expect(dialog.locator('#tpProject')).to_have_count(0)
        expect(dialog.locator('#tpVisibilityTop')).to_have_value('private')
        assert not screen.errors, sorted(screen.errors)


def test_a_project_keeps_what_was_typed_while_the_form_unfolds(admin, browser):  # noqa: F811
    finance_setup(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'project-new')
        page.keyboard.type('Fictional Garden Villa')
        dialog.locator('#ppLocation').fill('Fictional Nagar')
        _add(dialog, 'Contract value')
        dialog.get_by_role('button', name='Estimated value').click()
        expect(dialog.locator('#ppContractVal')).to_be_focused()
        page.keyboard.type('25,00,000')
        _shot(page, 'project-filled')
        with page.expect_response(lambda r: r.url.endswith('/api/projects') and r.request.method == 'POST') as sent:
            page.keyboard.press('Control+Enter')
        body = sent.value.request.post_data_json
        assert (body['name'], body['location'], body['contract_status'], body['contract_value']) == (
            'Fictional Garden Villa', 'Fictional Nagar', 'estimated', '25,00,000')
        assert sent.value.ok, sent.value.text()
        assert not screen.errors, sorted(screen.errors)


def test_a_chip_list_is_the_same_look_in_every_theme(admin, browser):  # noqa: F811
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        for theme in ('light', 'dark', 'sunlight'):
            page.evaluate('(t) => { document.documentElement.dataset.theme = t; }', theme)
            box = dialog.locator('#tpPriority').bounding_box()
            page.mouse.click(box['x'] + box['width'] / 2, box['y'] + 22)
            _shot(page, f'list-{theme}')
            page.keyboard.press('Escape')
            expect(dialog).to_be_visible()                     # Escape closes the list, not the form
        assert not screen.errors, sorted(screen.errors)


def _open_part(dialog, key):
    return dialog.locator(f'.fc-fold[data-fc-detail="{key}"]')


def test_every_opened_detail_can_be_closed_and_keeps_what_it_holds(admin, browser):  # noqa: F811
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        for name in ('Tags', 'Reminders', 'Links and files'):                  # empty: the cross takes the row away
            _add(dialog, name)
            dialog.get_by_role('button', name=f'Close {name}').click()
            expect(dialog.get_by_role('button', name=f'Close {name}')).to_be_hidden()
        _add(dialog, 'Estimate')                                               # a chip: the cross empties it and takes it away
        dialog.locator('#tpEffort').fill('3')
        dialog.get_by_role('button', name='Clear Estimate').click()
        expect(dialog.locator('#tpEffort')).to_be_hidden()
        _add(dialog, 'Tags')
        page.keyboard.type('fictional-visit')
        page.keyboard.press('Enter')                                           # Enter adds the line, it does not save the task
        expect(dialog.locator('#tpTagInput')).to_be_focused()
        tags = _open_part(dialog, 'tags')
        dialog.get_by_role('button', name='Close Tags').click()
        expect(dialog.locator('#tpTagInput')).to_be_hidden()
        expect(tags.locator('.fc-row-sum')).to_have_text('#fictional-visit')   # folded, nothing lost
        dialog.locator('#tpPriority').select_option('High')                    # the form draws itself again: still folded
        expect(dialog.locator('#tpTagInput')).to_be_hidden()
        tags.locator('.fc-row-sum').click()
        expect(dialog.locator('#tpTagInput')).to_be_visible()
        dialog.locator('#f-title').fill('Fictional tagged task')
        dialog.get_by_role('button', name='Close Tags').click()
        dialog.get_by_role('button', name='Save task', exact=True).click()
        expect(page.locator('#entryDialog')).to_be_hidden()
        saved = next(t for t in admin.get('/api/tasks').json() if t['title'] == 'Fictional tagged task')
        assert saved['tags'] == ['fictional-visit'] and not saved.get('estimated_minutes')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width,height', [(1280, 800), (390, 844)])
def test_subtasks_dependencies_and_a_new_milestone_are_saved_with_the_task(admin, browser, width, height):  # noqa: F811
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'}).json()['id']
    first = approved_form(admin, 'post', '/api/tasks', {'title': 'Fictional floor levels', 'project_id': pid, 'due_date': '2099-02-10', 'status': 'in_progress'})
    assert first.status_code == 200, first.text
    with browser.new_context(viewport={'width': width, 'height': height}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        dialog.locator('#f-title').fill('Fictional flooring drawings')
        dialog.get_by_role('button', name='Subtasks', exact=True).click()
        for title in ('Fictional site check', 'Fictional tile layout'):
            expect(dialog.locator('#tpSubtaskInput')).to_be_focused()
            page.keyboard.type(title)
            page.keyboard.press('Enter')
        dialog.locator('#tpSub1').fill('Fictional tile layout R1')             # a line is edited in place
        who = dialog.locator('#tpSubWho1 option').nth(1).get_attribute('value')
        dialog.locator('#tpSubWho1').select_option(who)
        dialog.locator('#tpSubDue1').fill('2099-03-01')
        dialog.locator('#tpSubtaskInput').fill('Fictional typed last')         # not added yet: still saved
        dialog.get_by_role('button', name='Dependencies', exact=True).click()
        dialog.locator('#tpDepTask').select_option(index=1)
        dialog.locator('.tp-inline-add:has(#tpDepTask) button').click()
        row = _open_part(dialog, 'deps').locator('.fc-item')
        expect(row).to_contain_text('Fictional floor levels')
        expect(row.locator('.fchip-dot.tp-tone-in_progress')).to_have_count(1)
        dialog.locator('#tpDepKind0').select_option('soft')
        dialog.locator('#tpMilestone').select_option(label='+ Add new milestone…')
        box = page.locator('dialog[open]:has(form[data-qa-form="milestone"])')
        box.locator('[name="name"]').fill('Fictional design sign-off')
        box.get_by_role('button', name='Save and use').click()
        expect(box).to_have_count(0)
        expect(dialog.locator('.fchip:has(#tpMilestone) .fchip-value')).to_have_text('Fictional design sign-off')
        expect(dialog.locator('#tpSubtaskInput')).to_have_value('Fictional typed last')
        _fits(page, dialog)
        for theme in ('light', 'dark', 'sunlight'):
            page.evaluate('(t) => { document.documentElement.dataset.theme = t; }', theme)
            _shot(page, f'task-work-{width}-{theme}')
        dialog.get_by_role('button', name='Save task', exact=True).click()
        expect(page.locator('#entryDialog')).to_be_hidden()
        assert not screen.errors, sorted(screen.errors)
    rows = {t['title']: t for t in admin.get('/api/tasks').json()}
    task = admin.get(f"/api/tasks/{rows['Fictional flooring drawings']['id']}").json()
    task = task.get('task', task)
    assert {s['title'] for s in task['subtasks']} == {'Fictional site check', 'Fictional tile layout R1', 'Fictional typed last'}
    assert (rows['Fictional tile layout R1']['due_date'], rows['Fictional tile layout R1']['assignee']) == ('2099-03-01', who)
    assert [(d['title'], d['kind']) for d in task['dependencies']] == [('Fictional floor levels', 'soft')]
    stages = admin.get(f'/api/work/projects/{pid}/structure').json()['stages']
    assert [s['id'] for s in stages if s['name'] == 'Fictional design sign-off'] == [task['stage_id']]


def test_the_form_wears_the_same_colours_as_a_board_card(admin, browser):  # noqa: F811
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    look = 'el => { const c = getComputedStyle(el); return [c.backgroundColor, c.color]; }'
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block', reduced_motion='reduce') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        for theme in ('light', 'dark', 'sunlight'):
            page.evaluate('(t) => { document.documentElement.dataset.theme = t; }', theme)
            for word in ('Critical', 'High', 'Medium', 'Low'):
                dialog.locator('#tpPriority').select_option(word)
                chip = dialog.locator('.fchip:has(#tpPriority)')
                card = page.evaluate("""w => { const d = document.createElement('div'); d.innerHTML = tpPriorityChip(w); document.body.append(d);
                    const c = getComputedStyle(d.firstChild), out = [c.backgroundColor, c.color]; d.remove(); return out; }""", word)
                assert chip.evaluate(look) == card, (theme, word)
            for key in dialog.locator('#tpStatus option').evaluate_all('els => els.map(e => e.value)'):
                dialog.locator('#tpStatus').select_option(key)
                card = page.evaluate("""w => { const d = document.createElement('div'); d.innerHTML = tpStatusPillHtml(w); document.body.append(d);
                    const c = getComputedStyle(d.firstChild), out = [c.backgroundColor, c.color]; d.remove(); return out; }""", key)
                assert dialog.locator('.fchip:has(#tpStatus)').evaluate(look) == card, (theme, key)
            dialog.locator('#tpStatus').select_option('open')
            for days, tone in ((-2, 'over'), (0, 'today'), (3, 'soon')):
                dialog.locator('#tpDueDate').fill('2020-01-06' if days < 0 else page.evaluate('n => addDaysIso(localTodayIso(), n)', days))
                card = page.evaluate("""w => { const d = document.createElement('div'); d.innerHTML = tpDueChip({due_date: w, status: 'open'}); document.body.append(d);
                    const c = getComputedStyle(d.firstChild), out = [c.backgroundColor, c.color]; d.remove(); return out; }""", dialog.locator('#tpDueDate').input_value())
                assert dialog.locator(f'.fchip.tk-due-{tone}:has(#tpDueDate)').evaluate(look) == card, (theme, tone)
        dialog.get_by_role('button', name='Clear Due date').click()
        expect(dialog.locator('#tpDueDate')).to_have_value('')
        assert not screen.errors, sorted(screen.errors)


def test_a_new_project_starts_with_the_milestones_typed_on_its_form(admin, browser):  # noqa: F811
    finance_setup(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        dialog = _open(page, 'project-new')
        page.keyboard.type('Fictional Orchard House')
        dialog.get_by_role('button', name='Milestones', exact=True).click()
        for name in ('Fictional concept', 'Fictional handover'):
            expect(dialog.locator('#ppMsNew')).to_be_focused()
            page.keyboard.type(name)
            page.keyboard.press('Enter')
        _shot(page, 'project-milestones')
        with page.expect_response(lambda r: r.url.endswith('/api/projects') and r.request.method == 'POST') as sent:
            page.keyboard.press('Control+Enter')
        assert sent.value.ok and sent.value.request.post_data_json['milestones'] == ['Fictional concept', 'Fictional handover'], sent.value.text()
        assert not screen.errors, sorted(screen.errors)


def test_every_field_that_must_be_filled_in_has_a_star(admin, browser):  # noqa: F811
    finance_setup(admin)
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'})
    star = 'el => getComputedStyle(el, "::after").content'
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        dialog = _open(page, 'task-new')
        expect(dialog.locator('.fc-name .req-star')).to_be_visible()
        for chip in dialog.locator('.fchip:not([hidden])').all():             # a chosen value never hides the star
            must = chip.locator(':required').count() > 0
            assert (chip.evaluate(star) == '"*"') is must
        assert dialog.locator('.fchip:has(#tpProject)').evaluate(star) == '"*"'
        dialog.locator('#tpType').select_option('scope_change')               # what the server insists on is starred
        needed = dialog.locator('.fc-type :required')
        expect(needed).to_have_count(1)
        expect(dialog.locator('.fc-type .req-star')).to_have_count(1)
        box = dialog.locator('.fc-name').bounding_box()
        page.mouse.click(box['x'] + box['width'] - 20, box['y'] + 20)          # the empty end of the title line still takes typing
        expect(dialog.locator('#f-title')).to_be_focused()
        _shot(page, 'task-stars')
        page.locator('#closeModal').click()
        dialog = _open(page, 'project-new')
        expect(dialog.locator('.fc-name .req-star')).to_be_visible()
        assert not screen.errors, sorted(screen.errors)
