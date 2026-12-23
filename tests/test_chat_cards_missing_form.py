"""Chat cards: one pop-up form for every detail of a draft, shared typing rules, and plainer flags.
The helper functions in studioos/static/chat.js have no page or network in them, so the tests run that block directly with node.
All names and amounts are fictional."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
JS = (STATIC / 'chat.js').read_text(encoding='utf-8')
CSS = (STATIC / 'styles.css').read_text(encoding='utf-8')
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def run_node(expr):
    block = JS.split('// --- pure card helpers')[1].split('\n', 1)[1].split('// --- end pure card helpers')[0]
    block += JS[JS.index('function cxDraftFieldChoices('):JS.index('function cxChooseDraft(')]
    out = subprocess.run(['node', '-e', block + f"\nconsole.log(JSON.stringify({expr}));"], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def card(items, status='draft'):
    return {'id': 7, 'status': status, 'items': items}


def item(item_id=1, fields=None, status='pending', **extra):
    return {'id': item_id, 'title': 'Expense', 'status': status, 'after': {'vendor': None}, 'fields': fields or [], **extra}


def field(key, marker='missing', **extra):
    return {'key': key, 'label': key.title(), 'marker': marker, **extra}


@needs_node
def test_rupees_become_paise_and_bad_amounts_are_refused():
    it = item(fields=[field('amount_paise')])
    assert run_node(f"cxCoerce({json.dumps(it)}, 'amount_paise', '3,200')") == {'value': 320000}
    assert run_node(f"cxCoerce({json.dumps(it)}, 'amount_paise', '₹12500.50')") == {'value': 1250050}
    assert 'error' in run_node(f"cxCoerce({json.dumps(it)}, 'amount_paise', 'lots')")
    assert 'error' in run_node(f"cxCoerce({json.dumps(it)}, 'amount_paise', '-5')")
    assert run_node(f"cxCoerce({json.dumps(it)}, 'vendor', 'Anil Plumbing')") == {'value': 'Anil Plumbing'}


@needs_node
def test_other_typing_rules_are_kept():
    it = item(fields=[field('cost', type='money')])
    assert run_node(f"cxCoerce({json.dumps(it)}, 'cost', '2500')") == {'value': 250000}
    assert 'error' in run_node(f"cxCoerce({json.dumps(it)}, 'cost', '0')")                  # money must be above zero
    plain = item()
    assert run_node(f"cxCoerce({json.dumps(plain)}, 'progress', '40')") == {'value': 40}
    assert 'error' in run_node(f"cxCoerce({json.dumps(plain)}, 'progress', '4x')")
    assert run_node(f"cxCoerce({json.dumps(plain)}, 'gst_included', 'true')") == {'value': True}
    assert run_node(f"cxCoerce({json.dumps(plain)}, 'gst_included', '')") == {'value': None}
    assert run_node(f"cxCoerce({json.dumps(plain)}, 'slots.gst_rate', '18%')") == {'value': 18}


@needs_node
def test_changing_one_field_keeps_the_rest_and_groups_work():
    assert run_node("cxAfterWith({a: 1, b: 2}, 'b', 9)") == {'a': 1, 'b': 9}
    assert run_node("cxAfterWith({data: {x: 1, y: 2}}, 'data.y', 5)") == {'data': {'x': 1, 'y': 5}}
    assert run_node("cxAfterWith({a: 1}, 'data.y', 5)") == {'a': 1, 'data': {'y': 5}}


def form(it, layout=(), asks=()):
    return run_node(f"cxFormFields({json.dumps(it)}, {json.dumps(list(layout))}, {json.dumps(list(asks))})")


@needs_node
def test_the_form_lists_every_detail_of_every_kind_of_draft_and_hides_server_references():
    everyday = item(1, [field('amount_paise'), field('vendor'), field('what', marker='sourced', raw='Tiles'), field('request_key', raw='k1'), field('id', raw=4)])
    assert [f['key'] for f in form(everyday)] == ['amount_paise', 'vendor', 'what']              # filled details can be corrected there too
    universal = item(3, [field('project_id', type='project'), field('values.title', type='text', required=True)], graph=True)
    assert [f['key'] for f in form(universal)] == ['project_id', 'values.title']
    books = item(4, [field('slots.amount', type='money'), field('accounts.item', raw=5, choices=[{'value': 5, 'label': 'Cement'}])])
    assert [f['key'] for f in form(books)] == ['slots.amount', 'accounts.item']
    assert form(item(1, [field('vendor', locked=True)])) == []                                    # a locked detail is not in the form
    many = item(1, [field(f'f{i}') for i in range(12)])
    assert len(form(many)) == 12                                                                 # nothing is left out for length any more


@needs_node
def test_an_empty_draft_still_gets_the_whole_normal_form():
    layout = [{'key': 'project', 'label': 'Project', 'required': True}, {'key': 'title', 'label': 'Task title', 'required': True},
              {'key': 'due_date', 'label': 'Due date', 'required': False}, {'key': 'custom.zone', 'label': 'Zone', 'required': False}]
    bare = {**item(), 'after': {}}
    got = form(bare, layout)
    assert [f['key'] for f in got] == ['project', 'title', 'due_date', 'custom.zone'] and all(f['blank'] for f in got)
    assert run_node(f"cxStillNeeded({json.dumps(got)})") == {'must': ['Project', 'Task title'], 'other': []}
    personal = {**item(), 'after': {'task_type': 'personal', 'title': 'Call the carpenter', 'custom': {'zone': 'North'}}}
    got = {f['key']: f for f in form(personal, layout)}
    assert got['project']['required'] is False and got['title']['raw'] == 'Call the carpenter' and got['custom.zone']['raw'] == 'North'


@needs_node
def test_a_list_with_nothing_to_choose_is_shown_but_never_asked_for():
    got = form(item(1, [field('vendor_id', type='record_id', locked=True, raw=None)]))
    assert [(f['key'], f['choices']) for f in got] == [('vendor_id', [])]
    assert run_node(f"cxStillNeeded({json.dumps(got)})") == {'must': [], 'other': []}


@needs_node
def test_only_changed_details_are_sent_and_an_emptied_box_clears_its_value():
    it = {**item(1, [field('amount_paise', marker='sourced', raw=100000), field('vendor', marker='sourced', raw='Anil'), field('note', marker='sourced', raw='x')]),
          'after': {'amount_paise': 100000, 'vendor': 'Anil', 'note': 'x'}}
    fields = json.dumps(form(it))
    before = {'amount_paise': '1000', 'vendor': 'Anil', 'note': 'x'}
    def changes(now):
        return run_node(f"cxFormChanges({json.dumps(it)}, {fields}, {json.dumps(before)}, {json.dumps({**before, **now})})")
    assert changes({})['changes'] == {}
    assert changes({'amount_paise': '2,500'}) == {'after': {'amount_paise': 250000, 'vendor': 'Anil', 'note': 'x'}, 'changes': {'amount_paise': 250000}}
    assert changes({'amount_paise': '', 'note': ''})['changes'] == {'amount_paise': None, 'note': ''}   # never a silent zero
    assert changes({'amount_paise': 'lots'})['key'] == 'amount_paise' and 'error' in changes({'amount_paise': 'lots'})


@needs_node
def test_questions_about_a_draft_go_into_its_form_and_other_questions_stay_in_the_chat():
    it = {**item(1, [field('vendor')]), 'after': {}}
    asks = [{'id': 'gst_included', 'text': 'Was GST included?', 'field': 'gst_included', 'item_id': 1, 'choices': [{'label': 'Yes', 'value': True}], 'free_text': False},
            {'id': 'vendor', 'text': 'Who?', 'field': 'vendor', 'item_id': 1, 'choices': [], 'free_text': True},
            {'id': 'other', 'text': 'Anything else?', 'field': None, 'item_id': None, 'choices': [], 'free_text': True}]
    got = form(it, asks=asks)
    assert [f['key'] for f in got] == ['vendor', 'gst_included'] and got[1]['label'] == 'Was GST included?'
    assert run_node(f"cxVisibleAsks({json.dumps(asks)}, {json.dumps(card([it]))}).map(a => a.id)") == ['other']
    order = {**it, 'item_type': 'finance_po'}                                                    # its questions repeat the form's own blanks
    assert run_node(f"cxVisibleAsks({json.dumps(asks)}, {json.dumps(card([order]))})") == []
    assert len(run_node(f"cxVisibleAsks({json.dumps(asks)}, null)")) == 3


@needs_node
def test_a_missing_flag_that_the_card_already_shows_is_left_out():
    it = item(fields=[field('amount_paise'), field('vendor', marker='sourced')])
    assert run_node(f"cxRedundantMissing('MISSING: amount_paise', {json.dumps(it)})") is True
    assert run_node(f"cxRedundantMissing('MISSING: vendor', {json.dumps(it)})") is False        # the card shows vendor as filled: keep the flag
    assert run_node(f"cxRedundantMissing('possible_duplicate: x', {json.dumps(it)})") is False


def test_the_chat_has_no_form_inside_a_message():
    in_card = JS.split('function cxCard(')[1].split('// v0.10.0: what a structured draft adds')[0]
    in_asks = JS.split('function cxAsks(')[1].split('\n}\n')[0]
    in_build = JS.split('function cxBuildRequest(')[1].split('\n}\n')[0]
    for part in (in_card, in_asks, in_build):
        assert '<form' not in part and 'form-input' not in part
    assert 'data-action="cx-open-form"' in in_card
    assert JS.count('function cxCoerce') == 1 and "slots.gst_rate" in JS.split('// --- end pure card helpers')[0]


def test_ok_makes_one_request_and_never_approves():
    form_code = JS.split('async function cxOpenForm(')[1].split('\n}\n')[0]
    assert form_code.count("'/api/tickets/items/'") == 1 and "url + '/edit'" in form_code
    assert 'approve' not in form_code.replace('until you approve it there', '').replace('a person approves it there', '')


def test_plain_words_and_no_inline_code():
    assert "'Missing: ' + s.replace(" in JS and '_paise' in JS.split('function humanFlag')[1].split('}')[0]
    assert 'The AI is not sure about this one' in JS
    assert not re.search(r'\sstyle\s*=', JS) and 'eval(' not in JS and not re.search(r'\son[a-z]+\s*=\s*["\']', JS)


def test_the_form_follows_the_colour_themes():
    block = CSS.split('Chat card: what is still blank')[1]
    assert 'var(--ink)' in block and 'min-height:48px' in block
    assert not re.search(r'#[0-9a-fA-F]{3,6}\b', block)


@needs_node
def test_small_reminders_are_kept_apart_from_warnings_that_matter():
    flags = ['No receipt attached.', 'This payment would take the cash account below zero.',
             'Reminder: No approved budget is set for Fictional Villa yet. This cost will be tracked.', 'something new']
    got = run_node(f"cxSplitFlags({json.dumps(flags)})")
    assert got['major'] == ['This payment would take the cash account below zero.', 'something new']      # anything unknown stays prominent
    assert len(got['minor']) == 2


@needs_node
def test_the_next_step_after_saving_fits_what_was_saved():
    projects = [{'id': 4, 'name': 'Fictional Villa'}]
    def steps(*items):
        return run_node(f"cxNextSteps({json.dumps(items)}, {json.dumps(projects)})")
    expense = {'item_type': 'finance_expense', 'status': 'approved', 'after': {'project_id': 4}}
    assert steps(expense) == [{'form': 'expense', 'label': 'Add another expense', 'project_id': 4}, {'open': 4, 'label': 'Open Fictional Villa'}]
    personal = {'item_type': 'create_task', 'status': 'approved', 'after': {'task_type': 'personal', 'project': None}}
    assert steps(personal) == [{'form': 'personal_task', 'label': 'Add another personal task', 'project_id': None}]
    assert steps(expense, personal) == [] and steps({**expense, 'after': {'project_id': 99}})[1:] == []


@needs_node
def test_a_books_entry_headline_uses_plain_words():
    entry = {'item_type': 'finance_text_entry', 'line': 'Expense paid · Dr Sand ₹5,000 · Cr Cash ₹5,000', 'fields': [
        {'key': 'slots.amount', 'raw': 500000, 'display': '₹5,000'}, {'key': 'slots.item', 'raw': 'sand', 'display': 'sand'}]}
    assert run_node(f"cxHeadline({json.dumps(entry)})") == '₹5,000 · sand'


@needs_node
def test_approve_waits_until_the_draft_can_be_saved():
    fields = [{'label': 'Amount', 'blank': True, 'needed': True, 'marker': 'missing'}, {'label': 'Category', 'blank': True, 'marker': 'missing'}]
    assert run_node(f"cxStillNeeded({json.dumps(fields)})") == {'must': ['Amount'], 'other': ['Category']}
    for item, held in (({'status': 'pending', 'not_ready': True}, True), ({'status': 'pending', 'problems': ['Fictional problem']}, True),
                       ({'status': 'pending', 'not_ready': False, 'problems': []}, False), ({'status': 'approved', 'not_ready': True}, False)):
        assert run_node(f"cxNotReady({json.dumps(item)})") is held


@needs_node
def test_an_expense_is_not_asked_in_the_chat_what_its_form_asks():
    card = {'items': [{'id': 1, 'status': 'pending', 'item_type': 'finance_expense'}]}
    asks = [{'id': 'a', 'text': 'What payment mode was used?'}, {'id': 'kal-1', 'tap': True, 'field': 'date', 'item_id': 1, 'text': 'Which day?'},
            {'id': 'is_this_a_new_payment', 'text': 'Is it a new one?'}]
    assert [a['id'] for a in run_node(f"cxVisibleAsks({json.dumps(asks)}, {json.dumps(card)})")] == ['kal-1', 'is_this_a_new_payment']
