"""Bank matching rules can be seen, and the same rule cannot be approved twice (fictional data only).

Before this, a rule could be drafted but was never shown again unless a statement line happened to hit it, so the
same rule could be drafted and approved twice. The bank feed now lists the approved rules, and a rule with the same
words, direction and bank as an active one is refused."""
from __future__ import annotations

import json

from .conftest import write
from .test_bank_feed_ui import SETUP, needs_node, run
from .test_m2_bank_feed import _setup_company_and_vendor


def _rule(admin, entity_id, bank_id, acc, text, direction='outflow'):
    return write(admin, 'post', '/api/books/bank-rules', {
        'entity_id': entity_id, 'bank_id': bank_id, 'match_text': text,
        'direction': direction, 'suggested_account_id': acc, 'note': 'Fictional rule'})


def test_the_same_rule_cannot_be_approved_twice_and_the_feed_lists_rules(admin):
    entity_id, _vendor, acc, _, _proj = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    first = _rule(admin, entity_id, bank_id, acc, 'FICT-RENT')
    assert first.status_code == 200, first.text
    assert write(admin, 'post', f'/api/tickets/{first.json()["ticket_id"]}/approve-and-save',
                 {'confirmed': [], 'note': 'ok'}).status_code == 200

    again = _rule(admin, entity_id, bank_id, acc, 'fict-rent')
    assert again.status_code == 422, again.text
    assert 'already exists' in again.text

    # Other words, or the other direction, are a different rule.
    assert _rule(admin, entity_id, bank_id, acc, 'FICT-RENT', direction='inflow').status_code == 200

    feed = admin.get(f'/api/books/bank-feed/{bank_id}').json()
    assert [(r['match_text'], r['bank_id']) for r in feed['rules']] == [('FICT-RENT', bank_id)]


@needs_node
def test_the_feed_shows_the_matching_rules_even_when_every_line_is_matched():
    out = run(SETUP + r"""
replies['/api/books/bank-feed/51'].rules = [{id: 5, match_text: 'FICTIONAL-RENT', direction: 'outflow', bank_id: null, suggested_account_id: 70, note: 'Fictional note'}];
(async () => {
  await bfInit();
  const withLines = bfView();
  replies['/api/books/bank-feed/51'].uncategorised = [];
  state.bf.feed.uncategorised = [];
  console.log(JSON.stringify({withLines, empty: bfView()}));
})();
""")
    got = json.loads(out)
    for page in (got['withLines'], got['empty']):
        assert 'Matching rules (1)' in page
        assert 'FICTIONAL-RENT' in page and '6100 Fictional Office Costs' in page
        assert 'Every bank of this company' in page and 'Money out' in page
