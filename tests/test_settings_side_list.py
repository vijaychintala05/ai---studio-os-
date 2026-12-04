"""Settings: the screens are grouped in a list down the left on wide screens (1024px and up), and stay one scrolling row
on narrow screens. Every primary Settings screen belongs to exactly one group, the groups are in the agreed order, and
the page wiring has no inline styles (strict CSP). The map is checked with node. All names and roles are fictional."""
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

GROUPS = ['People', 'AI', 'Records', 'Documents', 'System']
# the 12 primary Settings screens, by group (the other two, Working time and Try before proposing, sit inside a screen)
EXPECTED = {
    'People': ['team', 'approvalrules'],
    'AI': ['settings', 'aireader', 'agents'],
    'Records': ['newtypes', 'universal', 'restructure'],
    'Documents': ['pdflook'],
    'System': ['selfcheck', 'admintools', 'safety'],
}
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def run_node(expr):
    pure = NAV.split('/* --- page wiring')[0].replace("'use strict';", '')
    script = pure + f"\nconsole.log(JSON.stringify({expr}));"
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_every_primary_settings_screen_has_one_group_in_order():
    tabs = run_node("NAV_SECTIONS.find(s => s.id === 'settings').tabs.filter(t => !t.parent && !t.inside)"
                    ".map(t => ({view: t.view, tab: t.tab || '', group: t.group || ''}))")
    assert run_node('NAV_SETTINGS_GROUPS') == GROUPS
    assert all(t['group'] in GROUPS for t in tabs), tabs
    by_group = {g: [t['view'] for t in tabs if t['group'] == g] for g in GROUPS}
    assert by_group == EXPECTED


@needs_node
def test_the_list_follows_the_group_order_and_keeps_every_screen():
    seen = run_node("NAV_SETTINGS_GROUPS.flatMap(g => NAV_SECTIONS.find(s => s.id === 'settings').tabs"
                    ".filter(t => !t.parent && !t.inside && t.group === g).map(t => t.label))")
    all_labels = run_node("NAV_SECTIONS.find(s => s.id === 'settings').tabs.filter(t => !t.parent && !t.inside).map(t => t.label)")
    assert sorted(seen) == sorted(all_labels)
    assert len(seen) == 12


def test_the_list_is_on_the_page_beside_the_content():
    assert 'id="settingsRail"' in HTML and 'id="pageBody"' in HTML
    body = HTML.split('id="pageBody"')[1].split('</div>')[0]
    assert body.index('id="settingsRail"') < body.index('id="mainContent"')


def test_wide_and_narrow_rules_are_in_the_stylesheet():
    assert '.settings-rail{' in CSS and '.settings-rail[hidden]' in CSS
    assert 'body.settings-page .content{max-width:' in CSS
    assert 'box-shadow:inset 3px 0 0 var(--sense-amber)' in CSS      # same amber marker as the main menu
    assert 'navWideNav()' in NAV and 'min-width: 1024px' in NAV
    assert '@media (max-width:1023px)' in CSS and 'body.settings-page .section-tabs{flex-wrap:nowrap;overflow-x:auto' in CSS


def test_the_page_wiring_has_no_inline_styles():
    assert not re.search(r'style\s*=\s*["\']', NAV)
    assert 'style=' not in HTML.split('id="pageBody"')[1].split('</main>')[0]
