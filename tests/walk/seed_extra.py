"""Adds what sim/bootstrap.py leaves out, all fictional: the firm's GST state (Telangana, 36), so tax forms behave as
they do for a set-up firm, and one saved record of each kind the records walk opens for editing (a quote, a time
entry, an item, an expense and an account description). Each step is reported and never stops the walk."""
import datetime, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sim'))
from client import App  # noqa: E402

FIRM_STATE = '36'


def _step(done, key, fn):
    try:
        done[key] = fn()
    except Exception as error:  # report, never stop the walk
        done[key + '_error'] = str(error)


def run(url, boot):
    a = App(url, Path(boot, 'extra'))
    state = json.loads(Path(boot, 'state.json').read_text())
    done = {'entity': state['entity']}
    entity = state['entity'] if isinstance(state['entity'], int) else state['entity'].get('id')

    def gst_state():
        draft = a.call('POST', '/api/books/tax/settings', {'entity_id': entity, 'gstin': '', 'state_code': FIRM_STATE})
        a.approve(draft, confirm=('duplicate', 'amount'))
        return FIRM_STATE

    _step(done, 'gst_state', gst_state)

    def saved(path, body):
        """Send a draft and approve it unless the server saved it in one step; returns the saved records."""
        draft = a.call('POST', path, body)
        if draft.get('direct_saved') or draft.get('state') == 'committed':
            return draft.get('committed_records') or []
        return a.approve(draft, confirm=('duplicate', 'amount'))

    today = datetime.date.fromisoformat(a.call('GET', f'/api/finance-ledger/entry-form/{entity}')['today'])
    # Ids of the seeded records the records walk opens for editing (from sim/bootstrap.py's state.json).
    records = {'supplier': state['vendors'].get('V00'), 'client': state['clients'].get('C00'),
               'project': state['projects'].get('P00'), 'task': state['tasks'].get('T00001'),
               'person': state['users'].get('E01'), 'entity': entity}
    done['records'] = records

    def quote():
        rows = saved('/api/sales/quotes', {
            'entity_id': entity, 'client_id': records['client'], 'project_id': records['project'],
            'quote_number': 'WALK-Q-001', 'quote_date': today.isoformat(), 'valid_until': (today + datetime.timedelta(days=30)).isoformat(),
            'lines': [{'description': 'Fictional design fee', 'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 5000000, 'tax_rate_bps': 1800}],
            'note': 'Fictional walk quote note'})
        records['quote'] = rows[0]['id']
        return records['quote']

    def time_entry():
        last = None
        for back in range(1, 9):   # a weekly day off or a holiday refuses time; try the days before
            try:
                rows = saved('/api/time/propose', {'kind': 'time_log', 'data': {
                    'task_id': records['task'], 'work_date': (today - datetime.timedelta(days=back)).isoformat(),
                    'minutes': 90, 'note': 'Fictional walk time note', 'source': 'manual'}})
                records['time'] = rows[0]['id']
                return records['time']
            except RuntimeError as error:
                last = error
        raise last

    def item():
        rows = saved('/api/finance-ledger/proposals', {'kind': 'finance_item', 'data': {'name': 'Fictional walk plywood 18mm', 'unit': 'sheets'},
                                                       'evidence': 'Fictional walk seed'})
        records['item'] = rows[0]['id']
        return records['item']

    def accounts():
        chart = a.call('GET', f'/api/finance-ledger/chart/{entity}')['accounts']
        return [x for x in chart if not x.get('locked') and not x.get('is_group') and x.get('active') is not False]

    def account():
        pick = next((x for x in accounts() if x.get('code') == 'BANK_CHARGES'), None) or next(x for x in accounts() if x.get('nature') == 'expense')
        saved('/api/books/accounts/update', {'entity_id': entity, 'account_id': pick['id'], 'description': 'Fictional bank fees for the walk',
                                             'why': 'Fictional walk seed', 'request_key': 'walk-seed-account'})
        records['account'] = pick['id']
        return pick['id']

    def expense():
        form = a.call('GET', f'/api/finance-ledger/entry-form/{entity}')
        recipe = next(r for r in form['recipes'] if r['key'] == 'expense')
        account_id = records.get('account') or recipe['items'][0]['id']
        rows = saved('/api/finance-ledger/proposals', {'kind': 'finance_expense', 'evidence': 'Fictional walk seed', 'data': {
            'date': today.isoformat(), 'amount_paise': 125000, 'vendor_id': records['supplier'], 'no_vendor': False,
            'expense_account_id': account_id, 'paid_through_id': recipe['paid_through'][0]['id'], 'personal_payment': False,
            'project_id': records['project'], 'receipt_id': None, 'note': 'Fictional walk expense note',
            'reference_number': 'WALK-EXP-1', 'request_key': 'walk-seed-expense'}})
        records['expense'] = rows[0]['id']
        return records['expense']

    def work():
        # The older Work screen's four registers save directly (no approval); one record of each to change.
        pid = records['project']
        day = today.isoformat()
        records['milestone'] = a.call('POST', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Fictional walk milestone',
                                                                          'phase': 'Design', 'start_date': day})['milestone']['id']
        records['drawing'] = a.call('POST', '/api/work-mgmt/drawings', {'project_id': pid, 'drawing_no': 'WALK-A-1', 'title': 'Fictional walk plan',
                                                                      'discipline': 'Architecture', 'revision': 'R0'})['drawing']['id']
        records['rfi'] = a.call('POST', '/api/work-mgmt/rfis', {'project_id': pid, 'rfi_no': 'WALK-RFI-1', 'kind': 'rfi',
                                                              'title': 'Fictional walk lintel level'})['rfi']['id']
        records['boq'] = a.call('POST', '/api/work-mgmt/boq', {'project_id': pid, 'item_code': 'WALK-1', 'description': 'Fictional walk flooring',
                                                             'unit': 'sqft', 'planned_qty': 100, 'completed_qty': 0, 'rate_paise': 45000})['boq_item']['id']
        return [records[k] for k in ('milestone', 'drawing', 'rfi', 'boq')]

    for key, fn in (('quote', quote), ('time_entry', time_entry), ('item', item), ('account', account), ('expense', expense), ('work', work)):
        _step(done, key, fn)
    return done
