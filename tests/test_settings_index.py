"""Settings lists its screens in named groups beside the page. Every screen stays listed exactly once."""
from .test_nav_menu import CSS, NAV, needs_node, run_node


@needs_node
def test_every_settings_screen_is_in_exactly_one_group():
    got = run_node("""(() => { const tabs = navPrimaryTabsFor(NAV_SECTIONS.find(s => s.id === 'settings'), 'admin', ROLE_MENU.admin);
      const groups = NAV_SETTINGS_GROUPS.map(name => ({name, tabs: tabs.filter(t => t.group === name)})).filter(g => g.tabs.length);
      return {all: tabs.map(t => t.view + (t.tab || '')).sort(), grouped: groups.flatMap(g => g.tabs.map(t => t.view + (t.tab || ''))).sort(),
              names: groups.map(g => g.name)}; })()""")
    assert got['grouped'] == got['all']
    assert got['names'] == ['People', 'Work', 'AI', 'Records', 'Documents', 'System']


def test_the_list_is_wired_and_styled():
    assert "classList.toggle('has-settings-index'" in NAV
    assert '.page.has-settings-index' in CSS
