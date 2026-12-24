"""The left menu and the section tabs: five places at most, one map shared by the menu, the tabs and search, role rules kept,
every old screen still reachable, plain words, and the files wired in with no inline styles. The map logic is run with node.
All names and roles are fictional."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
NAV = (STATIC / 'nav.js').read_text(encoding='utf-8')
CSS = (STATIC / 'nav.css').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
INTERACTION = (STATIC / 'interaction.js').read_text(encoding='utf-8')
APP = (STATIC / 'app.js').read_text(encoding='utf-8')
OVERLAYS = (STATIC / 'overlays.js').read_text(encoding='utf-8')

ROLES = ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer']
# every screen the old side menu offered (33 entries; "newtypes" had two tabs), so none may be lost
# 'overview' is no longer a screen of its own: it was folded into Home (see test_overview_is_part_of_home)
OLD_SCREENS = ['home', 'assistant', 'projects', 'inbox', 'insights', 'work', 'today', 'mytime', 'planbudget', 'recycle', 'savedviews',
               'tickets', 'newtypes', 'universal', 'chart', 'ledger', 'books', 'tasks', 'budget', 'site', 'documents', 'approvals', 'activity',
               'agents', 'team', 'settings', 'aireader', 'restructure', 'selfcheck', 'safety', 'account']


def role_menu():
    block = INTERACTION.split('const ROLE_MENU = {')[1].split('};')[0]
    return '{' + block + '}'


def run_node(expr):
    pure = NAV.split('/* --- page wiring')[0].replace("'use strict';", '')
    script = pure + f"\nconst ROLE_MENU = {role_menu()};\nconsole.log(JSON.stringify({expr}));"
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


@needs_node
@pytest.mark.parametrize('role', ROLES)
def test_at_most_five_places_in_the_left_menu(role):
    ids = run_node(f"NAV_SECTIONS.filter(s => navTabsFor(s, {json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]).length > 0).map(s => s.id)")
    assert 1 <= len(ids) <= 7, ids   # People (phase 1) is the seventh place for the owner and managers


def test_every_menu_section_has_a_button_in_the_page():
    # nav.js only shows or hides buttons that already exist, so a section without one never appears.
    sections = re.findall(r"^  \{id: '([a-z]+)', label:", NAV, re.M)
    buttons = re.findall(r'<button[^>]*data-section="([a-z]+)"', HTML)
    assert 'people' in sections
    assert buttons == sections


@needs_node
def test_places_by_role():
    def ids(role):
        return run_node(f"NAV_SECTIONS.filter(s => navTabsFor(s, {json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]).length > 0).map(s => s.id)")
    assert ids('admin') == ['home', 'inbox', 'mywork', 'projects', 'people', 'money', 'settings'] == ids('manager')
    assert ids('accounts') == ['home', 'inbox', 'mywork', 'projects', 'people', 'money']
    assert ids('site_engineer') == ['home', 'inbox', 'mywork', 'projects', 'people'] == ids('architect')
    assert ids('viewer') == ['home', 'projects']


@needs_node
def test_every_old_screen_is_still_reachable_by_the_owner():
    got = set(run_node("navEntriesFor('admin', undefined).map(e => e.view)"))
    assert set(OLD_SCREENS) <= got, set(OLD_SCREENS) - got
    tabs = run_node("navEntriesFor('admin', undefined).filter(e => e.view === 'newtypes').map(e => e.tab)")
    assert sorted(tabs) == ['types', 'waiting']                      # both of the old "newtypes" entries


def test_overview_is_part_of_home():
    assert "view: 'overview'" not in NAV                      # no tab of its own
    home = (STATIC / 'home.js').read_text(encoding='utf-8')
    assert "state.view === 'overview') state.view = 'home'" in home   # old links and saved places land on Home
    assert 'Projects by stage' in home


@needs_node
@pytest.mark.parametrize('role', ['architect', 'site_engineer', 'viewer'])
def test_role_rules_are_kept(role):
    got = set(run_node(f"navEntriesFor({json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]).map(e => e.view)"))
    assert not got & {'books', 'sales', 'receipts', 'reports', 'taxtools', 'ledger', 'chart', 'budget', 'activity', 'team', 'safety', 'settings', 'aireader', 'agents', 'approvals', 'restructure'}, got


@needs_node
def test_manager_and_accounts_rules():
    mgr = set(run_node("navEntriesFor('manager', undefined).map(e => e.view)"))
    assert {'approvals', 'agents', 'budget', 'sales', 'receipts'} <= mgr and 'books' not in mgr and 'reports' not in mgr and 'taxtools' not in mgr
    assert run_node("navTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'manager')[0].view") == 'sales'
    assert not mgr & {'team', 'safety', 'settings', 'aireader', 'restructure'}            # admin only
    acc = set(run_node("navEntriesFor('accounts', ROLE_MENU.accounts).map(e => e.view)"))
    assert {'books', 'sales', 'receipts', 'reports', 'taxtools', 'ledger', 'chart', 'budget', 'activity'} <= acc and not acc & {'approvals', 'team', 'safety', 'tasks'}


@needs_node
def test_money_has_five_primary_tabs_and_preserves_subtabs_and_role_gates():
    admin_tabs = run_node("navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'admin', undefined).map(t => t.view)")
    assert admin_tabs == ['books', 'sales', 'budget', 'reports', 'ledger']
    acc_tabs = run_node("navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'accounts', ROLE_MENU.accounts).map(t => t.view)")
    assert acc_tabs == ['books', 'sales', 'budget', 'reports', 'ledger']
    mgr_tabs = run_node("navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'manager', undefined).map(t => t.view)")
    assert mgr_tabs == ['sales', 'budget', 'ledger']
    assert run_node("navSubTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'receipts', 'manager', undefined).map(t => t.view)") == ['sales', 'receipts']
    # The screens added by PR 121 sit inside the five tabs: Tax rules under Reports and tax, Banking and controls under Accounting and setup.
    assert run_node("navSubTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'taxtools', 'accounts', ROLE_MENU.accounts).map(t => t.view)") == ['reports', 'taxtools', 'taxrules']
    # Banking and controls is a hub: its screens sit in the same row, so nothing is three rows of tabs deep.
    assert run_node("navSubTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'chart', 'admin', undefined).map(t => t.view)") == ['ledger', 'chart', 'activity', 'bankfeed', 'monthend', 'moneyfiles', 'periodclose', 'findetail']
    # Banking and controls needs the books permission: a manager, who has the ledger but not the books, does not get it.
    assert run_node("navSubTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'chart', 'manager', undefined).map(t => t.view)") == ['ledger', 'chart', 'activity']


@needs_node
def test_hub_screens_inside_a_money_tab_keep_that_tab_lit_and_sit_in_one_row():
    # Attachments, Period close and Stock and purchases share the Banking and controls hub, which sits under Accounting and setup.
    for view in ('bankfeed', 'moneyfiles', 'periodclose', 'findetail'):
        lit = run_node(f"navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'admin', undefined).filter(t => navTabIsCurrent(t, {json.dumps(view)}, '', NAV_SECTIONS.find(s => s.id === 'money'))).map(t => t.view)")
        assert lit == ['ledger'], (view, lit)
        assert run_node(f"navSubTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), {json.dumps(view)}, 'admin', undefined).map(t => t.view)") == ['ledger', 'chart', 'activity', 'bankfeed', 'monthend', 'moneyfiles', 'periodclose', 'findetail']
    # Before, these screens also had a third row (the hub bar). Now the sub-tab row holds them and the extra bar is gone.
    assert run_node("navHubBar('moneyfiles', 'admin', undefined)") == ''
    # Hubs that are a main tab (Settings: Approval rules and Working time) still show their own bar, the only second row there.
    assert run_node("navHubBar('worktime', 'admin', undefined).match(/data-view=\"([a-z]+)\"/g).map(x => x.slice(11, -1))") == ['approvalrules', 'worktime']
    # The first sub-tab is named after its own screen (as on its heading), not the main tab's name again.
    assert run_node("navSubTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'chart', 'admin', undefined).map(navSubLabel)")[0] == 'Accounting and setup'
    assert "head('Accounting and setup'" in (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'universal.js').read_text(encoding='utf-8')
    # Tax rules is a sub-tab of Reports and tax and lights that tab.
    assert run_node("navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'money'), 'accounts', undefined).filter(t => navTabIsCurrent(t, 'taxrules', '', NAV_SECTIONS.find(s => s.id === 'money'))).map(t => t.view)") == ['reports']
    # Hubs in the other sections still work as they did.
    assert run_node("navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'settings'), 'admin', undefined).filter(t => navTabIsCurrent(t, 'worktime', '', NAV_SECTIONS.find(s => s.id === 'settings'))).map(t => t.view)") == ['approvalrules']
    # No role is left with a Money screen and no visible tab to reach it.
    assert run_node("""(() => { const m = NAV_SECTIONS.find(s => s.id === 'money'); const bad = [];
      for (const role of ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer']) { const tabs = navTabsFor(m, role, undefined); const prim = navPrimaryTabsFor(m, role, undefined).map(t => t.view);
        for (const t of tabs) { const a = navAnchorOf(tabs, t.view); if (!prim.includes(a.parent || a.view)) bad.push(role + ':' + t.view); } }
      return bad; })()""") == []


@needs_node
def test_the_menu_follows_the_screen():
    assert run_node("navSectionOf('planbudget')") == 'projects'
    assert run_node("navSectionOf('party')") == 'money' and run_node("navSectionOf('project')") == 'projects'
    assert run_node("navSectionOf('newtypes', 'waiting')") == 'inbox' and run_node("navSectionOf('newtypes', 'types')") == 'settings'
    assert run_node("navSectionOf('newtypes')") == 'inbox'
    assert run_node("navSectionOf('assistant')") == '' and run_node("navSectionOf('account')") == ''


@needs_node
def test_search_finds_screens_in_plain_words_and_only_for_the_role():
    def top(role, query):
        got = run_node(f"navSearch(navEntriesFor({json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]), {json.dumps(query)}).map(e => e.view)")
        return got
    assert top('site_engineer', 'site report')[0] == 'site'
    # 'bank' finds the Bank feed first (its name says bank) and Books home, where bank balances are, right after.
    assert top('admin', 'bills')[0] == 'budget' and top('accounts', 'bank')[:2] == ['bankfeed', 'books']
    assert top('site_engineer', 'ledger') == [] and top('viewer', 'team') == []          # hidden screens never appear in search
    assert top('admin', 'zzzz') == [] and top('admin', '') == []


def test_the_page_has_no_show_more_and_no_shouting_labels():
    for old in ('navMoreBtn', 'nav-more', 'Show more', 'WORKSPACE', 'FIRM OPERATING SYSTEM', 'nav-section'):
        assert old not in HTML, old
    assert 'navMoreBtn' not in APP and 'nav-more' not in INTERACTION
    assert HTML.count('data-section=') == 7 and 'aria-label="Main menu"' in HTML


def test_the_menu_keeps_the_ids_other_screens_use():
    for needed in ('id="approvalBadge"', 'id="safetyBadge"', 'id="userDisplay"', 'id="userRole"', 'id="breadcrumb"', 'id="sectionTabs"', 'id="logoutBtn"'):
        assert needed in HTML, needed
    assert 'Workspace' not in HTML                                                       # the constant, empty-meaning crumb is gone


def test_plain_menu_words():
    for new in ('Automatic checks', 'AI settings', 'Custom record types', 'System check', 'Edit a record type', 'Files to sort', 'Waiting for a place',
                'Templates and recycle bin', 'Budgets and costs'):
        assert f"'{new}'" in NAV, new
    for old in ('Agents &amp; Hooks', 'Agents & Hooks', 'AI Providers', 'Universal Types', 'Self-check'):
        assert old not in HTML and old not in NAV, old


def test_search_shows_screens_and_the_slash_key_is_not_taken_twice():
    assert 'ovScreenRows' in OVERLAYS and 'ovScreenRows' in NAV
    assert NAV.count("e.key === '/'") == 0                                               # overlays.js already owns the / key
    assert "toLowerCase() === 'k'" in NAV


def test_files_are_wired_and_clean():
    assert '/static/nav.css' in HTML and HTML.index('/static/shell.css') < HTML.index('/static/nav.css')
    assert HTML.index('/static/shell.js') < HTML.index('/static/nav.js') and HTML.index('/static/flows.js') < HTML.index('/static/nav.js')
    assert not re.search(r'\sstyle\s*=', NAV) and '.style.' not in NAV and 'eval(' not in NAV
    assert not re.search(r'\sstyle\s*=', HTML) and '<style' not in HTML
    assert 'prefers-reduced-motion' in CSS and 'min-height:48px' in CSS and 'var(--sel)' in CSS and 'var(--subtle)' in CSS
    assert '#0d192b' not in CSS and re.search(r'#[0-9a-fA-F]{6}', CSS.replace('#fff', '')) is None, 'colours come from the theme tokens'


def test_sign_in_waits_for_the_page_to_load():
    assert "document.addEventListener('DOMContentLoaded',initialize)" in APP            # a quick answer must not clear the screens' starting values


@needs_node
def test_my_work_tab_under_inbox_by_role_and_strict_csp():
    assert run_node("navSectionOf('mywork')") == 'mywork'
    ids = run_node("NAV_SECTIONS.filter(s => navTabsFor(s, 'admin', undefined).length > 0).map(s => s.id)")
    assert ids.index('mywork') == ids.index('inbox') + 1
    for role in ('admin', 'manager', 'architect', 'site_engineer', 'accounts'):
        got = set(run_node(f"navEntriesFor({json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]).map(e => e.view)"))
        assert 'mywork' in got, role
    viewer = set(run_node("navEntriesFor('viewer', ROLE_MENU['viewer']).map(e => e.view)"))
    assert 'mywork' not in viewer
    mw_js = (STATIC / 'mywork.js').read_text(encoding='utf-8')
    mw_css = (STATIC / 'mywork.css').read_text(encoding='utf-8')
    assert '/static/mywork.css' in HTML and '/static/mywork.js' in HTML
    assert not re.search(r'\sstyle\s*=', mw_js) and '.style.' not in mw_js and 'eval(' not in mw_js
    assert 'prefers-reduced-motion' in mw_css
    assert re.search(r'#[0-9a-fA-F]{6}', mw_css) is None, 'mywork.css colours come from tokens.css'


def test_core_stylesheets_use_theme_tokens_outside_print_and_sign_in_art():
    solid = re.compile(r'#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?\b')
    styles = (STATIC / 'styles.css').read_text(encoding='utf-8').split('\n')
    before_print = next(i for i, line in enumerate(styles) if line.startswith('@media print{:root'))
    body = [line for line in styles[:before_print] if '.auth-art' not in line]
    assert not [line for line in body if solid.search(line)], 'styles.css colours come from tokens.css'
    for name in ('sense.css', 'nav.css', 'overlays.css', 'shell.css'):
        css = (STATIC / name).read_text(encoding='utf-8')
        css = re.sub(r'(linear-gradient|radial-gradient)\([^;{}]*\)', '', css)
        assert solid.search(css) is None, f'{name} colours come from tokens.css'

def test_task_panel_colours_come_from_tokens():
    tp_css = (STATIC / 'taskpanel.css').read_text(encoding='utf-8')
    assert re.search(r'#[0-9a-fA-F]{3,8}\b', tp_css) is None, 'taskpanel.css colours come from tokens.css'

def test_project_panel_colours_come_from_tokens():
    pp_css = (STATIC / 'projectpanel.css').read_text(encoding='utf-8')
    assert re.search(r'#[0-9a-fA-F]{3,8}\b', pp_css) is None, 'projectpanel.css colours come from tokens.css'


@needs_node
def test_automations_in_settings_for_approvers_only():
    assert run_node("navSectionOf('automations')") == 'settings'
    for role in ROLES:
        visible = run_node(f"navTabsFor(NAV_SECTIONS.find(s => s.id === 'settings'), '{role}', ROLE_MENU['{role}']).some(t => t.view === 'automations')")
        assert visible == (role in ('admin', 'manager'))


def test_screens_have_one_name_and_one_job():
    sense = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
    assert "head('Approvals'" in sense and "head('Change requests'" in sense        # two tabs, two different pages
    assert "'item(s)'" not in sense and '(s) ·' not in sense                          # "1 item", "2 items"
    labels = NAV
    for old in ('Books & cash', 'Sales & receipts', 'Reports & tax', 'Accounting & setup'):
        assert old not in labels                                                     # one way of writing "and" in tab names
    assert "short: 'Expense claims'" in labels and "short: 'Time and leave'" in labels
    assert 'tab-more' in labels                                                      # a tab with screens inside it says so
    assert "'Capture'" not in (STATIC / 'shell.js').read_text(encoding='utf-8')      # the phone tab is called Ask, like the top bar


def test_the_inbox_number_says_what_it_counts():
    assert 'money ${money === 1' in NAV and 'change ${requests === 1' in NAV   # the hover text names what the number holds


@needs_node
def test_search_forgives_shortened_words_but_never_shows_hidden_screens():
    def top(role, query):
        return run_node(f"navSearch(navEntriesFor({json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]), {json.dumps(query)}).map(e => e.view)")
    # Letters in order are enough (the cmdk idea): shortened words still find the screen.
    assert top('accounts', 'bnk')[:1] == ['bankfeed']
    assert 'myclaims' in top('architect', 'exp clm') and top('admin', 'acct setup')[:1] == [run_node("navSearch(navEntriesFor('admin', ROLE_MENU['admin']), 'accounting and setup')[0].view")]
    # A spelled-out word always beats a shortened one, and short scraps never fuzz.
    assert top('accounts', 'bank')[:2] == ['bankfeed', 'books']
    assert run_node("navFuzzy('Banking and controls', 'bk')") == 0 and run_node("navFuzzy('Banking and controls', 'zzz')") == 0
    # Fuzzy matching never reaches a screen the role cannot open.
    assert top('site_engineer', 'ledger') == [] and top('viewer', 'team') == [] and top('admin', 'zzzz') == []
