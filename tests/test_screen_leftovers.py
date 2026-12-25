"""What the visual audit of v0.35.0 left open: the phone tab highlight, the site expense form stuck on "Loading", and the
design points (one name per screen, sentence-case headings, one failure message, next steps on empty screens, money text).

Behaviour is run with node where a few functions can run alone; wording and layout rules are read from the files, because a
test without a browser cannot measure a screen. Fictional data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def node(script):
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_a_money_or_people_screen_does_not_light_up_me_on_a_phone():
    nav = read('nav.js').split('/* --- page wiring')[0].replace("'use strict';", '')
    shell = read('shell.js').split('function shellRefresh')[0].replace("'use strict';", '')
    script = nav + shell + """
const active = (role, view) => shellActive(shellTabs(role), view);
const lit = role => NAV_SECTIONS.filter(s => ['money', 'people'].includes(s.id)).flatMap(s => s.tabs.map(t => t.view))
  .concat(['party', 'person']).filter(v => active(role, v) === 'me');
console.log(JSON.stringify([lit('admin'), lit('manager'), lit('accounts'), active('admin', 'books'), active('accounts', 'books'),
  active('admin', 'account'), active('admin', 'allsettings')]));
"""
    assert node(script) == [[], [], [], 'books', 'books', 'me', 'me']      # the owner has a Money tab now


def test_the_site_expense_form_loads_its_own_payment_choices():
    app = read('app.js')
    start = app.index('async function modal(type, opts={})')
    assert "await loadSiteExpenseOptions(true)" in app[start:app.index('async function submitModal', start)]
    for script in ('app.js', 'projectpage.js', 'overlays.js', 'sense_ux.js'):   # no caller loads them a second time
        assert not re.search(r"modal\([^\n]*\n?[^\n]*(then\(\(\) => |if \(a === 'siteexpense'\) )loadSiteExpenseOptions", read(script)), script


@needs_node
def test_paise_always_show_as_two_digits_and_whole_rupees_show_none():
    line = next(x for x in read('app.js').splitlines() if x.startswith('function inr('))
    script = line + "\nconsole.log(JSON.stringify([0, 1500, 12.5, -0.05, 100.1].map(inr)));"
    assert node(script) == ['₹0', '₹1,500', '₹12.50', '-₹0.05', '₹100.10']


@pytest.mark.parametrize('script,title', [
    ('app.js', 'Team and roles'), ('app.js', 'Automatic checks'), ('activitylog.js', 'Activity log'), ('universal.js', 'Custom record types'),
    ('restructure.js', 'Edit a record type'), ('improve.js', 'System check'), ('newwork.js', 'Templates and recycle bin'),
    ('intake.js', 'Files to sort'), ('reports.js', 'Reports and tax'),
])
def test_a_screen_is_called_what_the_menu_calls_it(script, title):
    assert f"head('{title}'" in read(script)
    assert re.search(rf"label: '{title}'", read('nav.js'), re.IGNORECASE)


def test_old_screen_names_are_gone():
    scripts = ''.join(read(name) for name in ('app.js', 'universal.js', 'restructure.js', 'improve.js', 'newwork.js', 'reports.js'))
    for old in ('Team & Roles', 'Agents & Hooks', 'Specialist agents & hooks', 'Universal Business Types', "head('Change a type'",
                "head('Self-check'", 'Recycle and templates', 'New Data Inbox', "head('Financial Reports'"):
        assert old not in scripts, old


def test_page_headings_are_in_sentence_case():
    css = read('sense.css')
    for selector in (r'\.headline h1', r'\.sense-drawer-title'):
        rule = re.search(selector + r'\{([^}]*)\}', css).group(1)
        assert 'uppercase' not in rule


def test_a_failed_load_is_said_once_with_the_reason():
    app = read('app.js')
    failure = next(x for x in app.splitlines() if x.startswith('function loadFailure('))
    assert 'notify(' not in failure and 'loadFailedWhy=err.message' in failure
    assert 'esc(loadFailedWhy)' in app
    for script in ('app.js', 'nav.js'):   # and the "out of date" strip stays away while the page already says it could not load
        assert "querySelector('[data-retry-load]')" in read(script), script


@pytest.mark.parametrize('script', ['period.js', 'attachments.js', 'findetail.js', 'monthend.js'])
def test_an_empty_books_screen_offers_the_next_step(script):
    # One function says it for every money screen: set up the company, or that the set-up is waiting for approval.
    assert 'companyFirst(' in read(script) or 'companyNeeded(' in read(script)
    helper = next(x for x in read('app.js').splitlines() if x.startswith('function companyFirst('))
    assert "label='Open Accounting & setup'" in helper and "'ledger'" in helper


def test_small_design_points():
    assert "gkPanel('Company'" not in read('findetail.js')                       # no "Company" heading over the "Company" box
    assert 'on the left' not in read('sense_ux.js')                              # on a phone the list is above
    assert "scroll.querySelector('.cx-welcome')" in read('chat.js')              # no "Latest" over the starter cards
    assert '.cx-welcome-compact' in read('chat.css')
    assert '.zx-link' in read('expenseform.css') and '::file-selector-button' in read('forms_ui.css')
    for name, keys in (('overlays.css', '.ov-keys'), ('mywork.css', '.mw-keys'), ('sense.css', '.di-step-keys')):
        assert f'@media (max-width:599px){{{keys}{{display:none}}}}' in read(name), name


def test_sales_lists_stack_up_to_tablet_width_and_headings_keep_words_whole():
    css = read('nav.css')
    block = css[css.index('@media(max-width:900px) {\n  .page.has-settings-index #mainContent table.sales-register,'):]
    assert 'content:attr(data-label)' in block[:block.index('\n}\n')]
    assert re.search(r'^\.w-table th\{[^}]*overflow-wrap:normal', read('styles.css'), re.MULTILINE)


def test_my_work_buttons_never_cover_the_project_or_due_date():
    css = read('mywork.css')
    assert '.mw-row:hover .mw-row-actions,.mw-row:focus-within .mw-row-actions{position:static;' in css   # they take their own space
    narrow = css[css.index('@container (max-width:720px){'):]
    assert '.mw-row-main{flex:1 1 100%' in narrow and '.mw-row-context{display:block' in narrow   # a small window keeps the task name readable


def test_money_and_settings_use_the_same_warm_colours_as_every_screen():
    tokens = read('tokens.css')
    assert 'data-workspace' not in tokens and '#185ab7' not in tokens   # no separate blue theme for these two areas
    for name in ('tokens.css', 'nav.css', 'docpreview.css'):
        assert '--desk-blue' not in read(name) and '--books-blue' not in read(name) and '--books-navy' not in read(name), name
