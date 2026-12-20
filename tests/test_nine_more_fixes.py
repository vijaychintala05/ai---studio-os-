"""The nine follow-ups from the second screen survey. Fictional data only.
1 a viewer's My work explains itself instead of a "Try again" that can never work; 2 one greeting, in the studio's time zone;
3 Home names one next step; 4 the wordy screens fold their details; 5 AI settings has one name and only AI on it;
6 the Me page folds each place and can be searched; 7 no leftover "ticket" in what people read; 8 Approvals reads the waiting
requests from the server, not the newest 100 of all; 9 the Home action bar stays one row on a 320px phone.
Browser behaviour is in check_screens_smoke.py::test_nine_more_fixes_in_the_browser."""
import json
import re
import subprocess
from pathlib import Path

from tests.gk_harness import needs_node, run

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
read = lambda name: (STATIC / name).read_text(encoding='utf-8')


def test_a_viewer_sees_what_my_work_is_not_a_permission_error():
    mw = read('mywork.js')
    view = mw[mw.index('function myworkView()'):]
    guard = view[:view.index('\n  }\n') + 4]
    assert "navCanOpen('mywork')" in guard and 'Try again' not in guard
    assert "view: 'projects'" in guard                   # it points somewhere the viewer can go


@needs_node
def test_the_greeting_uses_the_studio_clock_not_the_browser_clock():
    app = read('app.js')
    line = next(l for l in app.splitlines() if l.startswith('function studioGreeting()'))
    script = ("const studioZone = () => 'Asia/Kolkata';\n" + line + "\n"
              "const RealDate = Date; const at = iso => { globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [iso])); } }; const g = studioGreeting(); globalThis.Date = RealDate; return g; };\n"
              "console.log(JSON.stringify([at('2026-12-19T03:00:00Z'), at('2026-12-19T08:00:00Z'), at('2026-12-19T12:00:00Z')]));")
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    # 08:30, 13:30 and 17:30 in India: the same answer whatever zone the browser is in.
    assert json.loads(out.stdout) == ['Good morning', 'Good afternoon', 'Good evening']
    assert 'getHours()' not in read('home.js').split('const greeting')[1][:200]
    assert 'studioGreeting()' in read('home.js') and 'studioGreeting()' in read('chat.js')


def test_home_shows_one_greeting_and_one_next_step_when_the_brief_is_there():
    mw = read('mywork.js')
    card = mw[mw.index('function mwBriefCard('):]
    card = card[:card.index('\n}\n')]
    assert 'opts.compact' in card                         # Home's copy of the brief has no greeting of its own and no second button
    home = read('home.js')
    assert "homeLink('mywork', 'Open My work'" in home     # the single next step when the brief is shown
    assert "const mine = homeBrief && (!priority || priority.key === 'my_tasks');" in home   # your own tasks: My work, not Today as well


def test_me_page_folds_each_place_and_has_a_find_box():
    nav = read('nav.js')
    me = nav[nav.index('function navMeView()'):nav.index('function navPaintMe()')]
    assert '<details class="panel me-panel me-group"' in me and 'me-group-count' in me
    assert 'id="meFind"' in me and 'function navMeFilter(' in me
    assert "state.meFrom" in me                            # the place you came from starts open
    assert "state.meFrom=state.view" in read('app.js')


def test_ai_settings_has_one_name_and_only_ai_on_it():
    app = read('app.js')
    assert "settings:'AI settings'" in app and 'AI Providers' not in app
    settings = app[app.index('function settings(){'):app.index('function friendlyValue(')]
    assert '/api/export' not in settings and 'How StudioOS is built' not in settings
    assert 'data-view="aireader"' in settings              # says where the other AI screen is
    assert 'projectControlsPanelHtml' not in settings and 'taskControlsPanelHtml' not in settings   # not AI: moved to Working time
    tw = read('timework.js')
    assert "['projects', 'Project rules', () => projectControlsPanelHtml()]" in tw and "['tasks', 'Task rules', () => taskControlsPanelHtml()]" in tw
    assert "state.view === 'worktime' && isAdmin() && !ppFormState.controlsLoading" in read('projectpanel.js')
    safety = app[app.index('const safetyExportPanel'):app.index('function account(){')]
    assert 'href="/api/export"' in safety and safety.count('safetyExportPanel()') == 2   # shown with or without a backup report


def test_wordy_screens_fold_their_details():
    pdf = read('pdflook.js')
    # The integrated editor keeps per-document choices in a separate, initially hidden tab.
    assert ('data-pl-panel="templates"${active === \'templates\' ? \'\' : \' hidden\'}' in pdf
            and "const templates = saved.documents.map" in pdf and "gkSelect('Design'" in pdf)
    alls = read('allsettings.js')
    assert '<details class="as-more"><summary>More</summary>' in alls
    rp = read('reports.js')
    tax = rp[rp.index('function rpTaxToolsView()'):rp.index('const rpBudgetRequests')]
    assert tax.count("rpFoldOpen(") == 2 and '<details class="rp-more' in tax
    for form in ('rpTaxCalcForm', 'rpTaxSettingForm', 'rpRecurringForm', 'rpBudgetForm'):
        assert f'id="{form}"' in tax, form                 # folded, never removed
    graph = read('graph.js')
    assert "head('Records and workflows'" in graph and "head('Work'" not in graph
    assert '<summary>More about this pack</summary>' in graph


def _visible_text(js):
    """String literals and template text, with comments, code inside ${...} and HTML tags taken out."""
    js = re.sub(r'/\*.*?\*/', ' ', js, flags=re.S)
    js = re.sub(r'(?m)(^|[;{}\s])//[^\n]*', r'\1', js)
    text = ' '.join(a or b for a, b in re.findall(r"'([^'\\\n]*)'|`([^`]*)`", js, flags=re.S))
    text = re.sub(r'\$\{[^}]*\}', ' ', text)
    return re.sub(r'<[^>]+>', ' ', text)


def test_no_leftover_ticket_wording_on_the_screens_that_had_it():
    for name in ('intake.js', 'ai_reader.js', 'books_more.js', 'chart.js', 'graph.js', 'money_form.js', 'restructure.js', 'universal.js'):
        words = _visible_text(read(name))
        hits = [m for m in re.findall(r'[A-Za-z ]{0,20}\btickets?\b[A-Za-z ]{0,20}', words)
                if not re.search(r'[a-z]_ticket|ticket_|ticket-|open-ticket|/tickets', m)]
        assert not [h for h in hits if re.search(r'(a|an|the|one|another|same|approval|Admin|Advance|Category) tickets?\b', h)], (name, hits)
    chat = read('chat.js')
    assert 'Open change request</button>' in chat and 'Open ticket for review' not in chat


def test_approvals_asks_the_server_for_waiting_requests_a_page_at_a_time():
    app = read('app.js')
    key = app[app.index('function ticketPageKey(){'):]
    key = key[:key.index('}\n')]
    assert "state.view==='approvals'" in key and 'waiting=true' in key and 'DECISION_PAGE' in key
    assert 'const TICKET_PAGE=100,DECISION_PAGE=200;' in app
    assert "v==='approvals')&&state.user)return refresh()" in app     # opening Approvals loads its own list
    ux = read('sense_ux.js')
    assert 'function diPager(' in ux and 'diPager(rows.length)' in ux


def test_the_server_pages_waiting_requests_up_to_200(admin):
    assert admin.get('/api/tickets?limit=200&offset=0&waiting=true').status_code == 200
    assert admin.get('/api/tickets?limit=201&offset=0&waiting=true').status_code == 422


def test_the_home_action_bar_keeps_one_row_on_the_narrowest_phones():
    css = read('home.css')
    block = css[css.index('@container (max-width: 340px) {'):]
    assert 'white-space: nowrap' in block and 'span[aria-hidden="true"] { display: none; }' in block
    assert css.count('{') == css.count('}')


@needs_node
def test_the_me_page_draws_folded_groups_with_counts():
    got = run(['nav.js'], r"""
state.user = {role: 'admin', username: 'fictional.admin'}; state.meFrom = 'projects';
globalThis.document = Object.assign(globalThis.document || {}, {documentElement: {getAttribute: () => 'light'}});
globalThis.ROLE_MENU = {}; globalThis.icon = () => '';
console.log(JSON.stringify(navMeView()));
""")
    assert 'id="meFind"' in got
    groups = re.findall(r'<details class="panel me-panel me-group" data-me-group="([^"]+)"( open)?>', got)
    assert len(groups) >= 3 and sum(1 for _, o in groups if o) == 1, groups     # only the place you came from is open
