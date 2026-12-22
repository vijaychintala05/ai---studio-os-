"""Money -> Attachments (attachments.js): lists posted money entries and drafts attachments. Fictional data."""
from tests.gk_harness import assert_wired, needs_node, run

SETUP = r"""
replies['/api/books/home'] = {companies: [{entity_id: 2, name: 'Fictional Studio'}]};
replies['/api/books/attachments/entries?entity_id=2'] = {truncated: false, entries: [
  {kind: 'direct_bill', label: 'Bill', id: 4, journal: 10, date: '2026-06-02', who: 'Fictional Paints', reference: 'F-77', amount_paise: 5000, files: 1},
  {kind: 'transfer', label: 'Transfer', id: 3, journal: 12, date: '2026-06-01', who: '', reference: '', amount_paise: 90000, files: 0}]};
replies['/api/documents'] = [{id: 6, name: 'fictional-receipt.pdf'}];
replies['/api/books/attachments?target_kind=direct_bill&target_id=4'] = {attachments: [{document_id: 6, document_name: 'fictional-receipt.pdf', note: 'x', duplicate_elsewhere: true}]};
state.view = 'moneyfiles';
"""


@needs_node
def test_lists_attachable_entries_and_shows_attachments():
    got = run(['attachments.js'], SETUP + r"""
(async () => {
  const first = await settle(atView);
  GK_SCREENS.moneyfiles.click.open({dataset: {kind: 'direct_bill', id: '4'}});
  const opened = await settle(atView);
  const list = () => atListHtml(gkGet('at:entries:2'));
  state.gk.ui.atMissingOnly = true; const missing = list(); state.gk.ui.atMissingOnly = false;
  state.gk.ui.atSearch = 'f-77'; const found = list(); state.gk.ui.atSearch = '900'; const amount = list();
  console.log(JSON.stringify({first, opened, missing, found, amount}));
})();
""")
    assert 'Bill #4' in got['first'] and 'Transfer #3' in got['first'] and 'Fictional Paints' in got['first'] and '1 file' in got['first']
    assert 'Transfer #3' in got['missing'] and 'Bill #4' not in got['missing']      # it used to list everything, proof or not
    assert 'Bill #4' in got['found'] and 'Transfer #3' not in got['found'] and 'Transfer #3' in got['amount']
    assert '/api/documents/6/file' in got['opened'] and 'Yes, check it' in got['opened']


@needs_node
def test_attaching_drafts_a_ticket_and_warns_about_a_duplicate_file():
    got = run(['attachments.js'], SETUP + r"""
replies['/api/books/attachments'] = {ticket_id: 41, duplicate_warning: true, existing_targets: [{target_kind: 'direct_bill', target_id: 8}]};
(async () => {
  await settle(atView);
  state.gk.ui.atPick = {kind: 'direct_bill', id: 4};
  await atAttach({values: {document_id: '6', note: ' proof '}});
  console.log(JSON.stringify({sent: calls.find(c => c[1] === 'POST'), notes: calls.filter(c => c[0] === 'notify')}));
})();
""")
    body = got['sent'][2]
    assert (body['entity_id'], body['target_kind'], body['target_id'], body['document_id'], body['note']) == (2, 'direct_bill', 4, 6, 'proof')
    assert 'change request #41' in got['notes'][0][1]
    assert 'direct bill #8' in got['notes'][1][1] and got['notes'][1][2] is True


def test_wired():
    assert_wired('attachments.js', 'moneyfiles')
