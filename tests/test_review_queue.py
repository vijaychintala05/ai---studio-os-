"""J8: money requests reviewed one by one from chat. The server's approval rules are the only way to approve. Fictional data."""
from pathlib import Path

from tests.gk_harness import needs_node, run

CHAT = Path('studioos/static/chat.js').read_text(encoding='utf-8')


def block():
    return CHAT[CHAT.index('// J8: review'):CHAT.index('// end J8')]


STUBS = ("const senseReviewRows = items => 'ROWS';\n"
         "const approvalFiles = i => (i.attachments || []).map(f => 'FILE ' + f.filename).join('');\n"
         "const plainChangeCopy = s => String(s); const flagForRole = f => f;\n")
TICKETS = """const money = (id, extra = {}) => ({id, can_approve: true, items: [{id, item_type: 'finance_expense', status: 'pending',
  after: {amount_paise: 1000 * id}, flags: [], review_fingerprint: 'f' + id}], ...extra});
"""


@needs_node
def test_only_money_requests_this_person_may_approve_are_queued():
    got = run([], STUBS + block() + TICKETS + """
const task = {id: 3, can_approve: true, items: [{item_type: 'create_task', status: 'pending', after: {}}]};
console.log(JSON.stringify(rqEligible([money(1), money(2, {can_approve: false}), task]).map(t => t.id)));
""")
    assert got == [1]


@needs_node
def test_a_flagged_card_needs_its_tick_and_there_is_no_approve_all():
    got = run([], STUBS + block() + TICKETS + """
const t = money(1); t.items[0].flags = ['possible_duplicate: seen before'];
console.log(JSON.stringify({needs: rqConfirmations(t), flagged: rqCard(t, 0, 2), plain: rqCard(money(2), 1, 2)}));
""")
    assert got['needs'] == ['duplicate']
    assert 'data-rq="ok" disabled' in got['flagged'] and 'type="checkbox"' in got['flagged']
    assert 'data-rq="ok">' in got['plain'] and 'approve all' not in (got['plain'] + got['flagged']).lower()


def test_each_approval_goes_through_the_single_ticket_route():
    assert '/approve-and-save' in block() and 'batch-approve' not in block()
    assert 'review_fingerprints' in block()


@needs_node
def test_the_card_shows_every_warning_and_the_attached_receipt():
    got = run([], STUBS + block() + TICKETS + """
const t = money(1); t.items[0].flags = ['low_confidence']; t.items[0].attachments = [{filename: 'fictional-bill.jpg'}];
console.log(JSON.stringify(rqCard(t, 0, 1)));
""")
    assert 'low confidence' in got and 'FILE fictional-bill.jpg' in got


@needs_node
def test_setup_changes_are_not_queued_as_money():
    got = run([], STUBS + block() + TICKETS + """
const setup = {id: 2, can_approve: true, items: [{item_type: 'finance_account', status: 'pending', after: {name: 'Fictional'}}]};
console.log(JSON.stringify(rqEligible([money(1), setup]).map(t => t.id)));
""")
    assert got == [1]
