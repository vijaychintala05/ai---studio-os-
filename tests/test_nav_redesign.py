"""The menus (owner's design): a second panel beside an icon menu on a computer; on a phone a round button that lists the screens of
the area you are in, instead of tabs along the top; Money on the owner's bar; one record or Ask Sensy in the right-hand panel; searches
and the scroll place kept; and a plain message for a link to a screen your role does not have. Fictional."""
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def read(name):
    return (STATIC / name).read_text(encoding='utf-8')


NAV, SHELL, FLOWS, SENSE, APP = (read(n) for n in ('nav.js', 'shell.js', 'flows.js', 'sense_ux.js', 'app.js'))


def test_a_phone_has_no_top_tabs_and_the_rule_is_loaded_last():
    css = read('nav.css')
    rule = '.shell .page #sectionTabs,.shell .page.has-settings-index #sectionTabs,.shell .page #sectionSubTabs{display:none}'
    assert css.rindex(rule) > css.rindex('.directory-trigger')                       # later than the Books menu rules it overrides


def test_the_round_button_lists_only_the_current_area_and_uses_the_same_destinations():
    area = NAV.split('function navAreaMenu()')[1].split('function openDirectory')[0]
    assert 'navSectionOf(state.view, state.ntTab)' in area and 'navTabsFor(section, navRole(), navMenu())' in area   # role rules apply
    assert 'destinationAttrs(t)' in SHELL and '#subMenu button' in NAV                   # registers and actions work from it too
    for name in ('.sub-fab', '.sub-pop', 'body.has-sub-menu .content'):
        assert name in read('shell.css')
    assert '.style.' not in SHELL


def test_the_second_panel_collapses_the_menu_and_can_be_closed():
    assert "classList.toggle('has-side-panel', side)" in NAV and 'data-side-close' in NAV and 'auto-rail' in NAV
    css = read('nav.css')
    assert '#sidebar.auto-rail' in css and '#sidebar.auto-rail.peek' in css
    assert 'id="pinScreen"' in read('index.html') and 'aria-pressed' in NAV.split('function navPaintPinButton')[1][:900]


def test_the_right_hand_panel_keeps_the_record_for_back_to():
    assert "const SENSE_RECORDS = ['mywork', 'task-detail']" in SENSE and 'function senseBackToRecord' in SENSE
    assert 'senseHoldRecord()' in SENSE.split('function senseOpenAskDrawer')[1]
    assert 'senseLeaveDrawer()' in SENSE.split('function senseOpenAskDrawer')[1]        # a half-filled form is not swapped away silently
    html = read('index.html')
    assert 'id="senseDrawerBack"' in html and 'id="senseDrawerAsk"' in html


def test_searches_are_kept_and_a_refused_link_says_so():
    assert "'studioos-find:'+(state.user?.username||'')" in APP                     # kept per person
    assert 'You don’t have access to this screen.' in FLOWS


def test_the_theme_can_follow_the_device_and_money_lists_can_be_pinned():
    theme = read('theme.js')
    assert "localStorage.removeItem('studioos-theme')" in theme and 'data-theme-set="device"' in read('index.html')
    assert "['bills', 'All bills']" in NAV.split('function navPinnable()')[1][:300]
