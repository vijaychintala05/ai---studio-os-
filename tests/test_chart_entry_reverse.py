"""The chart page says a wrong entry is reversed, never deleted, so each posted entry there needs a Reverse button
that drafts the reversal for approval. Fictional data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'studioos/static/chart.js').read_text()
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def _js(name):
    start = SOURCE.index(f'function {name}(')
    return SOURCE[start:SOURCE.index('\n}\n', start) + 3]


@needs_node
def test_posted_entries_get_a_reverse_button_for_the_money_team():
    script = ("const esc = s => String(s ?? ''); const coaMoney = n => 'Rs ' + n; const dayText = d => d; const pill = (t) => '<b>' + t + '</b>';"
              "let finance = true; const hasFinance = () => finance;\n") + _js('coaEntriesHtml') + r"""
const entries = [{id: 11, date: '2026-11-02', narration: 'Fictional cement', ticket_id: 5, reversed: false, total_paise: 2100000,
                  lines: [{side: 'debit', account: '5000 Materials', amount_paise: 2100000}]},
                 {id: 12, date: '2026-11-01', narration: 'Fictional sand', ticket_id: 4, reversed: true, total_paise: 100, lines: []}];
const html = coaEntriesHtml(entries);
finance = false;
process.stdout.write(JSON.stringify({html, viewer: coaEntriesHtml(entries), empty: coaEntriesHtml([])}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    assert out['html'].count('data-action="coa-reverse-entry"') == 1 and 'data-id="11"' in out['html']
    assert 'Fictional cement' in out['html'] and 'Reversed' in out['html']
    assert 'coa-reverse-entry' not in out['viewer']
    assert out['empty'] == ''


def test_reverse_button_drafts_a_text_entry_reversal_with_a_reason():
    handler = SOURCE[SOURCE.index("a === 'coa-reverse-entry'"):]
    handler = handler[:handler.index('return;\n    }') ]
    assert 'askText(' in handler
    assert "kind: 'finance_reverse_text_entry'" in handler
    assert re.search(r"data: \{entry_id: Number\(b\.dataset\.id\), reason", handler)


def test_the_ledger_proposal_route_takes_the_reversal_the_button_sends(admin):
    from tests.test_finance_review_flags import setup_entry
    from tests.test_money_document_dates import draft
    from tests.test_v098_universal_accounting import propose, save

    data = setup_entry(admin)
    posted = save(admin, propose(admin, 'finance_text_entry', data))
    entity = data['entity_id']
    [entry] = admin.get(f'/api/finance-ledger/text-entries/{entity}').json()['entries']
    assert entry['id'] == posted['id'] and entry['reversed'] is False
    undo = draft(admin, 'finance_reverse_text_entry', {'entry_id': entry['id'], 'reason': 'Fictional wrong purchase'})
    assert undo.status_code == 200, undo.text
    save(admin, undo.json())
    assert admin.get(f'/api/finance-ledger/text-entries/{entity}').json()['entries'][0]['reversed'] is True
