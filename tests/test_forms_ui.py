"""Shared form layer (forms_ui.css / forms_ui.js): plain-English errors, wiring, and grouped sections (fictional data only)."""
import json
import re
import shutil
import subprocess

import pytest

from tests.format_js import STATIC

needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def run(body):
    source = (STATIC / 'forms_ui.js').read_text(encoding='utf-8')
    # Only the pure helpers: stop before the code that needs a browser page.
    head = source[:source.index('let fuCounter')]
    program = f"""
const vm = require('node:vm');
const ctx = vm.createContext({{console, JSON, String}});
vm.runInContext({json.dumps(head)}, ctx);
vm.runInContext({json.dumps(body)}, ctx);
"""
    done = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_error_messages_are_plain_english():
    got = run("""
const input = (extra) => Object.assign({type: 'text', tagName: 'INPUT', minLength: 3, maxLength: 10, min: '0', max: '9', title: ''}, extra);
console.log(JSON.stringify({
  missing: fuMessage({valid: false, valueMissing: true}, input({})),
  choose: fuMessage({valid: false, valueMissing: true}, input({tagName: 'SELECT'})),
  email: fuMessage({valid: false, typeMismatch: true}, input({type: 'email'})),
  short: fuMessage({valid: false, tooShort: true}, input({})),
  low: fuMessage({valid: false, rangeUnderflow: true}, input({})),
  ok: fuMessage({valid: true}, input({})),
}));""")
    assert got['missing'] == 'This is needed.'
    assert got['choose'] == 'Choose an option.'
    assert 'name@example.com' in got['email']
    assert got['short'] == 'Use at least 3 characters.'
    assert got['low'] == 'Must be 0 or more.'
    assert got['ok'] == ''


@needs_node
def test_label_falls_back_to_aria_label_then_placeholder():
    got = run("""
const mk = (labels, aria, placeholder, name) => ({labels, getAttribute: k => (k === 'aria-label' ? aria : null), placeholder, name});
console.log(JSON.stringify({
  labelled: fuLabelOf(mk([{textContent: ' Amount (₹) * '}], null, '', 'amount')),
  aria: fuLabelOf(mk([], 'Search bills', '', 'q')),
  placeholder: fuLabelOf(mk([], null, 'Vendor name', 'v')),
  name: fuLabelOf(mk([], null, '', 'gst_no')),
}));""")
    assert got == {'labelled': 'Amount (₹)', 'aria': 'Search bills', 'placeholder': 'Vendor name', 'name': 'gst_no'}


def test_page_loads_the_shared_form_layer_last():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    css_links = re.findall(r'href="/static/([^"]+\.css)"', html)
    assert css_links[-1] == 'forms_ui.css', 'forms_ui.css must load last so it wins over the older form styles'
    assert html.index('/static/notify.js') < html.index('/static/forms_ui.js'), 'forms_ui.js wraps notify, so it loads after it'


def test_shared_layer_has_no_inline_styles_or_script_injection():
    js = (STATIC / 'forms_ui.js').read_text(encoding='utf-8')
    assert '.style.' not in js and 'setAttribute(\'style\'' not in js and 'innerHTML' not in js, 'strict CSP: no inline styles, no HTML strings'
    css = (STATIC / 'forms_ui.css').read_text(encoding='utf-8')
    for needed in ('.field-error', '.form-summary', '.form-banner', '.form-section', '.choice-list', 'aria-invalid'):
        assert needed in css


def test_long_forms_are_grouped_into_labelled_sections():
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    # Site report, site expense and New person are the compact form now: one lead line, chips, and folds instead of sections.
    # check_compact_site_forms.py opens and saves each of them.
    for name in ('siteReportFormHtml', 'siteExpenseFormHtml', 'personFormHtml'):
        body = app[app.index(f'function {name}('):]
        assert '<div class="fc">' in body[:400] and 'fcLead(' in body[:400], name
    assert "{ kind" not in app  # guard against an accidental paste
    books = (STATIC / 'books_more.js').read_text(encoding='utf-8')
    assert '<legend>What to run</legend>' in books and '<legend>Narrow it down</legend>' in books
    assert 'hold Ctrl' not in books, 'the multi-select is a tick-list now'
    assert '<legend>Order details</legend>' in (STATIC / 'universal.js').read_text(encoding='utf-8')


def test_the_longest_forms_are_grouped_and_stay_balanced():
    expected = {
        'books.js': ('Who it is from', 'Bill details', 'Tax', 'Note', 'What was spent', 'Who was paid and how', 'Billing and project', 'Notes and reason', 'Accounts', 'Amount and details'),
        # work_mgmt.js uses the compact form now (check_compact_site_forms.py)
        'reports.js': ('Place of supply', 'Tax rules', 'Which account', 'What to repeat'),
        'universal.js': ('Bank account', 'Account codes'),
        'books_more.js': ('Asset', 'Depreciation', 'Accounts in the books'),
        'ai_reader.js': ('Model', 'Spending limits'),
    }
    for name, titles in expected.items():
        source = (STATIC / name).read_text(encoding='utf-8')
        for title in titles:
            assert f'<legend>{title}</legend>' in source, (name, title)
        assert source.count('<fieldset class="form-section">') == source.count('</fieldset>') - source.count('<fieldset class="g-field">'), f'{name}: every section opens and closes'


def test_tick_list_follows_replaced_options():
    js = (STATIC / 'forms_ui.js').read_text(encoding='utf-8')
    assert 'observe(select, {childList: true})' in js


def test_no_browser_prompt_pop_ups_collect_input_any_more():
    for path in sorted(STATIC.glob('*.js')):
        assert 'window.prompt(' not in path.read_text(encoding='utf-8'), f'{path.name}: use askReason / askDate / askText'
    interaction = (STATIC / 'interaction.js').read_text(encoding='utf-8')
    assert 'function askReason' in interaction and 'function askDate' in interaction
    assert 'Write at least 5 characters.' in interaction


def test_the_client_portal_says_what_is_wrong_next_to_the_field():
    js = (STATIC / 'portal.js').read_text(encoding='utf-8')
    for text in ('Enter your phone number or email address.', 'Enter the 6-digit code we sent you.', 'Say what should change.', 'Write a message first.'):
        assert f"fieldError(" in js and text in js, text
    assert 'field-error' in (STATIC / 'portal.css').read_text(encoding='utf-8')
    # the portal stays a fixed, minimal file list: nothing from the staff form layer is served there
    html = (STATIC / 'portal.html').read_text(encoding='utf-8')
    assert 'forms_ui' not in html


def test_shared_layer_covers_labels_stars_amounts_dates_passwords_and_saving():
    js = (STATIC / 'forms_ui.js').read_text(encoding='utf-8')
    for name in ('fuLabelRow', 'fuMarkRequired', 'fuAmountEcho', 'fuDateShortcuts', 'fuPasswordToggles', 'window.api = function'):
        assert name in js, name
    css = (STATIC / 'forms_ui.css').read_text(encoding='utf-8')
    for rule in ('[data-req]::after', '.v-ask.v-labelled', '.date-today', '.pw-toggle', '.btn[aria-busy="true"]', 'min-height: 44px'):
        assert rule in css, rule
    quick = (STATIC / 'quickadd.js').read_text(encoding='utf-8')
    assert "new Event('invalid'" in quick, 'the quick-add form skips the browser check, so it raises the same inline errors itself'
    assert 'function uGroupFields' in (STATIC / 'universal.js').read_text(encoding='utf-8')


def test_the_workload_check_reads_in_order_and_its_boxes_line_up():
    form = (STATIC / 'newwork.js').read_text(encoding='utf-8').split('<form id="nwWorkloadForm"', 1)[1].split('</form>', 1)[0]
    order = [form.index(f'name="{name}"') for name in ('assignee', 'hours', 'start', 'due')]
    assert order == sorted(order), 'person and hours, then start before due'
    css = (STATIC / 'forms_ui.css').read_text(encoding='utf-8')
    assert '.v-field > .date-today { grid-column: 2; grid-row: 1;' in css, 'Today sits on the label line, not under the box'
    assert '#nwWorkloadForm.v-labelled > .btn { grid-column: 1 / -1; }' in css
