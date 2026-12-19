"""The eight fixes from the screen survey (PR after #422): AI reader loads itself, Approval rules is grouped and searchable,
Money is two rows of tabs, the Ledger shows fewer buttons, Working time is one form in hours, Tax tools speaks plainly with
dropdowns as tall as text boxes, People hides empty columns, and touch targets are 44px. Fictional data only.
Browser behaviour is in check_screens_smoke.py::test_eight_screen_fixes_in_the_browser."""
import re
from pathlib import Path

from tests.gk_harness import needs_node, run

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
read = lambda name: (STATIC / name).read_text(encoding='utf-8')


def test_ai_reader_loads_itself_however_it_is_opened():
    ai = read('ai_reader.js')
    view = ai[ai.index('function aiView()'):ai.index('const _aiRender')]
    assert 'aiEnsureLoaded()' in view                     # drawing the screen starts the load (search, Back, reload)
    assert 'data-ai-retry' in view and 'a.failed' in view   # a failed load says so and offers Try again, never "Loading…" forever


def test_ledger_shows_a_few_everyday_actions_and_keeps_the_rest_one_tap_away():
    uni = read('universal.js')
    body = uni[uni.index('function ledgerView(){'):uni.index('function staffReimbursementPanel(){')]
    # Buttons outside a <details> menu are what a person sees at first.
    outside = re.sub(r'<details class="money-more">.*?</details>', '', body, flags=re.S)
    outside = re.sub(r'<details class="account-more.*?</details>', '', outside, flags=re.S)
    assert len(re.findall(r'<button', outside)) <= 8, len(re.findall(r'<button', outside))   # was 25
    for action in ('finance-po', 'finance-allocate-advance', 'integrity', 'reversals', 'periods', 'finance-enable-cash'):
        assert f'data-u="{action}"' in body, action                                            # nothing was taken away


def test_dropdowns_are_as_tall_as_text_boxes_and_touch_targets_are_44px():
    assert 'select.form-input{min-height:44px;' in read('sense.css')
    kit = read('uikit.css')
    touch = kit[kit.index('@media (pointer:coarse){\n  label:has(> input[type="checkbox"])'):]
    assert 'min-height:44px' in touch and '.cx-link' in touch and 'details > summary' in touch


def test_tax_tools_use_plain_words():
    rp = read('reports.js')
    for jargon in ('Taxable base', 'Firm state', 'TDS deductor active', 'Live GST & TDS Calculator', 'Cadence', 'draft-only, never auto-posts'):
        assert jargon not in rp, jargon
    assert 'Amount before tax' in rp and 'Do you deduct TDS?' in rp


def test_month_end_says_the_month_in_words():
    me = read('monthend.js')
    assert 'const meWords' in me and 'Lock ${esc(meWords(month))}' in me and 'gkPanel(`${month}' not in me


@needs_node
def test_people_hides_columns_nobody_filled_and_nudges_the_editor():
    got = run(['people.js'], r"""
replies['/api/people'] = {can_edit: true, people: [
  {id: 1, name: 'Fictional Owner', designation: '', department: '', manager_name: '', work_location: '', work_state_name: '', status: 'active'},
  {id: 2, name: 'Fictional Lead', designation: 'Studio lead', department: '', manager_name: '', work_location: '', work_state_name: '', status: 'active'}]};
state.view = 'people';
(async () => { console.log(JSON.stringify(await settle(pePeopleView))); })();
""")
    assert 'Studio lead' in got and '>Reports to<' not in got and '>Place of work<' not in got   # all-empty columns are left out
    assert 'Not set' in got                                                                    # a gap in a used column says so
    assert 'One person has no job title yet' in got and '>FO<' in got                          # the nudge, and initials by the name
