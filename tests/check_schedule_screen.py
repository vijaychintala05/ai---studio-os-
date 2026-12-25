"""The Schedule page, the weekly workload and the client's schedule in a real browser, in every theme, on a desktop and a phone.
Screenshots go to STUDIOOS_AUDIT_DIR when it is set. Fictional data only."""
import datetime as dt
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from studioos.db import Project, SessionLocal, Task, User
from studioos.security import hash_password
from studioos.time_rules import studio_today
from studioos.work_models import ProjectStage, TaskLink, TaskStructure
from tests.check_screens_smoke import Screen, browser  # noqa: F401
from tests.check_task_assignee_enter import _phone
from tests.test_client_portal_foundation import _host, _setup, _sign_in, portal_client, portal_env  # noqa: F401
from tests.test_v017_work_rules_app import save

SMALL = '''(root) => [...document.querySelectorAll(root + ' :is(button, a, select, input, summary)')].filter(el => {
  const r = el.getBoundingClientRect(); return r.width && r.height && r.height < 40 && el.type !== 'checkbox' && !el.matches('.date-today, .cx-link'); }).map(el => el.outerHTML.slice(0, 90))'''


def shot(page, name):
    where = os.environ.get('STUDIOOS_AUDIT_DIR')
    if where:
        Path(where).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(where) / f'{name}.png'), full_page=True)


def house(admin):
    """A fictional job: three stages, a late task, a finished one, subtasks, two chains of links and a baseline."""
    today = studio_today()
    on = lambda n: (today + dt.timedelta(days=n)).isoformat()
    with SessionLocal() as db:
        db.add(User(username='mira', display_name='Mira Fictional', role='architect', password_hash=hash_password('a-long-fictional-passphrase'), active=True))
        p = Project(name='Fictional Lake House', client='Fictional Client', end_date=on(30), approved_budget_paise=50_00_000_00)
        db.add(p)
        db.flush()
        stages = [ProjectStage(project_id=p.id, name=n, position=i, client_visible=i != 1) for i, n in enumerate(('Shell', 'Services', 'Finishes'))]
        db.add_all(stages)
        db.flush()
        ids = {}
        for title, stage, start, due, status, progress, hours, who in (
                ('Fictional demolition', 0, -20, -14, 'done', 100, 40, 'mira'), ('Fictional blockwork', 0, -13, -2, 'in_progress', 70, 60, 'mira'),
                ('Fictional wiring', 1, 0, 8, 'open', 0, 30, 'mira'), ('Fictional plumbing', 1, 0, 5, 'open', 0, 24, ''),
                ('Fictional plaster', 2, 8, 16, 'open', 0, 48, 'mira'), ('Fictional paint', 2, 17, 26, 'open', 0, 60, 'mira'), ('Choose fictional lights', 1, None, None, 'open', 0, 0, '')):
            t = Task(project_id=p.id, title=title, start_date=on(start) if start is not None else None, due_date=on(due) if due is not None else '', status=status,
                     progress=progress, estimated_minutes=hours * 60 or None, assignee=who)
            db.add(t)
            db.flush()
            db.add(TaskStructure(task_id=t.id, stage_id=stages[stage].id, start_date=t.start_date or '', client_visible=stage == 2))
            ids[title.split()[-1]] = t.id
        for a, b, kind, lag in (('demolition', 'blockwork', 'finish_to_start', 0), ('blockwork', 'wiring', 'finish_to_start', 1), ('wiring', 'plaster', 'finish_to_start', 0),
                                ('plumbing', 'plaster', 'finish_to_start', 0), ('plaster', 'paint', 'finish_to_start', 1)):
            db.add(TaskLink(predecessor_id=ids[a], successor_id=ids[b], kind='hard', link_type=kind, lag_days=lag, created_by='admin'))
        db.commit()
        pid = p.id
    save(admin, 'work_baseline', {'project_id': pid, 'label': 'Approved plan'})
    with SessionLocal() as db:
        t = db.get(Task, ids['wiring'])
        t.due_date = on(10)
        db.commit()
    return pid, ids


def clean(screen, root='#mainContent'):
    page = screen.page
    assert page.evaluate('() => document.documentElement.scrollWidth - document.documentElement.clientWidth') <= 1
    assert page.locator(f'{root} [style]:not([style=""])').count() == 0
    assert page.evaluate(SMALL, root) == []
    assert not screen.errors, screen.errors


@pytest.mark.parametrize('theme', ['light', 'dark', 'sunlight'])
@pytest.mark.parametrize('width', [390, 1280])
def test_schedule_in_every_theme(admin, browser, width, theme):  # noqa: F811
    pid, ids = house(admin)
    options = _phone(width) if width < 700 else {'viewport': {'width': width, 'height': 900}, 'service_workers': 'block'}
    with browser.new_context(**options) as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
        page.evaluate("(id) => openProject(id, 'schedule')", pid)
        expect(page.get_by_role('region', name='Timeline')).to_be_visible()
        expect(page.get_by_text('no longer fit')).to_be_visible()                       # wiring now runs past the start of plaster
        shot(page, f'schedule-{width}-{theme}')
        clean(screen, '.pp-page .ops-body')
        page.get_by_role('button', name='Move linked tasks').first.click()
        dialog = page.locator('#scDialog')
        expect(dialog.get_by_text('Fictional plaster').first).to_be_visible()
        expect(dialog.get_by_role('button', name='Approve and move')).to_be_enabled()
        shot(page, f'schedule-move-{width}-{theme}')
        clean(screen, '#scDialog')
        dialog.get_by_role('button', name='Approve and move').click()
        expect(dialog).not_to_be_visible()
        expect(page.get_by_text('no longer fit')).to_have_count(0)
        page.locator('[data-sc-perf] summary').click()
        expect(page.get_by_text('Value of the work done')).to_be_visible()
        shot(page, f'schedule-after-{width}-{theme}')
        clean(screen, '.pp-page .ops-body')
        page.evaluate("() => { state.wm.tab = 'workload'; switchView('workmgmt'); }")
        cell = page.get_by_role('button', name='Mira Fictional, week of').first
        expect(cell).to_be_visible()
        cell.click()
        expect(page.locator('.wl-open')).to_be_visible()
        shot(page, f'workload-{width}-{theme}')
        clean(screen, '#mainContent .panel')
        assert not screen.errors, screen.errors


def test_link_move_import_and_reassign_from_the_screen(admin, browser, tmp_path):  # noqa: F811
    pid, ids = house(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        page.evaluate("(id) => openProject(id, 'schedule')", pid)
        page.get_by_role('button', name='Link two tasks').click()
        dialog = page.locator('#scDialog')
        dialog.get_by_label('First task').select_option(label='Fictional demolition')
        dialog.get_by_label('Task that follows').select_option(label='Fictional plumbing')
        dialog.get_by_label('Then wait (working days)').fill('2')
        dialog.get_by_role('button', name='Approve and link').click()
        expect(page.get_by_text('Tasks linked.')).to_be_visible()
        with SessionLocal() as db:
            assert db.query(TaskLink).filter_by(successor_id=ids['plumbing']).one().lag_days == 2
        page.wait_for_function('() => !state.sc.loading && state.sc.source === state.pp.data && state.sc.plan.links.length === 6')
        # Drag the last bar two weeks to the right: the dialog opens with the new dates.
        before = page.evaluate("(id) => state.sc.plan.tasks.find(t => t.id === id).due", ids['paint'])
        bar = page.locator(f"[data-sc-bar='{ids['paint']}'] .sc-bar")
        bar.scroll_into_view_if_needed()
        box, px = bar.bounding_box(), page.evaluate("() => Number(document.querySelector('.sc-body').dataset.px)")
        page.mouse.move(box['x'] + 10, box['y'] + 8)
        page.mouse.down()
        page.mouse.move(box['x'] + 10 + 7 * px, box['y'] + 8, steps=5)
        page.mouse.up()
        due = (dt.date.fromisoformat(before) + dt.timedelta(days=7)).isoformat()
        expect(dialog.get_by_label('Due date')).to_have_value(due)
        dialog.get_by_role('button', name='Approve and move 1 task').click()
        expect(page.get_by_text('1 task moved.')).to_be_visible()
        with SessionLocal() as db:
            assert db.get(Task, ids['paint']).due_date == due
        # A file from another program.
        page.get_by_role('button', name='Bring in tasks').click()
        plan = tmp_path / 'fictional.csv'
        plan.write_text('Task Name,Due Date,Predecessors\nFictional garden,20/06/2030,\nFictional gate,22/06/2030,1\n')
        page.locator('#scFile').set_input_files(str(plan))
        shot(page, 'schedule-import')
        dialog.get_by_role('button', name='Approve and add 2 tasks').click()
        expect(page.get_by_text('2 tasks added.')).to_be_visible()
        # Give an unassigned task to someone.
        page.evaluate("() => { state.wm.tab = 'workload'; switchView('workmgmt'); }")
        page.get_by_text('with nobody assigned').click()
        page.get_by_label('Give “Fictional plumbing” to').select_option(label='Mira Fictional')
        expect(page.get_by_text('Given to Mira Fictional.')).to_be_visible()
        assert not screen.errors, screen.errors


def test_changing_dates_in_the_task_panel_asks_about_linked_tasks(admin, browser):  # noqa: F811
    pid, ids = house(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        with SessionLocal() as db:
            due = (dt.date.fromisoformat(db.get(Task, ids['plaster']).due_date) + dt.timedelta(days=14)).isoformat()
            old = db.get(Task, ids['paint']).due_date
        page.evaluate('async (id) => openTaskPanel({editTask: await api(`/api/tasks/${id}`)})', ids['plaster'])
        page.locator('#tpDueDate').fill(due)
        page.locator('#tpDueDate').dispatch_event('change')
        page.locator('#saveEntry').click()
        box = page.locator('#scDialog')
        expect(box.get_by_text('Other tasks are linked to this one')).to_be_visible()
        shot(page, 'task-panel-linked')
        box.get_by_role('button', name='Approve and move all').click()
        expect(page.locator('#entryDialog')).not_to_be_visible()
        with SessionLocal() as db:
            assert db.get(Task, ids['plaster']).due_date == due and db.get(Task, ids['paint']).due_date > old
        assert not screen.errors, screen.errors


def test_reminders_milestones_and_an_empty_schedule(admin, browser):  # noqa: F811
    pid, ids = house(admin)
    with SessionLocal() as db:
        empty = Project(name='Fictional Empty House', client='Fictional Client')
        db.add(empty)
        db.commit()
        empty_id = empty.id
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        # A reminder two different ways, saved in words the reminder job can read.
        page.evaluate('async (id) => openTaskPanel({editTask: await api(`/api/tasks/${id}`)})', ids['paint'])
        if not page.locator('#tpRemWhen').is_visible():
            page.locator('#entryDialog [data-fc-tray]').click()
            page.locator('#entryDialog [data-fc-add="reminders"]').first.click()
        page.locator('#tpRemWhen').select_option(value='1 week before')
        page.locator('[data-tp-action="add-rem"]').click()
        page.locator('#tpRemWhen').select_option(value='day')
        page.locator('#tpRemDay').fill('2030-06-03')
        page.locator('[data-tp-action="add-rem"]').click()
        shot(page, 'task-panel-reminders')
        page.locator('#saveEntry').click()
        expect(page.locator('#entryDialog')).not_to_be_visible()
        with SessionLocal() as db:
            assert [r['when'] for r in db.get(Task, ids['paint']).reminders] == ['1 week before, 09:00', '2030-06-03 09:00']
        # A milestone that follows a stage.
        page.evaluate("() => { state.wm.tab = 'milestones'; switchView('workmgmt'); }")
        page.get_by_role('button', name='New milestone').click()
        expect(page.locator('#wmMsStage')).to_be_attached()
        shot(page, 'milestones')
        assert page.evaluate("(id) => { const p = document.getElementById('wmMsProj'); p.value = String(id); p.dispatchEvent(new Event('change', {bubbles: true})); "
                             "return [...document.getElementById('wmMsStage').options].map(o => o.textContent); }", pid) == ['None: I update it myself', 'Shell', 'Services', 'Finishes']
        # A project with nothing planned yet, and the message when the page cannot be loaded.
        page.evaluate("(id) => openProject(id, 'schedule')", empty_id)
        expect(page.locator('.pp-page').get_by_text('No tasks yet')).to_be_visible()
        shot(page, 'schedule-empty')
        clean(screen, '.pp-page .ops-body')
        page.route('**/api/work/projects/*/schedule*', lambda route: route.fulfill(status=400, json={'detail': 'Fictional outage.'}))
        page.evaluate("(id) => { state.sc.plan = null; openProject(id, 'schedule'); }", pid)
        expect(page.locator('.pp-page').get_by_text('Fictional outage.')).to_be_visible()
        expect(page.locator('.pp-page').get_by_role('button', name='Try again')).to_be_visible()
        shot(page, 'schedule-error')


@pytest.mark.parametrize('width', [390, 1280])
def test_the_client_sees_the_schedule_in_the_portal(admin, portal_client, browser, width):  # noqa: F811
    pid, _ = _setup(admin)
    with SessionLocal() as db:
        stage = ProjectStage(project_id=pid, name='Finishes <b>x</b>', client_visible=True)
        db.add(stage)
        db.flush()
        for title, visible in (('Paint fictional walls', True), ('Hidden snag', False)):
            t = Task(project_id=pid, title=title, start_date='2030-06-03', due_date='2030-06-07', status='open')
            db.add(t)
            db.flush()
            db.add(TaskStructure(task_id=t.id, stage_id=stage.id, client_visible=visible))
        db.commit()
    assert _sign_in(portal_client, 'villa-one').status_code == 200
    errors = []

    def relay(route):
        url = urlsplit(route.request.url)
        r = portal_client.get(url.path + ('?' + url.query if url.query else ''), headers=_host('villa-one'))
        route.fulfill(status=r.status_code, body=r.content, headers={k: r.headers[k] for k in ('content-type', 'content-security-policy') if k in r.headers})

    with browser.new_context(viewport={'width': width, 'height': 800}, service_workers='block') as context:
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.route('**/*', relay)
        page.goto('https://villa.test/portal-api/ui/')
        expect(page.locator('#project-name')).to_have_text('Villa One')
        expect(page.get_by_role('tab', name='Schedule')).to_have_count(0)             # off until the studio shows it
        save(admin, 'work_client_schedule', {'project_id': pid, 'shown': True})
        page.reload()
        page.get_by_role('tab', name='Schedule').click()
        expect(page.get_by_role('heading', name='Finishes <b>x</b>')).to_be_visible()  # shown as text, never as markup
        expect(page.get_by_text('Paint fictional walls')).to_be_visible()
        expect(page.get_by_text('Hidden snag')).to_have_count(0)
        assert page.evaluate('() => document.documentElement.scrollWidth - document.documentElement.clientWidth') <= 1
        shot(page, f'portal-schedule-{width}')
        assert errors == []
